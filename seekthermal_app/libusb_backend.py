"""Small ctypes wrapper around libusb-1.0 for the Seek camera transport.

The Windows wheels for CPython do not include libusb, so the app bundles
libusb's official Windows binaries (ARM64 and x64) under ``native/``.  Only the
handful of libusb calls needed by the camera are wrapped here.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import platform
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .errors import (
    AccessDeniedError,
    DeviceBusyError,
    DriverMissingError,
    NoDeviceError,
    TransferTimeoutError,
    UsbLibraryError,
    UsbTransferError,
)

SEEK_VENDOR_ID = 0x289D
SEEK_COMPACT_PRODUCT_ID = 0x0010

# libusb constants (from libusb.h)
LIBUSB_SUCCESS = 0
LIBUSB_ERROR_IO = -1
LIBUSB_ERROR_INVALID_PARAM = -2
LIBUSB_ERROR_ACCESS = -3
LIBUSB_ERROR_NO_DEVICE = -4
LIBUSB_ERROR_NOT_FOUND = -5
LIBUSB_ERROR_BUSY = -6
LIBUSB_ERROR_TIMEOUT = -7
LIBUSB_ERROR_OVERFLOW = -8
LIBUSB_ERROR_PIPE = -9
LIBUSB_ERROR_INTERRUPTED = -10
LIBUSB_ERROR_NO_MEM = -11
LIBUSB_ERROR_NOT_SUPPORTED = -12
LIBUSB_ERROR_OTHER = -99

LIBUSB_SPEED_NAMES = {
    0: "unknown",
    1: "low speed (1.5 Mbps)",
    2: "full speed (12 Mbps)",
    3: "high speed (480 Mbps)",
    4: "SuperSpeed (5 Gbps)",
    5: "SuperSpeed+ (10 Gbps)",
}

_ERROR_NAMES = {
    LIBUSB_ERROR_IO: "input/output error",
    LIBUSB_ERROR_INVALID_PARAM: "invalid parameter",
    LIBUSB_ERROR_ACCESS: "access denied",
    LIBUSB_ERROR_NO_DEVICE: "the camera was disconnected",
    LIBUSB_ERROR_NOT_FOUND: "no compatible USB driver is bound",
    LIBUSB_ERROR_BUSY: "the interface is busy",
    LIBUSB_ERROR_TIMEOUT: "the USB transfer timed out",
    LIBUSB_ERROR_OVERFLOW: "USB data overflow",
    LIBUSB_ERROR_PIPE: "USB endpoint stalled",
    LIBUSB_ERROR_INTERRUPTED: "the USB transfer was interrupted",
    LIBUSB_ERROR_NO_MEM: "out of memory",
    LIBUSB_ERROR_NOT_SUPPORTED: "operation not supported by this USB driver",
    LIBUSB_ERROR_OTHER: "unspecified USB error",
}


@dataclass(frozen=True)
class UsbDeviceSummary:
    vendor_id: int
    product_id: int
    bus_number: int
    device_address: int
    speed: int
    device_class: int
    device_subclass: int
    device_protocol: int

    @property
    def usb_id(self) -> str:
        return f"{self.vendor_id:04X}:{self.product_id:04X}"

    @property
    def speed_name(self) -> str:
        return LIBUSB_SPEED_NAMES.get(self.speed, "unknown speed")


class _DeviceDescriptor(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8),
        ("bDescriptorType", ctypes.c_uint8),
        ("bcdUSB", ctypes.c_uint16),
        ("bDeviceClass", ctypes.c_uint8),
        ("bDeviceSubClass", ctypes.c_uint8),
        ("bDeviceProtocol", ctypes.c_uint8),
        ("bMaxPacketSize0", ctypes.c_uint8),
        ("idVendor", ctypes.c_uint16),
        ("idProduct", ctypes.c_uint16),
        ("bcdDevice", ctypes.c_uint16),
        ("iManufacturer", ctypes.c_uint8),
        ("iProduct", ctypes.c_uint8),
        ("iSerialNumber", ctypes.c_uint8),
        ("bNumConfigurations", ctypes.c_uint8),
    ]


_libusb_cache: dict[str, ctypes.CDLL] = {}
_libusb_cache_lock = threading.Lock()


def _native_directory() -> Path:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        folder = "arm64"
    elif machine in ("amd64", "x86_64", "x64"):
        folder = "x64"
    else:
        folder = machine or "unknown"
    return Path(__file__).resolve().parent / "native" / folder


def resolve_libusb_path() -> Path:
    """Return the bundled libusb DLL for this interpreter's CPU architecture."""

    override = os.environ.get("SEEKTHERMAL_LIBUSB_PATH")
    if override:
        path = Path(override).expanduser()
        if path.is_dir():
            path = path / ("libusb-1.0.dll" if os.name == "nt" else "libusb-1.0.so")
        if not path.is_file():
            raise UsbLibraryError(
                "The libusb library configured in SEEKTHERMAL_LIBUSB_PATH was not found.",
                detail=str(path),
            )
        return path

    if os.name == "nt":
        path = _native_directory() / "libusb-1.0.dll"
        if not path.is_file():
            raise UsbLibraryError(
                "This build does not include libusb for this CPU architecture.",
                detail=(
                    f"Expected {path}. This app ships ARM64 and x64 libusb binaries; "
                    "32-bit Python is not supported."
                ),
            )
        return path

    name = ctypes.util.find_library("usb-1.0")
    if not name:
        raise UsbLibraryError(
            "libusb-1.0 was not found on this system.",
            detail="Install libusb-1.0-0 (Linux) or use the Windows build.",
        )
    return Path(name)


