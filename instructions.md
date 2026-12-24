# Meta Quest 3 Thermal Overlay — Frontier Model Brief

Prepared: 2026-12-23  
Repository: private fork of `seekthermal/seekcamera-python`  
Target: a stand-alone Meta Quest 3 app that displays a live Seek Thermal
Compact feed in a panel on the right side of the view, with Meta Quest 3
color passthrough visible everywhere else.

> **Status in one sentence:** The Seek Compact USB protocol is implemented and
> hardware-verified on the Windows desktop; **nothing for Quest, Android,
> Unity, or Unreal has been built or tested yet.** The first job is a small
> on-headset USB feasibility spike, not a large app.

---

## 1. Mission and target experience

The operator wants a "plug and play" Meta Quest 3 experience:

- The real world is visible around the user as **color passthrough**.
- A **live thermal view** sits on the **right side of the viewport**, like a
  head-up overlay. The rest of the viewport stays real-world passthrough.
- The Seek Thermal Compact / CompactXR camera is connected to the **Quest 3's
  USB-C port** (the headset is the USB host).
- The app must be robust: start with or without the camera attached, request
  USB access, show live video, survive unplug/replug, and persist settings.
- This is a personal/developer-mode/sideloaded app. It is not intended for the
  Meta Horizon Store.

**Terminology for this brief:** Quest 3 has no optical see-through display.
"Transparent mode" therefore means **Meta Quest 3 color passthrough**. The
passthrough must fill the view; the thermal panel is the only opaque UI, and
there must be no opaque skybox, room, or full-screen thermal feed. Do not try
to simulate see-through additively with a black background.

**Placement assumption:** "overlaid on the right side of the viewport" is
implemented as a comfortable, head-anchored panel near the right edge by
default. A world-locked mode is a later option. Do not turn this into a
room-scanning or thermal-projection project unless the operator explicitly
asks for that.

**Primary hardware assumption:** the Seek camera plugs directly into the
Quest 3's single USB-C port and the app runs standalone on the headset. A
PC-relay fallback is described in §9, because direct host access has not yet
been proven for this particular camera.

### Definition of done for the core app

- [ ] APK builds and installs on the Quest 3 in developer mode.
- [ ] Launching the app shows clean color passthrough; the real world fills
      the view everywhere outside the thermal panel.
- [ ] A live thermal panel is visible on the right side (fixed to the head by
      default, at a comfortable distance), with correct aspect ratio and
      orientation.
- [ ] Frames come from the Seek Compact over USB-C using the protocol in §4,
      including flat-field correction and bad-pixel handling.
- [ ] Unplug/replug, camera absent at launch, permission denial, and headset
      sleep/wake are handled without a crash.
- [ ] A settings surface (controller Menu button or clear gesture) exposes at
      least palette, level range, rotation/mirror, panel position/size, and
      hide/show. Settings persist across launches.
- [ ] 15–30 minute on-headset soak test without a crash or stuck stream.
- [ ] Build/run instructions and an evidence file (logs, test results,
      screenshots if available) are committed with the VR project.

"Plug and play" has one unavoidable human step: the OS may show a USB
permission dialog on first attach. The app must guide the user through it and
remember the grant where Horizon OS allows. Do not promise impossible
zero-interaction behavior.

---

## 2. What already exists in this repository

The upstream `seekcamera/` package is the official Python binding for the
**Seek Thermal OEM SDK 4.x**. It needs a proprietary `seekcamera.dll` (x64)
and OEM Micro/Mosaic cores. It does **not** drive the consumer Compact and is
not used by the new desktop app. Leave it intact.

### 2.1 Working Windows reference app

`seekthermal_app/` is a complete Windows viewer for the consumer **Seek
Compact / CompactXR, USB ID `289D:0010`**:

- Tkinter GUI, 207×154 live view, eight palettes, auto/manual ranges, denoise,
  rotate 0/90/180/270, freeze, hover readout, snapshots (color PNG, 16-bit raw
  PNG, JSON), AVI recording, demo mode, auto-reconnect, diagnostics.
- Uses only Python, NumPy, Pillow, Tkinter, and bundled official libusb DLLs.
- Uses Microsoft's inbox WinUSB through a one-time per-port Device Manager
  binding and a device-interface GUID. This is a **Windows-only** setup and is
  irrelevant to Android/Quest except as background.
