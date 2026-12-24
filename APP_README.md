# Seek Thermal Viewer for Windows

A native desktop viewer for the **Seek Thermal Compact / CompactXR** USB camera
(USB ID `289D:0010`), including Windows 11 on ARM64. It is a complete,
self-contained app: no Seek Thermal SDK, Visual Studio build, or admin-only
driver package is required beyond the one-time WinUSB setup described below.

![Seek Thermal Viewer demo](docs/images/viewer-demo.png)

## Why this app exists

The repository's original `seekcamera` package is the official Python binding
for the **Seek Thermal OEM SDK**. It requires a proprietary `seekcamera.dll`
from the Seek Thermal SDK 4.x and targets OEM Micro/Mosaic cores. It does not
understand the consumer Seek Compact protocol, and the SDK does not ship a
Windows ARM64 native library. The instructions in the upstream `README.md` are
still valid for OEM SDK users, but they are not the right path for the Compact
camera plugged into this Surface Pro.

This app talks directly to the Compact using the open protocol documented by
the [libseek-thermal](https://github.com/OpenThermal/libseek-thermal) project:

* `libusb-1.0.dll` (official 1.0.30 ARM64/x64 builds are bundled)
* Python `ctypes`, NumPy, Pillow, and Tkinter
* No kernel driver of our own: Windows' Microsoft-signed inbox **WinUSB**
  driver is used for the camera's data interface

## Quick start

1. Double-click **`Seek Camera.bat`** in the repository root.
2. The first time, follow the one-time Windows driver setup below.
3. The viewer opens automatically and starts streaming when the camera is ready.

You can also run it from a terminal:

```powershell
python -m seekthermal_app            # live camera
python -m seekthermal_app --demo     # built-in synthetic camera
python -m seekthermal_app --check    # connect, grab 3 frames, print diagnostics
```

Python 3.10+ with Tkinter is needed. On this laptop Python 3.12 ARM64, NumPy,
and Pillow are already present. On another PC:

```powershell
python -m pip install -r requirements-app.txt
```

The desktop viewer is also the reference implementation for the planned
Meta Quest 3 VR app. See the repository's
[`instructions.md`](./instructions.md) for that project's architecture,
feasibility checks, and phased build plan.

## One-time Windows driver setup

Windows configures drivers and interface GUIDs per USB port. Repeat these two
steps for any USB-C port you want to use. Both USB-C ports on the supplied
Surface Pro 11 are registered.

Before setup, Windows sees the camera's two interfaces but has no driver for
either:

| Interface | USB name | What to do |
|---|---|---|
| Interface 0 | `iAP Interface` — `USB\VID_289D&PID_0010&MI_00` | Bind **WinUsb Device** to this one |
| Interface 1 | `com.thermal.pir206.1` | Leave it alone |

### 1. Bind WinUSB to `iAP Interface`

1. Plug the camera directly into a USB-C data port (not a charge-only adapter).
2. Open **Device Manager** (`Win+X` → Device Manager).
3. Expand **Other devices** (or **Universal Serial Bus controllers**) and find
   **iAP Interface**. Right-click it → **Update driver**.
4. Choose **Browse my computer for drivers** → **Let me pick from a list of
   available drivers on my computer**.
5. On **Select your device's type**, choose **Universal Serial Bus devices**
   and click **Next**. If the class is not listed, untick **Show compatible
   hardware**.
6. Choose **WinUsb Device** under **Manufacturer**, then **WinUsb Device**
   under **Model**, click **Next**, and confirm the compatibility warning with
   **Yes**. On the final page click **Close**.

After this, `iAP Interface` moves under **Universal Serial Bus devices** (it may
be displayed as **WinUsb Device**). The camera will still not appear to the app
until step 2.

### 2. Register the app's device-interface GUID

Generic WinUSB binding does not create the device-interface GUID that libusb
uses to find the interface. Run **`Finish-SeekSetup.bat`** (or press
**Finish setup** on the app's error screen, which launches the same script)
and approve the UAC prompt. It:

* confirms that the `iAP Interface` (`MI_00`) is using WinUSB,
* writes the `DeviceInterfaceGUIDs` value under that interface's
  `Device Parameters` key, and
* power-cycles the camera's USB port and waits for it to return.

The power-cycle is needed because WinUSB can leave a freshly bound IN pipe
halted until the camera is reset. The viewer reconnects automatically. If it
still reports that the camera stopped responding, unplug and re-plug the camera
once. The helper is safe to re-run; its log is at
`C:\ProgramData\SeekThermalViewer\driver-setup.log`.

If you later use a USB-C port that has not been configured, the viewer shows
the driver screen; repeat both steps for that port.

![Driver setup guide](docs/images/viewer-guide.png)

> **Why not Zadig?** On Windows 11 ARM64, custom kernel driver packages face
> stricter signing requirements. The inbox WinUSB driver is signed by Microsoft
> and already available; binding it through Device Manager avoids third-party
> driver packages and certificates.

### Undo

In Device Manager, expand **Universal Serial Bus devices**, right-click
**WinUsb Device** (or **iAP Interface** if it kept its old name), and choose
**Uninstall device**. Unplug and reconnect the
camera to let Windows enumerate it again. The registry GUID can remain; it is
inert without the WinUSB binding.

## Using the viewer

![Driver setup error state](docs/images/viewer-error.png)

* **Palettes** — Ironbow, White Hot, Black Hot, Rainbow, Amber, Viridis,
  Arctic, and Magma.
* **Orientation** — click 0°, 90°, 180°, or 270° (clockwise). Orientation is
  locked while recording.
* **Auto range** — robust 0.5–99.5 percentile auto exposure with temporal
  smoothing. Turning it off or dragging either range handle switches to manual
  signal levels.
* **Denoise** — gentle 3×3 blur, enabled by default. Turn it off for the
  sharpest (and noisiest) raw pixel look.
* **Hover** — a reticle shows the signal level and pixel coordinates under the
  pointer.
* **Freeze** — latches the displayed frame. The camera keeps streaming
  underneath, so recording can continue while the display is frozen.
* **Save snapshot** — writes three files to `Pictures\Seek Thermal\`:
  * `seek-*.png` — colorised image at 4× display size,
  * `seek-*-raw16.png` — 16-bit corrected sensor levels, 207×154, and
  * `seek-*.json` — palette, range, rotation, frame counter, and camera info.
* **Record** — writes a Motion-JPEG AVI to `Videos\Seek Thermal\`. A REC
  indicator with elapsed time is drawn on the live view; the AVI is finalised
  when you stop recording or close the app. The clip uses the palette and
  orientation at the time each frame is captured.

### Keyboard and mouse

| Action | Shortcut |
|---|---|
| Save snapshot | `S` |
| Start/stop recording | `R` |
| Freeze/unfreeze | `Space` |
| Fullscreen | `F11` or double-click the image |
| Leave fullscreen | `Esc` |
| Drag range handles | Mouse drag on the Level range control |

## Diagnostics

```powershell
python -m seekthermal_app --check
python -m seekthermal_app --check --demo
```

`--check` prints the bundled libusb path, visible USB devices, camera
firmware/chip ID, bad-pixel count, and three frames with min/max/mean levels.
Add `--verbose` for protocol debug messages.

Logs:

* App log: `%LOCALAPPDATA%\SeekThermalViewer\seekviewer.log`
* Driver helper log: `%ProgramData%\SeekThermalViewer\driver-setup.log`

Common errors:

* **Camera driver not installed** — WinUSB is not bound to `iAP Interface`
  (see step 1). If it is bound, run `Finish-SeekSetup.bat` for the GUID.
* **No Seek camera found** — the USB device `289D:0010` is not visible to
  Windows. Try another USB-C data port/cable and avoid hubs.
* **Camera is in use** — close other thermal/camera apps or browser WebUSB
  tabs. The viewer reconnects automatically.
* **Camera connection interrupted** — the interface restarted or timed out;
  the worker retries every two seconds and resets the WinUSB IN pipe before
  each frame request. If it persists, unplug and re-plug the camera once to
  power-cycle it.

## Technical notes

* **Frames:** 208×156 raw frames; the visible image is the 207×154 ROI starting
  at (0, 1). Metadata words occupy row 0. Frame IDs: `1` = flat-field
  calibration (FFC), `3` = image, `4` = dead-pixel calibration.
* **Correction:** `corrected = raw + 0x4000 − ffc`. FFC frames arrive
  periodically and are consumed transparently before each image.
* **Bad pixels:** frame `4` is inspected for strong local outliers (5×5 robust
  median test). Bad pixels are replaced with the mean of valid 4-neighbours in
  every frame. This deliberately avoids the older libseek-thermal threshold
  heuristic, which can over-flag pixels on some camera revisions.
* **Transport:** interface 0, bulk IN endpoint `0x81`. Vendor control requests
  use `bmRequestType` `0x41`/`0xC1`, `wValue` = command, `wIndex` = 0.
  Before each image request the app calls `libusb_clear_halt` on endpoint
  `0x81`. WinUSB can otherwise keep the IN pipe halted after an interrupted
  transfer; the camera then answers control commands but never sends image
  data, which looks like a bulk transfer timeout.
* **Throughput:** on this Surface Pro 11 the USB link delivers about 4–6
  frames per second (FFC frames arrive every few images). The status pill shows
  the measured rate, and recordings use it as the AVI frame rate.
* **No firmware writes:** the app only performs the same initialisation as
  libseek-thermal and reads frames. It does not flash or modify the camera.
* **Module layout:**
  * `seekthermal_app/libusb_backend.py` — ctypes wrapper + transport
  * `seekthermal_app/protocol.py` — Compact protocol and FFC/frame state
  * `seekthermal_app/processing.py` — palettes, auto range, rotation, bad pixels
  * `seekthermal_app/service.py` — background thread and auto-reconnect
  * `seekthermal_app/recording.py` — snapshots and MJPEG AVI writer
  * `seekthermal_app/ui.py`, `widgets.py`, `guide.py` — Tkinter interface
  * `seekthermal_app/demo.py` — synthetic camera using the same protocol
  * `tests/` — protocol, processing, recording, and background-service tests

Run the tests with:

```powershell
python -m unittest discover -s tests -v
```

## Limitations

* **Relative signal levels, not °C.** The Compact's raw frames are radiometric
  sensor levels. Factory temperature calibration is not exposed by this
  protocol (libseek-thermal likewise states that absolute temperatures are not
  supported). The numbers in the UI and snapshot metadata are relative levels,
  not calibrated temperatures.
* The viewer supports the **Compact / CompactXR** (`289D:0010`). The
  CompactPRO (`289D:0011`) uses a different frame layout and is not implemented
  here.
* The Seek Nano and other Seek models are not supported.
* Windows 10/11 x64 and ARM64 are supported by design; the app has been
  exercised on Windows 11 ARM64 with a physical Seek Compact. Physical hardware
  still needs the one-time WinUSB binding described above. Use the built-in
  **Try demo** button to verify the interface before setting up the driver.

## Third-party components

* **libusb 1.0.30** — LGPL-2.1-or-later. The DLLs under
  `seekthermal_app/native/` are unmodified binaries from the official release.
  See `seekthermal_app/native/LIBUSB_COPYING.txt`.
* Protocol knowledge from **libseek-thermal** — MIT license. Attribution is in
  `seekthermal_app/THIRD_PARTY_NOTICES.md`.
* Application icon generated for this project.