def _configure_libusb(lib: ctypes.CDLL) -> None:
    lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_init.restype = ctypes.c_int
    lib.libusb_exit.argtypes = [ctypes.c_void_p]
    lib.libusb_exit.restype = None
    lib.libusb_get_device_list.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
    ]
    lib.libusb_get_device_list.restype = ctypes.c_ssize_t
    lib.libusb_free_device_list.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_int,
    ]
    lib.libusb_free_device_list.restype = None
    lib.libusb_get_device_descriptor.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_DeviceDescriptor),
    ]
    lib.libusb_get_device_descriptor.restype = ctypes.c_int
    lib.libusb_get_bus_number.argtypes = [ctypes.c_void_p]
    lib.libusb_get_bus_number.restype = ctypes.c_uint8
    lib.libusb_get_device_address.argtypes = [ctypes.c_void_p]
    lib.libusb_get_device_address.restype = ctypes.c_uint8
    lib.libusb_get_device_speed.argtypes = [ctypes.c_void_p]
    lib.libusb_get_device_speed.restype = ctypes.c_int
    lib.libusb_error_name.argtypes = [ctypes.c_int]
    lib.libusb_error_name.restype = ctypes.c_char_p
    lib.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_open.restype = ctypes.c_int
    lib.libusb_close.argtypes = [ctypes.c_void_p]
    lib.libusb_close.restype = None
    lib.libusb_get_configuration.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint8),
    ]
    lib.libusb_get_configuration.restype = ctypes.c_int
    lib.libusb_set_configuration.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.libusb_set_configuration.restype = ctypes.c_int
    lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.libusb_claim_interface.restype = ctypes.c_int
    lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.libusb_release_interface.restype = ctypes.c_int
    lib.libusb_control_transfer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint16,
        ctypes.c_uint16,
        ctypes.c_void_p,
        ctypes.c_uint16,
        ctypes.c_uint32,
    ]
    lib.libusb_control_transfer.restype = ctypes.c_int
    lib.libusb_bulk_transfer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint8,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int),
        ctypes.c_uint32,
    ]
    lib.libusb_bulk_transfer.restype = ctypes.c_int
    lib.libusb_clear_halt.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
    lib.libusb_clear_halt.restype = ctypes.c_int