- Both USB-C ports on the author's Surface Pro 11 are configured; switching
  ports works. This was verified against the physical camera.

Start with:

```powershell
python -m seekthermal_app --check    # live camera diagnostics, 3 frames
python -m seekthermal_app --demo     # synthetic camera
python -m unittest discover -s tests # 16 tests, no camera required
```

The desktop implementation is the protocol oracle. Its most useful files:

| File | Why it matters |
|---|---|
| `seekthermal_app/protocol.py` | Device commands, initialization, frame-transfer sequence, FFC, frame IDs, dead-pixel frame |
| `seekthermal_app/libusb_backend.py` | Endpoint and control-transfer details, frame transport, error recovery |
| `seekthermal_app/processing.py` | Palettes, auto levels, bad-pixel mask, denoise — reuse the design, not the Tkinter code |
| `seekthermal_app/demo.py` | Synthetic camera/test pattern idea for UI development |
| `tests/` | Protocol/processing/recording/service tests; use as a model for Android tests |
| `seekthermal_app/THIRD_PARTY_NOTICES.md` | libusb and libseek-thermal attributions |

### 2.2 Hardware-verified protocol facts

- USB ID: **`289D:0010`** for Compact/CompactXR. `289D:0011` (CompactPRO)
  uses a different format — out of scope.
- Interface 0 is the vendor-specific data interface; interface 1 is
  `com.thermal.pir206.1` and is left alone.
- Endpoints: bulk IN **`0x81`**, bulk OUT `0x01` (control requests are used
  for commands).
- Vendor control requests:
  - OUT: request type **`0x41`**, `bRequest = command`, `wValue = 0`,
    `wIndex = 0`, data payload.
  - IN: request type **`0xC1`**, `bRequest = command`, `wValue = 0`,
    `wIndex = 0`, requested length.
- Raw frame: **208×156 uint16 little-endian** = 64,896 bytes. Visible image:
  **207×154 ROI** at x=0, y=1.
- Frame metadata: uint16 frame ID at flat word index **10**; frame counter at
  word index **40**.
- `START_GET_IMAGE_TRANSFER` (`0x53`) is sent with a 4-byte little-endian
  payload containing the raw word count **32,448** (`0x7EC0`). Image data is
  then read in bulk chunks (the desktop uses four 16,224-byte requests; at
  least handle short reads and timeouts).
- Frame IDs observed: next-image **3**, FFC **1**, bad-pixel map **4**.
  Many other IDs appear during startup and between images; skip them.
- Open sequence (see `_init_device()` in `protocol.py`):
  1. `TARGET_PLATFORM` with **one byte `0x01`**. Use value 1 only; other
     values have put the tested camera into a stuck state.
  2. `SET_OPERATION_MODE` with `00 00`.
  3. Read firmware and chip ID, then the factory-settings reads and image
     processing mode exactly as implemented. Do not drop requests casually.
  4. Wait for a bad-pixel frame (ID 4), then an image frame (ID 3).
- Correction: `corrected = raw + 0x4000 - ffc`; the FFC frame is captured
  from ID 1 frames. The dead-pixel calibration is a conservative 5×5 outlier
  test (the Windows app saw 187 pixels on this camera).
- Throughput observed on the author's Surface Pro 11: about **4–6 fps**.
  Expect the Quest's USB path to be in the same low-fps range unless measured
  otherwise. Decouple camera capture from the VR render rate.
- No absolute temperatures: displays are **relative signal levels**, not
  calibrated °C. Do not label them as temperature.
- Windows-only quirk: call `clear_halt(0x81)` before each frame request,
  otherwise the camera can answer commands but never send video. On Android
  the kernel/libusb behavior may differ; still handle stalls/timeouts and
  reopen cleanly. Never assume "no data yet" means the camera is dead.

`protocol.py` has been exercised repeatedly on real hardware and the desktop
app can read, save, and record real frames. That validates the protocol
implementation, **not** the Quest's USB-host behavior.

### 2.3 What does not exist yet

- No Android, Gradle, Unity, Unreal, Quest XR, or VR files.
- No Quest USB-host test of the Seek camera. This is the main unknown.
- No VR UI, passthrough scene, controller input, or headset build.
- No permission/device-filter manifest for Android yet.
- The `.github/workflows/main.yml` currently tests only the Python app.

