"""Desktop viewer for the Seek Thermal Compact / CompactXR USB camera.

This app is independent from the Seek Thermal SDK.  It talks to the camera
through libusb and implements the USB protocol used by the Seek Compact
family (USB IDs 289d:0010 and 289d:0011).
"""

from __future__ import annotations

__all__ = ["__version__", "APP_NAME"]

APP_NAME = "Seek Thermal Viewer"
__version__ = "1.0.0"
