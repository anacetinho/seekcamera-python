"""Error types shared by the USB transport, camera driver, and UI."""

from __future__ import annotations


class SeekAppError(Exception):
    """Base class for errors that can be presented directly to the user."""

    code = "UNKNOWN"
    title = "Camera error"

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class NoDeviceError(SeekAppError):
    code = "NO_DEVICE"
    title = "No Seek camera found"


class DriverMissingError(SeekAppError):
    code = "DRIVER_MISSING"
    title = "Camera driver not installed"

    def __init__(
        self,
        message: str,
        *,
        detail: str | None = None,
        vendor_id: int = 0x289D,
        product_id: int = 0x0010,
    ) -> None:
        super().__init__(message, detail=detail)
        self.vendor_id = vendor_id
        self.product_id = product_id


class AccessDeniedError(SeekAppError):
    code = "ACCESS_DENIED"
    title = "Camera is busy"


class DeviceBusyError(SeekAppError):
    code = "DEVICE_BUSY"
    title = "Camera is in use"


class UsbTransferError(SeekAppError):
    code = "USB_ERROR"
    title = "USB communication error"


class TransferTimeoutError(UsbTransferError):
    code = "TIMEOUT"
    title = "Camera stopped responding"


class ProtocolError(SeekAppError):
    code = "PROTOCOL_ERROR"
    title = "Unexpected camera response"


class UsbLibraryError(SeekAppError):
    code = "USB_LIBRARY_ERROR"
    title = "USB library unavailable"