def _load_libusb() -> ctypes.CDLL:
    path = resolve_libusb_path()
    key = str(path.resolve())
    with _libusb_cache_lock:
        cached = _libusb_cache.get(key)
        if cached is not None:
            return cached
        try:
            if os.name == "nt":
                os.add_dll_directory(str(path.parent))
            lib = ctypes.CDLL(key)
        except OSError as exc:
            raise UsbLibraryError(
                "Could not load libusb.",
                detail=f"{path}: {exc}",
            ) from exc
        _configure_libusb(lib)
        _libusb_cache[key] = lib
        return lib


def describe_libusb_error(lib: ctypes.CDLL, code: int) -> str:
    """Return a readable message for a negative libusb status code."""

    label = f"libusb error {code}"
    try:
        raw = lib.libusb_error_name(code)
        if raw:
            label = raw.decode("ascii", errors="replace")
    except Exception:
        pass
    friendly = _ERROR_NAMES.get(code)
    if friendly:
        return f"{friendly} ({label})"
    return label


class UsbHandle:
    """An open libusb device handle (owned by a :class:`LibusbContext`)."""

    def __init__(
        self,
        lib: ctypes.CDLL,
        handle: ctypes.c_void_p,
        info: UsbDeviceSummary,
    ) -> None:
        self._lib = lib
        self._handle = ctypes.c_void_p(handle.value)
        self.info = info
        self._claimed: set[int] = set()
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _error(self, code: int, action: str) -> UsbTransferError:
        message = describe_libusb_error(self._lib, code)
        if code == LIBUSB_ERROR_TIMEOUT:
            return TransferTimeoutError(f"{action}: {message}")
        return UsbTransferError(f"{action}: {message}")

    def get_configuration(self) -> int:
        value = ctypes.c_uint8()
        code = self._lib.libusb_get_configuration(
            self._handle, ctypes.byref(value)
        )
        if code != LIBUSB_SUCCESS:
            raise self._error(code, "Could not read USB configuration")
        return int(value.value)

    def set_configuration(self, configuration: int) -> None:
        code = self._lib.libusb_set_configuration(
            self._handle, int(configuration)
        )
        if code != LIBUSB_SUCCESS:
            raise self._error(code, "Could not set USB configuration")

    def claim_interface(self, interface: int) -> None:
        code = self._lib.libusb_claim_interface(self._handle, int(interface))
        if code != LIBUSB_SUCCESS:
            if code == LIBUSB_ERROR_BUSY:
                raise DeviceBusyError(
                    "Another application is using the Seek camera.",
                    detail=describe_libusb_error(self._lib, code),
                )
            if code == LIBUSB_ERROR_ACCESS:
                raise AccessDeniedError(
                    "Windows denied access to the Seek camera interface.",
                    detail=describe_libusb_error(self._lib, code),
                )
            raise self._error(code, f"Could not claim camera interface {interface}")
        self._claimed.add(int(interface))

    def release_interface(self, interface: int) -> None:
        if self._closed:
            return
        code = self._lib.libusb_release_interface(self._handle, int(interface))
        self._claimed.discard(int(interface))
        if code != LIBUSB_SUCCESS:
            raise self._error(code, f"Could not release camera interface {interface}")

    def control_transfer(
        self,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data: bytes | None,
        length: int,
        timeout_ms: int,
    ) -> bytes:
        """Perform a vendor control transfer and return the IN payload."""

        if self._closed:
            raise UsbTransferError("The USB device handle is closed.")

        if data is None:
            buffer = ctypes.create_string_buffer(max(1, length))
        else:
            raw = bytes(data)
            buffer = ctypes.create_string_buffer(raw, max(1, len(raw)))

        code = self._lib.libusb_control_transfer(
            self._handle,
            int(request_type),
            int(request),
            int(value),
            int(index),
            ctypes.cast(buffer, ctypes.c_void_p),
            int(length),
            int(timeout_ms),
        )
        if code < 0:
            raise self._error(code, "USB control transfer failed")
        return buffer.raw[:code]

    def bulk_transfer_in(
        self,
        endpoint: int,
        length: int,
        timeout_ms: int,
    ) -> bytes:
        return self._bulk_transfer(0x80, endpoint, length, timeout_ms)

    def bulk_transfer_out(
        self,
        endpoint: int,
        data: bytes,
        timeout_ms: int,
    ) -> int:
        return self._bulk_transfer(0x00, endpoint, data, timeout_ms, out=True)

    def _bulk_transfer(
        self,
        direction: int,
        endpoint: int,
        payload: bytes | int,
        timeout_ms: int,
        *,
        out: bool = False,
    ) -> bytes | int:
        if self._closed:
            raise UsbTransferError("The USB device handle is closed.")

        if out:
            raw = bytes(payload)  # type: ignore[arg-type]
            length = len(raw)
            buffer = ctypes.create_string_buffer(raw, max(1, length))
        else:
            length = int(payload)  # type: ignore[arg-type]
            buffer = ctypes.create_string_buffer(max(1, length))

        transferred = ctypes.c_int(0)
        code = self._lib.libusb_bulk_transfer(
            self._handle,
            int(endpoint) | direction,
            ctypes.cast(buffer, ctypes.c_void_p),
            length,
            ctypes.byref(transferred),
            int(timeout_ms),
        )
        if code < 0:
            raise self._error(code, "USB bulk transfer failed")
        if out:
            return int(transferred.value)
        return buffer.raw[: transferred.value]

    def clear_halt(self, endpoint: int) -> None:
        """Clear a stalled endpoint and reset its data toggle.

        WinUSB keeps an IN pipe halted after a stall (for example if a frame
        request is interrupted).  The camera otherwise starts answering control
        commands again but never sends bulk image data, which shows up as a
        bulk-transfer timeout.  Calling ``ClearPipe`` before each frame request
        makes WinUSB recover the same way Linux does implicitly.
        """

        if self._closed:
            raise UsbTransferError("The USB device handle is closed.")
        code = self._lib.libusb_clear_halt(self._handle, int(endpoint))
        if code != LIBUSB_SUCCESS:
            raise self._error(code, f"Could not clear USB endpoint 0x{endpoint:02X}")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._claim_interface_cleanup()
        try:
            self._lib.libusb_close(self._handle)
        finally:
            self._handle = None

    def _claim_interface_cleanup(self) -> None:
        for interface in sorted(self._claimed):
            try:
                self._lib.libusb_release_interface(self._handle, interface)
            except Exception:
                pass
        self._claimed.clear()


