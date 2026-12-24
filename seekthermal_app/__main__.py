"""Command-line entry point for Seek Thermal Viewer."""

from __future__ import annotations

import argparse
import logging
import os
import platform
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import APP_NAME, __version__

log = logging.getLogger(__name__)


def app_data_directory() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "SeekThermalViewer"
    return Path.home() / ".local" / "share" / "seekthermal-viewer"


def configure_logging(*, verbose: bool = False, console: bool = False) -> Path:
    directory = app_data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / "seekviewer.log"
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        pass
    if console:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        root.addHandler(stream)
    return log_path


def _print_platform() -> None:
    from .libusb_backend import platform_summary, resolve_libusb_path
    from .recording import default_capture_directory

    print(f"{APP_NAME} {__version__}")
    print(f"Platform : {platform_summary()}")
    try:
        print(f"libusb   : {resolve_libusb_path()}")
    except Exception as exc:
        print(f"libusb   : {exc}")
    try:
        print(f"Snapshots: {default_capture_directory('snapshots')}")
        print(f"Videos   : {default_capture_directory('videos')}")
    except Exception as exc:
        print(f"Output   : {exc}")


def run_check(*, demo: bool, verbose: bool) -> int:
    """Connect and grab a few frames, printing a diagnostic report."""

    from .demo import DemoTransport
    from .errors import SeekAppError
    from .libusb_backend import (
        SEEK_COMPACT_PRODUCT_ID,
        SEEK_VENDOR_ID,
        LibusbContext,
        SeekUsbTransport,
    )
    from .protocol import SeekThermalCompact
    from .processing import compute_stats

    _print_platform()
    print()

    if demo:
        print("Mode     : demo transport")
        transport = DemoTransport(frame_interval=0.02)
    else:
        print("Mode     : physical USB camera")
        try:
            with LibusbContext() as context:
                devices = context.list_devices(SEEK_VENDOR_ID, SEEK_COMPACT_PRODUCT_ID)
            if devices:
                for device in devices:
                    print(
                        "USB      : "
                        f"{device.usb_id} bus {device.bus_number} "
                        f"address {device.device_address} ({device.speed_name})"
                    )
            else:
                print("USB      : no 289D:0010 device found")
                all_devices = []
                with LibusbContext() as context:
                    all_devices = context.list_devices()
                print(f"USB      : {len(all_devices)} USB device(s) visible to libusb")
        except SeekAppError as exc:
            print(f"USB scan failed: {exc.title}: {exc.message}")
            if exc.detail:
                print(f"  {exc.detail}")
            return 1
        transport = SeekUsbTransport(
            vendor_id=SEEK_VENDOR_ID,
            product_id=SEEK_COMPACT_PRODUCT_ID,
        )

    camera = SeekThermalCompact(transport)
    try:
        camera.open()
        print("Status   : connected")
        print(f"Firmware : {camera.firmware_display or '(not reported)'}")
        print(f"Chip ID  : {camera.chip_id.hex(' ')}")
        print(f"Bad px   : {camera.dead_pixel_count}")
        for index in range(3):
            frame = camera.read_frame()
            stats = compute_stats(frame.image)
            print(
                f"Frame {index + 1}: id={frame.frame_id} "
                f"counter={frame.frame_counter} "
                f"min={stats.minimum} max={stats.maximum} "
                f"mean={stats.mean:.1f} ffc_updated={frame.ffc_updated}"
            )
        return 0
    except SeekAppError as exc:
        print("Status   : failed")
        print(f"Error    : {exc.title}: {exc.message}")
        if exc.detail:
            print(f"Detail   : {exc.detail}")
        if exc.code == "DRIVER_MISSING":
            print(
                "Hint     : bind Microsoft's WinUSB driver to 'iAP Interface' "
                "(USB\\VID_289D&PID_0010&MI_00) and run Finish-SeekSetup."
            )
            print("Guide    : open the app's Driver guide for visual steps.")
        return 1
    except Exception as exc:
        print(f"Status   : failed with an unexpected error: {type(exc).__name__}: {exc}")
        if verbose:
            raise
        return 1
    finally:
        try:
            camera.close()
        except Exception:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="seekthermal_app",
        description="Live viewer for the Seek Thermal Compact / CompactXR USB camera.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="use the built-in synthetic camera instead of USB hardware",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="connect, grab three frames, print diagnostics, and exit",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="enable debug logging",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    log_path = configure_logging(verbose=args.verbose, console=args.check)
    log.info("Starting %s %s on %s", APP_NAME, __version__, platform.platform())

    if args.check:
        return run_check(demo=args.demo, verbose=args.verbose)

    try:
        from .ui import run_app
    except Exception as exc:
        log.exception("Could not import the GUI")
        print(
            f"Could not start the viewer: {type(exc).__name__}: {exc}\n"
            f"Log file: {log_path}"
        )
        return 1
    try:
        run_app(demo=args.demo)
    except Exception:
        log.exception("Unhandled GUI error")
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