---

## 3. Platform realities and risks (read before choosing an engine)

1. **One USB-C port.** The camera occupies the Quest 3's only USB-C port.
   Use **wireless ADB** for development while the camera is attached:
   connect the headset by USB, authorize, run `adb tcpip 5555`, then
   `adb connect <quest-ip>:5555`; after that, attach the camera. A powered
   USB-C hub with PD can provide charging plus a data device if needed, but
   do not assume simultaneous charging + camera works until tested. Battery
   drain and camera power are real constraints.
2. **USB host role.** Third-party Quest 3 projects demonstrate direct external
   USB cameras (e.g., InfiRay P2 Pro via USB-C with a native libusb/libuvc
   plugin) and USB-camera overlays using Android USB host APIs. However, Meta's
   older public support pages have said OTG connectivity is not supported on
   Quest, so this is version-dependent and contradictory evidence exists.
   Meta's platform behavior changes by Horizon OS version, and the Seek camera is
   **not UVC** — it is a vendor-specific device. Direct USB access must be
   tested on the actual Quest, not inferred from a desktop or another camera.
3. **UVC restriction.** Horizon OS has restricted apps' access to external
   UVC camera feeds; Meta's HDMI Link is a special case, and some UVC access
   is available only through developer/sideload privileges and the
   `horizonos.permission.USB_CAMERA` permission. **Do not design around UVC
   APIs.** Seek's data interface is vendor class and may bypass the UVC gate,
   but this is exactly what the Phase 0 spike must establish. If a permission
   is required, try the documented developer/sideload permission only if
   testing shows USB access needs it; do not assume store eligibility.
4. **USB permissions are separate from ADB authorization.** Android's
   `UsbManager` per-device permission is independent of USB debugging. Use a
   `UsbDevice` filter for VID `0x289D` / PID `0x0010` so the system can
   remember access, request permission with an explicit mutable `PendingIntent`
   on newer Android versions, and handle denial. Hot-plug broadcasts on
   Horizon OS have been reported as unreliable; poll `UsbManager.getDeviceList()`
   and handle `ACTION_USB_DEVICE_DETACHED`.
5. **Do not treat vendor commands as UVC.** There is no standard camera API
   path. Android's Camera2/UVC libraries cannot decode this camera. Either
   talk to it through `UsbManager` control/bulk transfers or link a native
   libusb plugin to the Java-opened file descriptor.
6. **No Windows drivers on Quest.** The WinUSB/`DeviceInterfaceGUIDs` setup in
   `APP_README.md` is only for Windows. On Quest, use Android USB host APIs;
   never try to run `Finish-SeekSetup.ps1` on the headset.
7. **Power and physical mounting.** The camera's bMaxPower is about 98 mA, but
   a single USB-C port means no simultaneous USB debug/charging without a hub.
   The camera lens/mounting angle determines display rotation; expose
   rotation/mirror controls and a saved default.
8. **UVC permission scope.** Community reports say
   `horizonos.permission.USB_CAMERA` is developer-mode/sideload-only (not
   granted in the store). This project is sideloaded, so it may be available;
   verify against current Horizon OS docs and the actual build. Add it only
   after a concrete denial, and never claim it is needed for a vendor-class
   Seek interface without evidence.

Useful evidence/reference points (re-read current docs before relying on
version-specific APIs):

- Meta UVC investigation:
  <https://developers.meta.com/vr/support/investigations/1507375434108610/>
- Quest 3 InfiRay P2 Pro Unity project (Android USB plugin + Unity 6 +
  Meta XR SDK + passthrough; no license file at the time of writing — study
  the architecture, do not copy code):
  <https://github.com/rotorB/infiray-p2-pro-thermal-camera-viewer>
- Quest 3 USB camera viewer (UVC/libuvc; PolyForm Noncommercial license;
  read for constraints, do not copy into this project):
  <https://github.com/KaiSuomi-hub/Quest3NV>
- Meta experimental USB-video library:
  <https://github.com/facebookexperimental/usb-video>

---

## 4. Recommended architecture

### 4.1 Engine choice