class LibusbContext:
    """A libusb session.  Must stay alive for as long as its handles are used."""

    def __init__(self) -> None:
        self._lib = _load_libusb()
        self._ctx = ctypes.c_void_p()
        self._closed = False
        code = self._lib.libusb_init(ctypes.byref(self._ctx))
        if code != LIBUSB_SUCCESS:
            self._ctx = ctypes.c_void_p()
            raise UsbLibraryError(
                "Could not initialize libusb.",
                detail=describe_libusb_error(self._lib, code),
            )

    def __enter__(self) -> "LibusbContext":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _enumerate_raw(self):
        devices = ctypes.POINTER(ctypes.c_void_p)()
        count = self._lib.libusb_get_device_list(
            self._ctx, ctypes.byref(devices)
        )
        if count < 0:
            raise UsbTransferError(
                "Could not enumerate USB devices.",
                detail=describe_libusb_error(self._lib, int(count)),
            )
        return devices, int(count)

    def _read_summary(self, device: ctypes.c_void_p) -> UsbDeviceSummary | None:
        descriptor = _DeviceDescriptor()
        code = self._lib.libusb_get_device_descriptor(
            device, ctypes.byref(descriptor)
        )
        if code != LIBUSB_SUCCESS:
            return None
        return UsbDeviceSummary(
            vendor_id=int(descriptor.idVendor),
            product_id=int(descriptor.idProduct),
            bus_number=int(self._lib.libusb_get_bus_number(device)),
            device_address=int(self._lib.libusb_get_device_address(device)),
            speed=int(self._lib.libusb_get_device_speed(device)),
            device_class=int(descriptor.bDeviceClass),
            device_subclass=int(descriptor.bDeviceSubClass),
            device_protocol=int(descriptor.bDeviceProtocol),
        )

    def list_devices(
        self,
        vendor_id: int | None = None,
        product_id: int | None = None,
    ) -> list[UsbDeviceSummary]:
        devices, count = self._enumerate_raw()
        try:
            result: list[UsbDeviceSummary] = []
            for index in range(count):
                try:
                    device = devices[index]
                except (IndexError, ValueError):
                    break
                summary = self._read_summary(device)
                if summary is None:
                    continue
                if vendor_id is not None and summary.vendor_id != vendor_id:
                    continue
                if product_id is not None and summary.product_id != product_id:
                    continue
                result.append(summary)
            return result
        finally:
            self._lib.libusb_free_device_list(devices, 1)

    def open_device(
        self,
        vendor_id: int,
        product_id: int,
        *,
        interface: int = 0,
    ) -> UsbHandle:
        """Open the first matching USB device and claim its camera interface."""

        if self._closed:
            raise UsbTransferError("The libusb session is closed.")

        devices, count = self._enumerate_raw()
        matches: list[tuple[ctypes.c_void_p, UsbDeviceSummary]] = []
        try:
            for index in range(count):
                try:
                    device = devices[index]
                except (IndexError, ValueError):
                    break
                summary = self._read_summary(device)
                if summary is None:
                    continue
                if (
                    summary.vendor_id == vendor_id
                    and summary.product_id == product_id
                ):
                    matches.append((ctypes.c_void_p(device), summary))

            if not matches:
                raise NoDeviceError(
                    f"No Seek Thermal camera ({vendor_id:04X}:{product_id:04X}) is connected."
                )

            errors: list[tuple[int, UsbDeviceSummary]] = []
            for device, summary in matches:
                handle = ctypes.c_void_p()
                code = self._lib.libusb_open(device, ctypes.byref(handle))
                if code == LIBUSB_SUCCESS:
                    usb_handle = UsbHandle(self._lib, handle, summary)
                    try:
                        configuration = usb_handle.get_configuration()
                        if configuration != 1:
                            usb_handle.set_configuration(1)
                        usb_handle.claim_interface(interface)
                    except Exception:
                        usb_handle.close()
                        raise
                    return usb_handle
                errors.append((int(code), summary))
        finally:
            self._lib.libusb_free_device_list(devices, 1)

        codes = {code for code, _ in errors}
        detail = ", ".join(
            f"{describe_libusb_error(self._lib, code)} "
            f"(USB {summary.usb_id}, bus {summary.bus_number}, "
            f"address {summary.device_address})"
            for code, summary in errors
        )

        if LIBUSB_ERROR_ACCESS in codes:
            raise AccessDeniedError(
                "Windows denied access to the Seek camera.", detail=detail
            )
        if LIBUSB_ERROR_BUSY in codes:
            raise DeviceBusyError(
                "The Seek camera is being used by another application.",
                detail=detail,
            )
        if codes & {
            LIBUSB_ERROR_NOT_FOUND,
            LIBUSB_ERROR_NOT_SUPPORTED,
        }:
            raise DriverMissingError(
                "The Seek camera is connected, but Windows has not assigned a "
                "compatible USB driver to its data interface.",
                detail=detail,
                vendor_id=vendor_id,
                product_id=product_id,
            )

        raise UsbTransferError(
            "Could not open the Seek camera.", detail=detail
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._lib.libusb_exit(self._ctx)
        finally:
            self._ctx = ctypes.c_void_p()

    def __del__(self) -> None:
        # Avoid noisy interpreter-shutdown errors from ctypes.
        try:
            self.close()
        except Exception:
            pass


class SeekUsbTransport:
    """libusb transport for the Seek Compact (289d:0010).

    The Seek Compact exposes interface 0 with two 512-byte bulk endpoints.  The
    camera's vendor commands are control transfers to interface 0; image data is
    read from IN endpoint 0x81.
    """

    def __init__(
        self,
        vendor_id: int = SEEK_VENDOR_ID,
        product_id: int = SEEK_COMPACT_PRODUCT_ID,
        *,
        timeout_ms: int = 1000,
    ) -> None:
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.timeout_ms = timeout_ms
        self._ctx: LibusbContext | None = None
        self._handle: UsbHandle | None = None
        self._endpoint_in = 0x81
        self._endpoint_out = 0x01
        self._interface = 0

    @property
    def is_open(self) -> bool:
        return self._handle is not None and not self._handle.closed

    @property
    def info(self) -> UsbDeviceSummary | None:
        if self._handle is None:
            return None
        return self._handle.info

    def open(self) -> None:
        if self.is_open:
            return
        self.close()
        context = LibusbContext()
        try:
            handle = context.open_device(
                self.vendor_id,
                self.product_id,
                interface=self._interface,
            )
        except Exception:
            context.close()
            raise
        self._ctx = context
        self._handle = handle

    def close(self) -> None:
        handle, self._handle = self._handle, None
        context, self._ctx = self._ctx, None
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
        if context is not None:
            try:
                context.close()
            except Exception:
                pass

    def __enter__(self) -> "SeekUsbTransport":
        self.open()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _require_handle(self) -> UsbHandle:
        if self._handle is None:
            raise UsbTransferError("The Seek USB transport is not open.")
        return self._handle

    def control_in(self, request: int, length: int, timeout_ms: int | None = None) -> bytes:
        handle = self._require_handle()
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        payload = handle.control_transfer(
            0xC1, request, 0, 0, None, length, timeout
        )
        if len(payload) != length:
            raise UsbTransferError(
                f"Short control read for command 0x{request:02X}: "
                f"expected {length} bytes, received {len(payload)}."
            )
        return payload

    def control_out(self, request: int, data: bytes, timeout_ms: int | None = None) -> None:
        handle = self._require_handle()
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        payload = bytes(data)
        result = handle.control_transfer(
            0x41, request, 0, 0, payload, len(payload), timeout
        )
        if len(result) != len(payload):
            # libusb has no data stage for OUT, so a successful call normally
            # returns zero bytes.  Some backends echo the payload length.
            raise UsbTransferError(
                f"Control write for command 0x{request:02X} returned an "
                f"unexpected length ({len(result)})."
            )

    def bulk_in(
        self,
        length: int,
        *,
        endpoint: int | None = None,
        timeout_ms: int | None = None,
    ) -> bytes:
        handle = self._require_handle()
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        return handle.bulk_transfer_in(
            self._endpoint_in if endpoint is None else endpoint,
            length,
            timeout,
        )

    def bulk_out(
        self,
        data: bytes,
        *,
        endpoint: int | None = None,
        timeout_ms: int | None = None,
    ) -> int:
        handle = self._require_handle()
        timeout = self.timeout_ms if timeout_ms is None else timeout_ms
        return handle.bulk_transfer_out(
            self._endpoint_out if endpoint is None else endpoint,
            data,
            timeout,
        )

    def clear_halt(self, endpoint: int | None = None) -> None:
        handle = self._require_handle()
        handle.clear_halt(self._endpoint_in if endpoint is None else endpoint)


def is_running_on_arm64() -> bool:
    return platform.machine().lower() in ("arm64", "aarch64")


def platform_summary() -> str:
    return (
        f"{platform.system()} {platform.release()} / {platform.machine()} / "
        f"Python {platform.python_version()} ({sys.maxsize.bit_length() + 1}-bit)"
    )
