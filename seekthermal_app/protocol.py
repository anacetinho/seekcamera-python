"""Userspace driver for the Seek Thermal Compact / CompactXR (289d:0010).

The wire protocol was originally documented by the open-source
``libseek-thermal`` project.  This module is a Python implementation of that
protocol with extra validation and friendlier diagnostics.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import IntEnum

import numpy as np

from .errors import (
    ProtocolError,
    TransferTimeoutError,
    UsbTransferError,
)
from .libusb_backend import SeekUsbTransport
from .processing import apply_dead_pixel_filter, build_dead_pixel_mask

log = logging.getLogger(__name__)


class DeviceCommand(IntEnum):
    """Vendor control requests used by the Seek Compact family."""

    BEGIN_MEMORY_WRITE = 82
    COMPLETE_MEMORY_WRITE = 81
    GET_BIT_DATA = 59
    GET_CURRENT_COMMAND_ARRAY = 68
    GET_DATA_PAGE = 65
    GET_DEFAULT_COMMAND_ARRAY = 71
    GET_ERROR_CODE = 53
    GET_FACTORY_SETTINGS = 88
    GET_FIRMWARE_INFO = 78
    GET_IMAGE_PROCESSING_MODE = 63
    GET_OPERATION_MODE = 61
    GET_RDAC_ARRAY = 77
    GET_SHUTTER_POLARITY = 57
    GET_VDAC_ARRAY = 74
    READ_CHIP_ID = 54
    RESET_DEVICE = 89
    SET_BIT_DATA_OFFSET = 58
    SET_CURRENT_COMMAND_ARRAY = 67
    SET_CURRENT_COMMAND_ARRAY_SIZE = 66
    SET_DATA_PAGE = 64
    SET_DEFAULT_COMMAND_ARRAY = 70
    SET_DEFAULT_COMMAND_ARRAY_SIZE = 69
    SET_FACTORY_SETTINGS = 87
    SET_FACTORY_SETTINGS_FEATURES = 86
    SET_FIRMWARE_INFO_FEATURES = 85
    SET_IMAGE_PROCESSING_MODE = 62
    SET_OPERATION_MODE = 60
    SET_RDAC_ARRAY = 76
    SET_RDAC_ARRAY_OFFSET_AND_ITEMS = 75
    SET_SHUTTER_POLARITY = 56
    SET_VDAC_ARRAY = 73
    SET_VDAC_ARRAY_OFFSET_AND_ITEMS = 72
    START_GET_IMAGE_TRANSFER = 83
    TARGET_PLATFORM = 84
    TOGGLE_SHUTTER = 55
    UPLOAD_FIRMWARE_ROW_SIZE = 79
    WRITE_MEMORY_DATA = 80


@dataclass
class SeekFrame:
    """One corrected image frame from the camera."""

    image: np.ndarray
    raw: np.ndarray
    frame_id: int
    frame_counter: int
    timestamp: float
    sequence: int
    ffc_updated: bool
    dead_pixel_count: int


class SeekThermalCompact:
    """Driver for the Seek Compact / CompactXR USB camera."""

    WIDTH = 207
    HEIGHT = 154
    RAW_WIDTH = 208
    RAW_HEIGHT = 156
    ROI_X = 0
    ROI_Y = 1
    RAW_WORD_COUNT = RAW_WIDTH * RAW_HEIGHT
    RAW_BYTE_COUNT = RAW_WORD_COUNT * 2
    REQUEST_SIZE = 16224
    FRAME_OFFSET = 0x4000
    FRAME_ID_INDEX = 10
    FRAME_COUNTER_INDEX = 40
    MAX_FRAMES_TO_IMAGE = 80
    MAX_FRAMES_TO_DEAD_PIXEL_FRAME = 30
    OPEN_ATTEMPTS = 3

    def __init__(self, transport: SeekUsbTransport | None = None) -> None:
        self.transport = transport or SeekUsbTransport()
        self._is_open = False
        self._sequence = 0
        self._ffc: np.ndarray | None = None
        self._dead_pixel_mask: np.ndarray | None = None
        self._dead_pixel_count = 0
        self.firmware_info = b""
        self.chip_id = b""
        self.factory_settings: dict[str, bytes] = {}

    @property
    def is_open(self) -> bool:
        return self._is_open

    @property
    def dead_pixel_count(self) -> int:
        return self._dead_pixel_count

    @property
    def firmware_display(self) -> str:
        if not self.firmware_info:
            return ""
        return ".".join(f"{byte:02d}" for byte in self.firmware_info)

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------
    def open(self) -> None:
        """Open the USB device, initialise it, and fetch the first frame."""

        if self._is_open:
            return

        last_error: Exception | None = None
        for attempt in range(1, self.OPEN_ATTEMPTS + 1):
            log.info("Opening Seek Compact (attempt %d/%d)", attempt, self.OPEN_ATTEMPTS)
            try:
                self.transport.open()
                self._ffc = None
                self._dead_pixel_mask = None
                self._dead_pixel_count = 0
                self._init_device()
                self._acquire_dead_pixel_frame()
                self._grab_image()
                self._is_open = True
                log.info(
                    "Seek Compact ready: %d dead pixels, firmware %s",
                    self._dead_pixel_count,
                    self.firmware_display or "unknown",
                )
                return
            except (ProtocolError, UsbTransferError) as exc:
                last_error = exc
                log.warning("Camera initialisation attempt %d failed: %s", attempt, exc)
                self._safe_stop_and_close()
                if attempt < self.OPEN_ATTEMPTS:
                    time.sleep(0.18)
            except Exception:
                self._safe_stop_and_close()
                raise

        if last_error is not None:
            raise last_error
        raise ProtocolError("The Seek camera could not be initialised.")

    def close(self) -> None:
        if self._is_open:
            self._safe_stop_and_close()
        else:
            self._safe_stop_and_close()
        self._is_open = False

    def _safe_stop_and_close(self) -> None:
        try:
            if self.transport.is_open:
                stop = bytes([0x00, 0x00])
                for _ in range(3):
                    try:
                        self.transport.control_out(
                            DeviceCommand.SET_OPERATION_MODE, stop
                        )
                    except Exception:
                        break
        finally:
            try:
                self.transport.close()
            except Exception:
                pass

    def __enter__(self) -> "SeekThermalCompact":
        self.open()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Low-level control and bulk transfers
    # ------------------------------------------------------------------
    def _set(self, command: DeviceCommand, data: bytes) -> None:
        self.transport.control_out(command, data)

    def _get(self, command: DeviceCommand, length: int) -> bytes:
        return self.transport.control_in(command, length)

    def _init_device(self) -> None:
        # TARGET_PLATFORM is a good way to get a clean command state.  Some
        # cameras that were not closed correctly need a second attempt.
        try:
            self._set(DeviceCommand.TARGET_PLATFORM, b"\x01")
        except (UsbTransferError, ProtocolError):
            log.debug("TARGET_PLATFORM failed; resetting operation mode and retrying")
            try:
                self._set(DeviceCommand.SET_OPERATION_MODE, b"\x00\x00")
            except Exception:
                pass
            self._set(DeviceCommand.TARGET_PLATFORM, b"\x01")

        self._set(DeviceCommand.SET_OPERATION_MODE, b"\x00\x00")
        self.firmware_info = self._get(DeviceCommand.GET_FIRMWARE_INFO, 4)
        self.chip_id = self._get(DeviceCommand.READ_CHIP_ID, 12)

        self.factory_settings = {}
        for features, response_length in (
            (b"\x20\x00\x30\x00\x00\x00", 64),
            (b"\x20\x00\x50\x00\x00\x00", 64),
            (b"\x0c\x00\x70\x00\x00\x00", 24),
            (b"\x06\x00\x08\x00\x00\x00", 12),
        ):
            self._set(DeviceCommand.SET_FACTORY_SETTINGS_FEATURES, features)
            self.factory_settings[features.hex()] = self._get(
                DeviceCommand.GET_FACTORY_SETTINGS, response_length
            )

        self._set(DeviceCommand.SET_IMAGE_PROCESSING_MODE, b"\x08\x00")
        self._get(DeviceCommand.GET_OPERATION_MODE, 2)
        self._set(DeviceCommand.SET_IMAGE_PROCESSING_MODE, b"\x08\x00")
        self._set(DeviceCommand.SET_OPERATION_MODE, b"\x01\x00")
        self._get(DeviceCommand.GET_OPERATION_MODE, 2)

    def _read_raw_frame(self) -> np.ndarray:
        # WinUSB can leave the IN pipe halted after an interrupted transfer.
        # The camera keeps responding to control requests in that state but
        # never sends image data, so clear the pipe before asking for a frame.
        clear_halt = getattr(self.transport, "clear_halt", None)
        if callable(clear_halt):
            clear_halt()

        count_payload = int(self.RAW_WORD_COUNT).to_bytes(4, "little")
        self._set(DeviceCommand.START_GET_IMAGE_TRANSFER, count_payload)

        chunks: list[bytes] = []
        received = 0
        transfers = 0
        while received < self.RAW_BYTE_COUNT:
            request = min(self.REQUEST_SIZE, self.RAW_BYTE_COUNT - received)
            chunk = self.transport.bulk_in(request)
            if not chunk:
                raise TransferTimeoutError(
                    "The camera returned no image data for a bulk request."
                )
            chunks.append(chunk)
            received += len(chunk)
            transfers += 1
            if transfers > 12:
                raise UsbTransferError(
                    "The camera sent an unexpected amount of image data."
                )

        payload = b"".join(chunks)
        if len(payload) != self.RAW_BYTE_COUNT:
            raise ProtocolError(
                f"Image frame had {len(payload)} bytes, expected {self.RAW_BYTE_COUNT}."
            )

        raw = np.frombuffer(payload, dtype="<u2").astype(np.uint16)
        return raw.reshape((self.RAW_HEIGHT, self.RAW_WIDTH))

    @staticmethod
    def _frame_id(raw: np.ndarray) -> int:
        return int(raw.flat[SeekThermalCompact.FRAME_ID_INDEX])

    @staticmethod
    def _frame_counter(raw: np.ndarray) -> int:
        return int(raw.flat[SeekThermalCompact.FRAME_COUNTER_INDEX])

    def _crop(self, raw: np.ndarray) -> np.ndarray:
        return raw[
            self.ROI_Y : self.ROI_Y + self.HEIGHT,
            self.ROI_X : self.ROI_X + self.WIDTH,
        ]

    def _acquire_dead_pixel_frame(self) -> None:
        for _ in range(self.MAX_FRAMES_TO_DEAD_PIXEL_FRAME):
            raw = self._read_raw_frame()
            frame_id = self._frame_id(raw)
            if frame_id == 4:
                calibration = self._crop(raw)
                self._dead_pixel_mask = build_dead_pixel_mask(calibration)
                self._dead_pixel_count = int(self._dead_pixel_mask.sum())
                log.debug(
                    "Dead-pixel calibration frame: %d flagged pixels",
                    self._dead_pixel_count,
                )
                return
            if frame_id == 1:
                # A flat-field frame can occasionally arrive before the
                # dead-pixel calibration frame.
                self._ffc = self._crop(raw).astype(np.int32)
                continue
            log.debug("Skipping frame ID %d while waiting for ID 4", frame_id)
        raise ProtocolError(
            "The camera did not send its dead-pixel calibration frame (ID 4)."
        )

    def _grab_image(self) -> tuple[np.ndarray, bool]:
        ffc_updated = False
        for _ in range(self.MAX_FRAMES_TO_IMAGE):
            raw = self._read_raw_frame()
            frame_id = self._frame_id(raw)
            if frame_id == 3:
                return raw, ffc_updated
            if frame_id == 1:
                self._ffc = self._crop(raw).astype(np.int32)
                ffc_updated = True
                continue
            log.debug("Ignoring frame ID %d while waiting for an image", frame_id)
        raise ProtocolError(
            "The camera did not produce an image frame (ID 3)."
        )

    # ------------------------------------------------------------------
    # Public frame API
    # ------------------------------------------------------------------
    def read_frame(self) -> SeekFrame:
        """Read and correct the next image frame."""

        if not self._is_open:
            raise ProtocolError("The camera is not open.")

        raw, ffc_updated = self._grab_image()
        raw_roi = self._crop(raw).copy()
        corrected = raw_roi.astype(np.int32)
        if self._ffc is not None:
            corrected = corrected + self.FRAME_OFFSET - self._ffc
        corrected = apply_dead_pixel_filter(corrected, self._dead_pixel_mask)

        self._sequence += 1
        return SeekFrame(
            image=corrected,
            raw=raw_roi,
            frame_id=self._frame_id(raw),
            frame_counter=self._frame_counter(raw),
            timestamp=time.time(),
            sequence=self._sequence,
            ffc_updated=ffc_updated,
            dead_pixel_count=self._dead_pixel_count,
        )

    def trigger_shutter(self) -> None:
        """Ask the camera to perform a flat-field calibration sweep.

        Newer Compact firmware accepts this command but not every unit reacts
        to it.  The viewer only exposes this as an optional action.
        """

        if not self._is_open:
            raise ProtocolError("The camera is not open.")
        self._set(DeviceCommand.TOGGLE_SHUTTER, b"")