**Primary recommendation: Unity 6 LTS (URP) with the current Meta XR SDK and
OpenXR on Android.** This is the lowest-risk path for Quest 3 passthrough,
sideloading, a world-space HUD, Android USB integration, and command-line
builds. The reference P2 Pro project took this path (Unity 6000.3.x + Meta XR
SDK 78 at the time of writing), though use current stable versions compatible
with the installed Quest firmware.

**Acceptable alternative:** Unreal Engine 5 with the current Meta/OpenXR
plugin and Android JNI for USB. Use it if the environment already has a
working Unreal MCP/toolchain and Unity is unavailable. Keep the same
architecture (passthrough background, world-space HUD, Android USB plugin);
do not build both engines. Standalone Quest performance and JNI plumbing are
usually more work in Unreal, so prefer Unity when both are viable.

Inspect the available Unity/Unreal MCP tools and installed engine versions
first. MCP is an implementation convenience; **on-device verification always
wins over editor success.**

### 4.2 Layers

1. **Android USB plugin (Java/Kotlin, recommended).**
   - Enumerate USB devices matching VID/PID, request permission, open the
     device, claim interface 0, and run a background frame thread.
   - Talk directly through `UsbManager` / `UsbDeviceConnection` control and
     bulk transfers. The Seek protocol is simple enough that Java can do it.
   - Expose: connection status, error strings, latest corrected frame (207×154
     uint16), frame sequence, and a monotonic timestamp to Unity.
   - Why Java first: no NDK/libusb build, no LGPL native-library packaging
     question, and easy access to Android's USB permission APIs. Use a native
     libusb plugin only if Java bulk-transfer behavior proves inadequate;
     other Quest projects have proven the Java-`UsbManager`-fd → libusb
     hand-off (`libusb_wrap_sys_device` + no-discovery option), but that is
     extra complexity.
2. **Unity C# thermal service.**
   - Consumes the latest frame, applies levels/palette (CPU upload of a
     207×154 RGBA32 texture is trivial at this frame rate), records status and
     timing, and exposes a `Texture2D` plus metadata to the UI.
   - The frame thread must never block the VR render thread.
3. **VR scene.**
   - Passthrough background, no opaque skybox.
   - One head-anchored thermal panel on the right with settings overlay when
     requested.
   - Keep the initial scene minimal: XR origin/camera rig, panel, input,
     settings UI. Do not spend Phase 1 building a general-purpose thermal
     engine.
4. **Test seams.**
   - A fake/mock source and the desktop's synthetic pattern should let the VR
     UI be built without the camera. Keep a `IThermalSource`-style boundary so
     the PC-relay fallback can reuse the same scene.

### 4.3 Unity/passthrough specifics

- Use URP and the Meta XR SDK's supported passthrough path (or the current
  OpenXR equivalent) for Quest 3. Verify the baseline passthrough scene on
  the headset before adding camera code.
- Ensure the XR camera does **not** clear to an opaque skybox that hides
  passthrough. Do not render a full-screen background quad.
- Put the thermal view in a **world-space panel parented to the XR camera** at
  a comfortable distance (roughly 1.2–1.6 m is a good starting point) or a
  head-locked UI canvas that performs the same way in both eyes. Avoid Screen
  Space Overlay canvases, which are not reliable in stereo XR.
- Start with a head-locked panel: right edge, 3–5% horizontal margin, about
  30–40% of the view's width, aspect ratio matched to 207:154. Expose
  position/size controls. Keep the center of gaze clear.
- Default panel background: a slim, readable dark card around the image plus
  a compact colorbar/status row. The rest of the viewport is untouched
  passthrough. Do not make the thermal image span the viewport.
- A Menu/controller action opens the settings panel, which should also be
  world/head-anchored and dismissible. The default launch state must be clean
  (no settings panel covering the thermal panel).
- Prefer a single XR camera rig and the standard Quest controller input. Add
  hand tracking only after the core is stable.

---

## 5. Phase 0 — direct USB feasibility gate (do this first)

**Do not start a full UI project until this gate passes.** The goal is to
answer one question on the physical Quest 3: *can a sideloaded app see, open,
claim, and receive frames from the Seek Compact through the headset's USB-C
port?*

1. Prepare the headset:
   - Developer mode enabled; USB debugging authorized.
   - `adb devices` sees the headset.
   - Build/deploy the probe APK while the headset is connected by USB.
   - Before attaching the camera, run `adb tcpip 5555` and connect wirelessly;
     confirm `adb shell` works after attaching the camera (and after any
     reboot, reconnect as needed). A powered hub is an acceptable later
     debugging aid.
