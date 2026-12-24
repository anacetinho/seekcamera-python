"""Background camera worker.

The worker owns the USB device and continuously publishes the newest corrected
frame.  It reconnects automatically after a disconnect or after the Windows
driver becomes available, so the UI can simply poll shared state.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

from .demo import DemoTransport
from .errors import SeekAppError
from .libusb_backend import (
    SEEK_COMPACT_PRODUCT_ID,
    SEEK_VENDOR_ID,
    SeekUsbTransport,
)
from .processing import FrameStats, compute_stats
from .protocol import SeekFrame, SeekThermalCompact

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeviceDetails:
    name: str = "Seek Thermal Compact"
    usb_id: str = "289D:0010"
    firmware: str = ""
    bus: str = ""
    speed: str = ""
    dead_pixels: int = 0
    demo: bool = False


@dataclass
class ServiceStatus:
    state: str = "idle"  # idle | connecting | live | error | stopped
    error: SeekAppError | None = None
    demo: bool = False


class CameraService:
    """Owns the camera thread and exposes the latest frame as shared state."""

    def __init__(
        self,
        *,
        demo: bool = False,
        retry_interval: float = 2.0,
        demo_frame_interval: float = 0.085,
    ) -> None:
        self.demo = demo
        self.retry_interval = max(0.2, float(retry_interval))
        self.demo_frame_interval = max(0.0, float(demo_frame_interval))
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest: SeekFrame | None = None
        self._stats: FrameStats | None = None
        self._status = ServiceStatus(
            state="connecting" if demo else "idle", demo=demo
        )
        self._details = DeviceDetails(demo=demo)
        self._fps = 0.0
        self._arrivals: deque[float] = deque(maxlen=48)

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._fps = 0.0
        self._arrivals.clear()
        with self._lock:
            self._status = ServiceStatus(state="connecting", demo=self.demo)
        self._thread = threading.Thread(
            target=self._run,
            name="seek-camera-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            if self._status.state not in ("error",):
                self._status = ServiceStatus(state="stopped", demo=self.demo)

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def latest(self) -> tuple[SeekFrame | None, FrameStats | None, float, ServiceStatus, DeviceDetails]:
        with self._lock:
            return (
                self._latest,
                self._stats,
                self._fps,
                self._status,
                self._details,
            )

    # ------------------------------------------------------------------
    # Worker implementation
    # ------------------------------------------------------------------
    def _publish_error(self, error: SeekAppError) -> None:
        with self._lock:
            self._status = ServiceStatus(
                state="error", error=error, demo=self.demo
            )

    def _run(self) -> None:
        while not self._stop_event.is_set():
            camera: SeekThermalCompact | None = None
            try:
                camera = self._make_camera()
                camera.open()
                details = self._describe(camera)
                with self._lock:
                    self._status = ServiceStatus(state="live", demo=self.demo)
                    self._details = details
                self._capture_loop(camera)
            except SeekAppError as exc:
                if not self._stop_event.is_set():
                    log.warning("Camera error: %s", exc)
                    self._publish_error(exc)
            except Exception as exc:  # pragma: no cover - defensive boundary
                log.exception("Unexpected camera worker failure")
                if not self._stop_event.is_set():
                    self._publish_error(
                        SeekAppError(
                            "Unexpected camera error.",
                            detail=f"{type(exc).__name__}: {exc}",
                        )
                    )
            finally:
                if camera is not None:
                    try:
                        camera.close()
                    except Exception:
                        pass

            if self._stop_event.is_set():
                break
            self._stop_event.wait(self.retry_interval)

        with self._lock:
            if self._status.state not in ("error",):
                self._status = ServiceStatus(state="stopped", demo=self.demo)

    def _make_camera(self) -> SeekThermalCompact:
        if self.demo:
            transport = DemoTransport(frame_interval=self.demo_frame_interval)
        else:
            transport = SeekUsbTransport(
                vendor_id=SEEK_VENDOR_ID,
                product_id=SEEK_COMPACT_PRODUCT_ID,
            )
        return SeekThermalCompact(transport)

    def _describe(self, camera: SeekThermalCompact) -> DeviceDetails:
        if self.demo:
            return DeviceDetails(
                name="Seek Thermal Compact (demo)",
                usb_id="SIMULATED",
                firmware=camera.firmware_display or "demo",
                bus="demo",
                speed="simulated USB stream",
                dead_pixels=camera.dead_pixel_count,
                demo=True,
            )

        transport = camera.transport
        info = getattr(transport, "info", None)
        usb_id = f"{SEEK_VENDOR_ID:04X}:{SEEK_COMPACT_PRODUCT_ID:04X}"
        bus = ""
        speed = ""
        if info is not None:
            usb_id = info.usb_id
            bus = f"bus {info.bus_number}, address {info.device_address}"
            speed = info.speed_name
        return DeviceDetails(
            name="Seek Thermal Compact",
            usb_id=usb_id,
            firmware=camera.firmware_display,
            bus=bus,
            speed=speed,
            dead_pixels=camera.dead_pixel_count,
            demo=False,
        )

    def _capture_loop(self, camera: SeekThermalCompact) -> None:
        while not self._stop_event.is_set():
            frame = camera.read_frame()
            stats = compute_stats(frame.image)
            now = time.monotonic()
            self._arrivals.append(now)
            while self._arrivals and now - self._arrivals[0] > 2.0:
                self._arrivals.popleft()
            if len(self._arrivals) >= 2:
                span = self._arrivals[-1] - self._arrivals[0]
                fps = (len(self._arrivals) - 1) / span if span > 0 else 0.0
            else:
                fps = 0.0
            with self._lock:
                self._latest = frame
                self._stats = stats
                self._fps = fps
