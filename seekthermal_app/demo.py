"""Synthetic Seek Compact transport used for previews and tests.

The demo transport speaks the same control/bulk protocol as the real camera,
so it exercises the complete driver rather than bypassing it.
"""

from __future__ import annotations

import math
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .errors import TransferTimeoutError, UsbTransferError
from .protocol import DeviceCommand


class DemoTransport:
    """A tiny in-process imitation of the Seek Compact USB device."""

    RAW_WIDTH = 208
    RAW_HEIGHT = 156
    WIDTH = 207
    HEIGHT = 154
    OFFSET = 0x4000
    FFC_BASE = 10000

    def __init__(self, *, frame_interval: float = 0.085) -> None:
        self.frame_interval = max(0.0, float(frame_interval))
        self._is_open = False
        self._started = False
        self._stage = "calibration"
        self._frames_until_ffc = 0
        self._pending = b""
        self._pending_offset = 0
        self._frame_counter = 0
        self._image_counter = 0
        self._rng = np.random.default_rng(12345)
        self._last_generated_at = 0.0
        self._last_frame_id = 0

    @property
    def is_open(self) -> bool:
        return self._is_open

    def open(self) -> None:
        if self._is_open:
            return
        self._is_open = True
        self._started = False
        self._stage = "calibration"
        self._frames_until_ffc = 0
        self._pending = b""
        self._pending_offset = 0
        self._frame_counter = 0
        self._image_counter = 0
        self._rng = np.random.default_rng(12345)
        self._last_frame_id = 0

    def close(self) -> None:
        self._is_open = False
        self._pending = b""
        self._started = False

    def control_in(self, request: int, length: int, timeout_ms: int | None = None) -> bytes:
        if not self._is_open:
            raise UsbTransferError("Demo transport is not open.")
        if request == DeviceCommand.GET_FIRMWARE_INFO:
            return bytes([4, 2, 1, 0])[:length].ljust(length, b"\x00")
        if request == DeviceCommand.READ_CHIP_ID:
            return b"DEMO-COMPACT"[:length].ljust(length, b"\x00")
        if request == DeviceCommand.GET_OPERATION_MODE:
            return b"\x01\x00"[:length].ljust(length, b"\x00")
        if request == DeviceCommand.GET_FACTORY_SETTINGS:
            return bytes((i * 7 + 3) & 0xFF for i in range(length))
        if request in (
            DeviceCommand.GET_IMAGE_PROCESSING_MODE,
            DeviceCommand.GET_ERROR_CODE,
        ):
            return b"\x00" * length
        return b"\x00" * length

    def control_out(self, request: int, data: bytes, timeout_ms: int | None = None) -> None:
        if not self._is_open:
            raise UsbTransferError("Demo transport is not open.")
        if request == DeviceCommand.START_GET_IMAGE_TRANSFER:
            self._generate_next_frame()
        # All other commands, including TARGET_PLATFORM and operation-mode
        # changes, are accepted silently.

    def bulk_in(
        self,
        length: int,
        *,
        endpoint: int | None = None,
        timeout_ms: int | None = None,
    ) -> bytes:
        if not self._is_open:
            raise UsbTransferError("Demo transport is not open.")
        if not self._pending:
            raise TransferTimeoutError("The demo camera has no pending image data.")
        chunk = self._pending[self._pending_offset : self._pending_offset + length]
        if not chunk:
            raise TransferTimeoutError("The demo camera image data was exhausted.")
        self._pending_offset += len(chunk)
        return chunk

    def bulk_out(
        self,
        data: bytes,
        *,
        endpoint: int | None = None,
        timeout_ms: int | None = None,
    ) -> int:
        if not self._is_open:
            raise UsbTransferError("Demo transport is not open.")
        return len(data)

    def clear_halt(self, endpoint: int | None = None) -> None:
        return None

    # ------------------------------------------------------------------
    # Frame synthesis
    # ------------------------------------------------------------------
    def _generate_next_frame(self) -> None:
        elapsed = time.monotonic() - self._last_generated_at
        if self.frame_interval and elapsed < self.frame_interval:
            time.sleep(self.frame_interval - elapsed)
        self._last_generated_at = time.monotonic()

        if not self._started:
            self._started = True
            self._stage = "stream"
            self._frames_until_ffc = 0
            frame_id = 4
            roi = self._calibration_frame()
        elif self._frames_until_ffc <= 0:
            frame_id = 1
            roi = self._ffc_field()
            self._frames_until_ffc = 22
        else:
            frame_id = 3
            roi = self._scene_frame(self._image_counter)
            self._image_counter += 1
            self._frames_until_ffc -= 1

        self._frame_counter += 1
        self._last_frame_id = frame_id
        raw = np.zeros((self.RAW_HEIGHT, self.RAW_WIDTH), dtype=np.uint16)
        raw[1 : 1 + self.HEIGHT, 0 : self.WIDTH] = roi
        raw.flat[10] = frame_id
        raw.flat[40] = self._frame_counter
        self._pending = raw.astype("<u2").tobytes()
        self._pending_offset = 0

    def _ffc_field_float(self) -> np.ndarray:
        yy, xx = np.mgrid[0 : self.HEIGHT, 0 : self.WIDTH].astype(np.float32)
        return (
            self.FFC_BASE
            + 34.0 * (xx / (self.WIDTH - 1) - 0.5)
            + 22.0 * (yy / (self.HEIGHT - 1) - 0.5)
        )

    def _ffc_field(self) -> np.ndarray:
        return np.rint(self._ffc_field_float()).astype(np.uint16)

    def _calibration_frame(self) -> np.ndarray:
        base = self._ffc_field_float()
        values = base + self._rng.normal(0.0, 6.0, base.shape)
        values = np.clip(values, 1000, 60000)
        # A few deliberately broken pixels, with both low and high outputs.
        for y, x, replacement in (
            (29, 43, 0),
            (30, 43, 0),
            (111, 158, 60000),
            (76, 12, 0),
            (141, 190, 58000),
        ):
            values[y, x] = replacement
        return np.rint(values).astype(np.uint16)

    def _scene_frame(self, image_index: int) -> np.ndarray:
        t = image_index / 9.0
        levels = self._synthetic_levels(t)
        ffc = self._ffc_field_float()
        raw = levels + ffc - self.OFFSET
        raw = raw + self._rng.normal(0.0, 17.0, raw.shape)
        return np.clip(np.rint(raw), 0, 65535).astype(np.uint16)

    def _synthetic_levels(self, t: float) -> np.ndarray:
        width, height = self.WIDTH, self.HEIGHT
        yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
        xn = xx / (width - 1)
        yn = yy / (height - 1)

        # Cool wall, with a gentle vertical gradient and lens falloff.
        scene = 8380.0 + 640.0 * yn + 110.0 * np.sin(xx / 37.0 + 0.6)
        radial = ((xn - 0.5) * 1.35) ** 2 + ((yn - 0.48) * 1.15) ** 2
        scene -= 180.0 * radial

        # Tabletop with a softly focused horizon.
        horizon = 99.0 + 4.0 * np.sin(xx[0] / 46.0)
        table_mask = yy > horizon[None, :]
        soft_mask = Image.fromarray((table_mask * 255).astype(np.uint8))
        soft_mask = soft_mask.filter(ImageFilter.GaussianBlur(2.2))
        table_alpha = np.asarray(soft_mask, dtype=np.float32) / 255.0
        table = 10150.0 + 600.0 * (yn - 0.66) + 80.0 * np.sin((xx - 92.0) / 31.0)
        scene = scene * (1.0 - table_alpha) + table * table_alpha

        # Utility for adding blurred heat layers.
        def add_mask(draw, amount: float, blur: float) -> None:
            nonlocal scene
            mask = Image.new("L", (width, height), 0)
            draw(ImageDraw.Draw(mask))
            if blur > 0:
                mask = mask.filter(ImageFilter.GaussianBlur(blur))
            scene = scene + amount * (np.asarray(mask, dtype=np.float32) / 255.0)

        # Mug heat halo, body, rim, coffee and handle.
        mug_x, mug_y = 74.0, 89.0
        halo_radius = 42.0
        add_mask(
            lambda d: d.ellipse(
                (
                    mug_x - halo_radius,
                    mug_y - halo_radius,
                    mug_x + halo_radius,
                    mug_y + halo_radius,
                ),
                fill=255,
            ),
            460.0 + 40.0 * math.sin(t * 0.8),
            16.0,
        )
        add_mask(
            lambda d: d.rounded_rectangle((49, 67, 99, 120), radius=15, fill=255),
            1480.0 + 60.0 * math.sin(t * 0.55),
            1.6,
        )
        add_mask(
            lambda d: d.ellipse((48, 60, 100, 78), fill=255),
            1250.0,
            1.1,
        )
        add_mask(
            lambda d: d.ellipse((55, 64, 93, 75), fill=255),
            1780.0 + 80.0 * math.sin(t * 0.4),
            1.0,
        )
        add_mask(
            lambda d: d.arc((91, 79, 123, 106), start=-75, end=82, fill=255, width=9),
            1320.0,
            1.1,
        )

        # A lazy plume of steam above the mug.
        steam = Image.new("L", (width, height), 0)
        steam_draw = ImageDraw.Draw(steam)
        for index in range(3):
            phase = t * 0.9 + index * 1.35
            cx = mug_x + 10.0 * math.sin(phase) + (index - 1) * 8.0
            cycle = (t * 8.0 + index * 14.0) % 38.0
            cy = 55.0 - cycle
            rx = 6.0 + 1.4 * math.sin(phase * 1.4)
            ry = 11.0
            strength = int(max(0.0, 1.0 - cycle / 48.0) * 92.0)
            steam_draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=strength)
        steam = steam.filter(ImageFilter.GaussianBlur(3.1))
        scene = scene + 1080.0 * (np.asarray(steam, dtype=np.float32) / 255.0)

        # A smartphone lying on the table, rotated for a natural silhouette.
        phone_layer = Image.new("L", (52, 78), 0)
        phone_draw = ImageDraw.Draw(phone_layer)
        phone_draw.rounded_rectangle((7, 5, 45, 73), radius=8, fill=235)
        screen = Image.new("L", (52, 78), 0)
        screen_draw = ImageDraw.Draw(screen)
        screen_draw.rounded_rectangle((11, 9, 41, 69), radius=5, fill=255)
        screen_draw.ellipse((22, 12, 30, 20), fill=90)
        angle = -19.0
        phone_layer = phone_layer.rotate(
            angle, resample=Image.Resampling.BICUBIC, expand=False
        )
        screen = screen.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False)

        phone_mask = Image.new("L", (width, height), 0)
        phone_mask.paste(phone_layer, (141, 83))
        phone_mask = phone_mask.filter(ImageFilter.GaussianBlur(1.3))
        scene = scene + 1120.0 * (np.asarray(phone_mask, dtype=np.float32) / 255.0)

        screen_mask = Image.new("L", (width, height), 0)
        screen_mask.paste(screen, (141, 83))
        screen_mask = screen_mask.filter(ImageFilter.GaussianBlur(1.2))
        scene = scene + 430.0 * (np.asarray(screen_mask, dtype=np.float32) / 255.0)

        # A small warm power brick at the far left adds an interesting mid-tone.
        add_mask(
            lambda d: d.rounded_rectangle((8, 109, 34, 133), radius=5, fill=255),
            980.0,
            2.0,
        )
        add_mask(
            lambda d: d.ellipse((14, 115, 22, 123), fill=255),
            620.0,
            2.2,
        )

        # Slow ambient drift, so consecutive frames are not identical.
        scene = scene + 45.0 * math.sin(t * 0.33) + 18.0 * yn
        return scene