2. Confirm host support and device visibility:
   - `adb shell pm list features | grep -E 'usb\.host|camera'` (use `findstr`
     on Windows).
   - With the Seek camera attached and powered, use a minimal Unity/Android
     probe (or `UsbManager` logging) to enumerate devices and check for VID
     `0x289D`, PID `0x0010`.
   - `adb shell dumpsys usb` may confirm enumeration/configuration; also check
     `logcat` for USB permission events.
3. Permission and claim:
   - Request `UsbManager` permission; use a device-filter XML for
     `289D:0010` so "always open" can be remembered.
   - Open the device, claim interface 0 with force-select if needed
     (`claimInterface(intf, true)`), and release/cleanup correctly.
4. Speak the protocol:
   - Port enough of `protocol.py` to send `TARGET_PLATFORM=1`, read firmware,
     and complete the init sequence; print the frame IDs received.
   - Implement frame reads and FFC; confirm image ID 3 frames and a live
     update rate. Optionally skip bad-pixel repair for this spike, but FFC
     correction should work to prove frame parsing.
   - Record exact observations: permission dialog text, `UsbManager` errors,
     init responses, frame IDs/counters, fps, and any OS/USB denials.
5. Gate decision:
   - **Pass:** proceed to Phase 1 with the Java plugin + Unity path.
   - **Fail:** capture logs and the exact failure; report to the operator.
     Then test the small recovery options (device-filter XML, a
     `USB_DEVICE_ATTACHED` intent filter and activity meta-data for "always
     open", force claim, a different/powered hub, and only if evidence
     requires it, the developer/sideload `horizonos.permission.USB_CAMERA`).
     If raw vendor USB remains blocked,
     do not keep burning time; propose the PC-relay fallback in §9 and wait
     for the operator's choice.

Known project warnings to incorporate into the Android plugin:

- In the P2 Pro reference, Horizon OS did not reliably deliver runtime
  USB-attach broadcasts; it polled `UsbManager.getDeviceList()` on a timer
  and listened for detach.
- On recent Android versions, use an explicit package-scoped, mutable
  `PendingIntent` for `UsbManager.requestPermission`.
- A forced claim can detach a kernel driver if one is bound
  (`claimInterface(intf, true)`). Claim/release cleanly; the Seek interface
  is vendor-specific, so it may have no kernel driver.
- UVC-specific permission hints do not replace this test; the Seek camera is
  not UVC.

---

## 6. Implementation plan after the gate

### Phase 1 — Project and passthrough baseline

- Create the VR project in a dedicated folder, e.g. `quest_vr/`, and leave the
  Windows app and upstream package untouched.
- Install the engine Android module, OpenXR/Meta XR packages, and a current
  Meta XR SDK. Confirm `arm64-v8a`, IL2CPP, and a target/min SDK compatible
  with the current Quest firmware. Use a debug keystore for personal
  sideloading.
- Build a minimal MR scene: color passthrough, an empty view, and a small
  test quad anchored on the right. Verify on the headset that the world is
  visible and the quad is comfortable and in the correct eye.
- Save a working APK and the exact editor/package versions in the VR project
  README. Commit before adding USB code.

### Phase 2 — Android Seek driver and Unity bridge

- Implement a Java Android plugin (committed as source plus its build
  integration), not an opaque prebuilt AAR unless necessary.
- Requirements: permission + device filter, interface 0 claim, a dedicated
  capture thread, command timeouts, no blocking of the Unity render thread,
  clean stop on detach, auto-retry when the camera returns. Expose status and
  error details.
- Port `_init_device()`, frame cadence, and FFC logic from `protocol.py`.
  Use the same command constants and complete init sequence. Do not guess at
  shortened init sequences: the desktop sequence has been validated against
  this camera.
- Validate frame IDs and counters on the headset; log packets counts and
  short/zero bulk reads. A command channel that succeeds while bulk data never
  arrives is a known failure mode (the Windows fix was clearing the IN
  endpoint halt before each request).
- Build a deterministic fake source for tests and UI work.
- Before rendering, confirm the Android plugin can be stopped/restarted 10+
  times without leaking the USB handle or crashing.

### Phase 3 — Thermal panel and user experience

Prioritize the operator's requested experience:

- Show the thermal image on the right of the viewport over passthrough. Match
  the 207×154 aspect ratio; smooth scaling is fine (the desktop's bicubic
  look is a useful reference) and a nearest/pixelated mode can be optional.
- Apply the desktop palette feel. Default to **Ironbow**; include White Hot,
  Black Hot, Rainbow, Amber, Viridis, Arctic, and Magma. Apply the palette at
  the end so palette/range changes are instant.
- Implement robust auto-range with temporal smoothing (the desktop alpha is
  0.24) and a manual min/max mode. Store and display values as relative
  levels, not °C. A compact colorbar and status line are useful.
- Port the conservative bad-pixel repair (from ID 4) and gentle denoise. A
  tiny input can look blocky when enlarged; do not over-smooth away details.
- Expose rotation 0/90/180/270 and mirror for the camera's physical mounting.
  The desktop's orientation control is a good pattern.
- Controls: Menu button opens settings. Settings: palette, auto/manual range,
  orientation/mirror, panel width/height/right margin, hide/show, maybe
  opacity; persist with PlayerPrefs or equivalent. Freeze, snapshot, and
  recording are nice-to-have extensions, not blockers.
- Optional later mode: world-locked panel. Keep the default head-locked
  because the requested UX is "right side of my viewport".
- Test for eye comfort: no flashes; don't place the panel closer than about
  0.8 m; avoid rapid auto-range oscillation. Default settings should show the
  panel immediately without any overlay dialog.

### Phase 4 — Hardening, acceptance, documentation

- Soak test for at least 15–30 minutes: VR still at target refresh; stream
  continues; no handle leaks; battery/thermal behavior noted.
- Scenario tests:
  - launch with no camera, then attach;
  - launch with camera already attached;
  - deny USB permission, then grant later;
  - unplug during streaming, replug;
  - headset sleep/wake;
  - settings persisted after process death;
  - panel visibility in both eyes and with either controller;
  - first run on a fresh install.
- Check the render loop stays at full rate while the camera runs at its own
  low fps. Avoid per-frame allocations of full-size arrays if profiling shows
  GC pressure.
- Add a VR project README: engine/package versions, build command, APK path,
  sideload steps, wireless ADB note, how to attach the camera, known
  limitations, and test evidence. Add a Unity/Unreal `.gitignore` so
  `Library/`, `Temp/`, `Logs/`, build outputs, and signing secrets stay out of
  git. Do not commit APKs with signing keystores or tokens.
- Commit at meaningful phase boundaries with clear messages.

---

## 7. Testing and evidence rules

- Unit-test the Android protocol layer (init sequence, frame ID parsing, FFC
  correction, short reads) without hardware. The Python tests are the model.
- Use real hardware for integration; do not claim success from an emulator
  or an editor screenshot. The Seek camera cannot be emulated on Quest except
  through the synthetic source.
- Capture `adb logcat` output for USB and app events. For visual checks, use
  operator confirmation in the headset, or any supported on-device
  capture/screenshot tooling. A screen capture may not represent stereo
  compositor output; state what was actually verified.
- Report exact failures (permission error, claim error, nothing visible,
  frame ID mismatch, timeout) rather than masking them.
- Do not add camera footage or personal data to the repository. Keep test
  fixtures synthetic.
- If the environment lacks a physical Quest or cannot execute the Phase 0
  gate, stop and report that clearly; build and unit-test as far as safely
  possible, but label unverified work as unverified.

---

## 8. Feature scope

**Core (must ship)**

- Direct USB-C camera streaming on Quest 3 (or the approved fallback).
- Color passthrough everywhere outside the panel.
- Right-side head-locked thermal panel with correct aspect, rotation/mirror,
  palettes, auto/manual range, FFC/bad pixels.
- USB permission flow, device hotplug/reconnect, clean shutdown.
- Settings panel with persistence; Menu button toggle.

**Expected polish ("full-fledged" in this project's context)**

- Status/fps indicator, colorbar and range readout.
- Panel size/position presets and restore defaults.
- Snapshot to headset storage; optional recording if it does not complicate
  the core.
- Freeze, hide/show, diagnostics screen with USB error history.
- A clean first-run experience and a README the operator can follow.

**Stretch / later**

- World-locked panel mode.
- Hand-tracking or gaze gesture controls.
- PC-relay streaming fallback as a first-class transport.
- Calibrated temperature estimation — only if the calibration protocol is
  established and clearly labeled; do not guess °C from the current relative
  frames.
- The proprietary Seek Thermal Android SDK could be an alternative if the
  operator already has a valid license and it supports the consumer Compact.
  It is not present in this repository and should not be downloaded or
  circumvented; confirm licensing with the operator before considering it.
- Multi-camera or multi-panel layouts.

**Out of scope unless asked**

- Full room mesh/3D thermal projection.
- Meta Horizon Store publishing.
- Windows/desktop GUI changes.
- Firmware modification (the desktop app never writes firmware).

---

## 9. Fallback if direct Quest USB host access fails

Do not silently switch architectures. Report the Phase 0 failure, show the
logs, and get an explicit decision from the operator.

The safest fallback is a **PC relay**:

- The Seek camera stays on the main PC, where the existing Python app works.
- Add a small local relay (e.g., a Python service using the existing
  `protocol.py`) that publishes corrected, leveled frames over the local
  network (WebSocket, raw TCP/UDP with sequence numbers, or low-latency MJPEG).
- The Quest app keeps the same passthrough + right-side panel and consumes the
  relay via a `ThermalSource` abstraction. Latency and Wi-Fi robustness are the
  main risks.
- This is no longer "Quest connected directly to the Seek camera via USB-C";
  it is a different product tradeoff. Make the tradeoff explicit.
- A PCVR/Link-based app is a second fallback, but it also loses the clean
  standalone "plug and play" experience and should be considered only if the
  operator accepts it.

An external UVC capture path is not a safe fallback: Meta restricts UVC
camera access, and a UVC bridge would not use the Seek protocol directly.
Avoid making a UVC adapter purchase a prerequisite.

---

## 10. Licensing, privacy, and provenance

- This fork is based on Apache-2.0 `seekcamera-python`. The new desktop app's
  protocol knowledge comes from MIT-licensed `libseek-thermal`; see
  `seekthermal_app/THIRD_PARTY_NOTICES.md`. Preserve notices.
- The referenced Quest projects are for study: the P2 Pro repository had no
  license file at the time of writing, and Quest3NV is PolyForm
  Noncommercial. Do not copy their code; independently implement the patterns.
- If the Android plugin uses libusb (LGPL), include the library license and
  ensure relinking requirements are satisfied. The recommended Java
  `UsbManager` path avoids adding libusb to the Android app.
- Use Meta/Unity/Unreal SDKs and passthrough under their licenses.
- The camera feed is local and personal. Do not send it to a cloud service or
  commit recorded camera media unless the operator explicitly asks.
- Do not expose this session's/development machine's personal paths, device
  identifiers, tokens, or keystores in the repo.

---

## 11. Working protocol for the frontier model

1. Inspect this brief and the referenced desktop files. Confirm the available
   engine, MCP capabilities, adb, and installed Quest firmware.
2. Run Phase 0 first. Stop at the gate and report concrete evidence. If the
   direct USB path is blocked, ask the operator which fallback to take.
3. Use the available engine MCP for authoring, but use shell/CLI for git,
   builds, adb, and tests unless MCP provides equivalent reliable tools.
   Keep the project buildable after each step.
4. Prefer building on the proven protocol and UI design in
   `seekthermal_app/`. Port the logic; do not port Tkinter.
5. Keep physical-human operations explicit: the operator must enable developer
   mode, attach the camera, approve on-headset USB access, and wear the
   headset for visual checks. Don't pretend those are automatable.
6. Verify each phase on the actual Quest. Report what was run, what was seen,
   what remains unverified, and the exact versions used.
7. Do not change the Windows app or upstream package unless a protocol fix
   requires it; if you do, run the desktop test suite.

Suggested first response from the implementing model:

- confirmed engine and package versions,
- whether Phase 0 hardware was available,
- what was observed (device enumeration/permission/claim/frame data),
- blockers/risks,
- proposed next step.

---

## 12. References to consult (verify current APIs against the installed stack)

- Meta UVC camera access restriction:
  <https://developers.meta.com/vr/support/investigations/1507375434108610/>
- Meta developer USB camera permission thread:
  <https://communityforums.atmeta.com/quest-development-128/v76-camera-permission-denied-168144>
- Facebook/Meta experimental USB Video Class library:
  <https://github.com/facebookexperimental/usb-video>
- Quest 3 thermal camera project (Unity 6, Meta XR SDK, Android USB plugin,
  passthrough; no license file — reference only):
  <https://github.com/rotorB/infiray-p2-pro-thermal-camera-viewer>
- Quest 3 USB camera viewer (UVC; PolyForm Noncommercial — reference only):
  <https://github.com/KaiSuomi-hub/Quest3NV>
- Meta Quest OTG support help page (older; verify against current firmware):
  <https://www.meta.com/en-gb/help/quest/1322268848367029/>
- Thermal and UV sensory augmentation on Quest (hardware and permission
  observations):
  <https://zenodo.org/records/23538919>
- OpenThermal libseek-thermal protocol reference (MIT):
  <https://github.com/OpenThermal/libseek-thermal>
- Meta XR SDK and OpenXR passthrough documentation — use the current
  versions for the installed Unity/Unreal and Quest firmware.

---

## Appendix A — Protocol quick reference for the Android port

See `seekthermal_app/protocol.py` for the executable source of truth. Key
constants:

```text
USB vendor/product: 0x289D / 0x0010
Interface: 0 (leave interface 1 alone)
Bulk IN endpoint: 0x81
Control OUT request type: 0x41
Control IN request type: 0xC1
Raw frame: 208 x 156 little-endian uint16 (64,896 bytes)
ROI: x=0, y=1, 207 x 154
Frame ID word index (raw, zero-based): 10
Frame counter word index: 40
START_GET_IMAGE_TRANSFER (0x53) payload: uint32 LE = 32448 (0x7EC0)
Desktop reads four 16,224-byte bulk chunks per frame
Frame IDs: image=3, FFC=1, bad pixels=4
FFC correction: corrected = raw + 0x4000 - ffc
Init TARGET_PLATFORM payload: 1 byte = 0x01 (value 1 only)
```

Android implementation notes:

- Do not use `UsbDeviceConnection.bulkTransfer` from the Unity main thread.
  Keep all USB transfers on a dedicated worker thread; publish only the latest
  frame and sequence number.
- Use `controlTransfer(0x41, cmd, 0, 0, data, data.length, timeoutMs)` for OUT
  commands and `controlTransfer(0xC1, cmd, 0, 0, buf, length, timeoutMs)` for
  IN. Bulk reads use the IN endpoint of interface 0 with a 1000 ms-class
  timeout and must tolerate short/zero reads.
- The desktop's Windows-only endpoint `clear_halt` is not evidence that
  Android needs the same call; implement full detach/reopen and stall
  recovery anyway.
- Frame ID 10/counter 40 are words in the raw frame, not bytes. Check parsing
  endianness with a captured/Host-tested frame.
- The 4-byte `START_GET_IMAGE_TRANSFER` count and 64,896-byte payload are easy
  to get wrong; add tests with known byte arrays.
- Persist permission using a USB device filter XML in the Android manifest;
  request permission with an explicit mutable PendingIntent on modern Android.

## Appendix B — Desktop verification already completed

These are historical desktop facts, not Quest results:

- `python -m seekthermal_app --check` with the physical Seek Compact: status
  connected, firmware/version bytes readable, 187 bad pixels, 3 image frames
  with advancing counters, FFC update detected.
- Live GUI smoke test: ~5 fps, live frames, color PNG + raw16 PNG + JSON
  snapshot, and a finalized MJPEG AVI.
- 16 unit tests pass; pyflakes/compile checks pass.
- Windows setup: inbox WinUSB bound to iAP Interface and the custom interface
  GUID registered on both USB-C ports of the Surface Pro 11. This setup is
  **not** transferable to Quest.

## Appendix C — Immediate next actions

1. Confirm the available engine/MCP and Quest 3 developer access.
2. Build a minimal Quest APK and capture the current kernel/Horizon OS version
   and camera device enumeration results.
3. Complete Phase 0 and record exact logs. Do not skip it.
4. Only after the gate: scaffold the Unity/Unreal MR scene, build the Android
   Seek plugin, and integrate the right-side head-locked panel over
   passthrough.
