"""In-app driver setup guide for Windows 11 (including ARM64)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import tkinter as tk
from tkinter import ttk

from .theme import (
    ACCENT_HI,
    BG,
    BORDER,
    CARD,
    CARD_ALT,
    DIM,
    FONT,
    FONT_MONO,
    MUTED,
    TEXT,
    TEXT_SOFT,
    WARN,
)
from .widgets import PillButton

GUIDE_SECTIONS: list[tuple[str, str]] = [
    (
        "h1",
        "Run the Seek Compact on Windows",
    ),
    (
        "body",
        "Windows does not ship a driver for the Seek Compact's vendor interface. "
        "The viewer talks to the camera through libusb, which needs Microsoft's "
        "generic WinUSB driver bound to the camera's data interface. This is a "
        "one-time setup per USB port.",
    ),
    (
        "h2",
        "Before you start",
    ),
    (
        "body",
        "Plug the Seek Compact directly into a USB-C data port and give Windows "
        "a few seconds to enumerate it. In Device Manager you should see two "
        "entries with a yellow warning icon:",
    ),
    (
        "code",
        "iAP Interface            <-- bind WinUSB to this one (interface 0)\n"
        "com.thermal.pir206.1     <-- leave alone (interface 1)",
    ),
    (
        "h2",
        "Bind the Microsoft WinUSB driver",
    ),
    (
        "numbered",
        "Open Device Manager (Win+X, then Device Manager).\n"
        "Expand Other devices (or Universal Serial Bus controllers) and find iAP Interface.\n"
        "Right-click iAP Interface and choose Update driver.\n"
        "Choose Browse my computer for drivers, then Let me pick from a list of "
        "available drivers on my computer.\n"
        "On Select your device's type, choose Universal Serial Bus devices and click "
        "Next. If the class is missing, untick Show compatible hardware.\n"
        "Select WinUsb Device under Manufacturer, then WinUsb Device under Model, "
        "click Next, and confirm the compatibility warning with Yes.",
    ),
    (
        "body",
        "After this step iAP Interface should move under Universal Serial Bus "
        "devices (it may be displayed as WinUsb Device). com.thermal.pir206.1 "
        "will probably remain without a driver; that is expected.",
    ),
    (
        "h2",
        "Register the app's device interface",
    ),
    (
        "body",
        "Generic WinUSB binding does not create the device-interface GUID that "
        "libusb looks for. The app folder includes a small helper that adds this "
        "single registry value to the camera's WinUSB device node and "
        "power-cycles the camera's USB port.",
    ),
    (
        "numbered",
        "In the app, return to the camera error screen and choose Finish setup, then "
        "approve the Windows UAC prompt. (Or double-click Finish-SeekSetup.bat in the "
        "app folder.)\n"
        "The helper registers the GUID, resets the port, and waits for the camera "
        "to come back. The viewer reconnects automatically; replug only if it still "
        "does not.",
    ),
    (
        "note",
        "Why not Zadig? On Windows 11 ARM64, kernel driver packages face strict "
        "signing rules. The inbox WinUSB driver is Microsoft-signed and works on ARM64. "
        "Avoid installing libusb-win32/libusbK through Zadig on this machine.",
    ),
    (
        "h2",
        "If it still does not connect",
    ),
    (
        "bullets",
        "\"Camera driver not installed\" / OFFLINE: make sure the WinUSB "
        "driver was applied to iAP Interface (hardware ID "
        "USB\\VID_289D&PID_0010&MI_00), not to com.thermal.pir206.1.\n"
        "\"Camera is in use\": close any other thermal or camera application, and "
        "any browser tab using WebUSB, then wait a few seconds.\n"
        "\"No Seek camera found\": try another USB-C port or a known data-capable "
        "USB-C cable/adapter. Charge-only adapters do not work.\n"
        "\"Camera stopped responding\" after the driver was installed: unplug and "
        "re-plug the camera once. That power-cycles it. The viewer resets the WinUSB "
        "pipe before each frame, but a camera left in a bad state by an interrupted "
        "transfer needs a physical replug.\n"
        "Still offline: open the log at %LOCALAPPDATA%\\SeekThermalViewer\\seekviewer.log "
        "for the exact USB error.",
    ),
    (
        "h2",
        "Undo the setup",
    ),
    (
        "body",
        "In Device Manager, expand Universal Serial Bus devices, right-click "
        "WinUsb Device, and choose Uninstall device. Unplug and reconnect the camera "
        "to let Windows enumerate it again.",
    ),
    (
        "h2",
        "About the image",
    ),
    (
        "body",
        "This viewer displays relative radiometric signal levels from the "
        "FFC-corrected sensor frames. The Seek Compact does not expose factory "
        "temperature calibration through this protocol, so the numbers shown in "
        "the app are not calibrated degrees Celsius. Snapshots include a 16-bit raw "
        "PNG for later analysis.",
    ),
]


def app_root() -> Path:
    return Path(__file__).resolve().parent.parent


def open_device_manager(parent=None) -> bool:
    """Open Windows Device Manager without blocking the UI thread."""

    try:
        if os.name == "nt":
            subprocess.Popen(["mmc.exe", "devmgmt.msc"])
            return True
    except Exception:
        pass
    if parent is not None:
        parent.show_toast("Could not open Device Manager. Press Win+X and choose Device Manager.")
    return False


class DriverGuideDialog(tk.Toplevel):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.title("Seek Compact - Windows setup guide")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.minsize(640, 540)
        width, height = 760, 700
        parent.update_idletasks()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        x = max(0, px + (pw - width) // 2)
        y = max(0, py + (ph - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")
        try:
            self.transient(parent)
            self.grab_set()
        except tk.TclError:
            pass

        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=20, pady=(16, 12))
        tk.Label(
            header,
            text="SETUP GUIDE",
            bg=BG,
            fg=ACCENT_HI,
            font=(FONT, 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Seek Compact on Windows 11 / ARM64",
            bg=BG,
            fg=TEXT,
            font=(FONT, 16, "bold"),
        ).pack(anchor="w", pady=(2, 0))
        tk.Label(
            header,
            text="A one-time WinUSB driver setup lets this app talk to your camera.",
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
        ).pack(anchor="w", pady=(4, 0))

        card = tk.Frame(
            self,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        card.pack(fill="both", expand=True, padx=20, pady=(0, 12))

        text = tk.Text(
            card,
            bg=CARD,
            fg=TEXT_SOFT,
            insertbackground=TEXT,
            selectbackground="#28405B",
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            padx=22,
            pady=18,
            font=(FONT, 10),
            spacing1=2,
            spacing3=4,
            cursor="arrow",
        )
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "SeekGuide.Vertical.TScrollbar",
            background="#2A3B4E",
            troughcolor=CARD_ALT,
            bordercolor=CARD_ALT,
            darkcolor="#2A3B4E",
            lightcolor="#2A3B4E",
            arrowcolor="#C6D0DC",
            relief="flat",
        )
        scrollbar = ttk.Scrollbar(
            card,
            orient="vertical",
            command=text.yview,
            style="SeekGuide.Vertical.TScrollbar",
        )
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.configure(yscrollcommand=scrollbar.set)

        text.tag_configure(
            "h1",
            foreground=TEXT,
            font=(FONT, 15, "bold"),
            spacing3=8,
        )
        text.tag_configure(
            "h2",
            foreground=ACCENT_HI,
            font=(FONT, 11, "bold"),
            spacing1=14,
            spacing3=4,
        )
        text.tag_configure("body", foreground=TEXT_SOFT, spacing3=6)
        text.tag_configure(
            "code",
            foreground="#D6E4F5",
            background=CARD_ALT,
            font=(FONT_MONO, 9),
            spacing1=4,
            spacing3=8,
            lmargin1=12,
            lmargin2=12,
        )
        text.tag_configure(
            "note",
            foreground=WARN,
            background="#17130C",
            spacing1=7,
            spacing3=7,
            lmargin1=12,
            lmargin2=12,
            rmargin=12,
        )
        text.tag_configure("numbered", foreground=TEXT_SOFT, lmargin1=4, lmargin2=28)
        text.tag_configure("bullets", foreground=TEXT_SOFT, lmargin1=4, lmargin2=22)

        for kind, content in GUIDE_SECTIONS:
            if kind == "numbered":
                for index, line in enumerate(content.split("\n"), start=1):
                    text.insert("end", f"{index}.  {line}\n", "numbered")
            elif kind == "bullets":
                for line in content.split("\n"):
                    text.insert("end", f"-  {line}\n", "bullets")
            else:
                text.insert("end", content + "\n", kind)
            text.insert("end", "\n")

        text.configure(state="disabled")
        text.yview_moveto(0.0)

        def on_mousewheel(event):
            text.yview_scroll(int(-event.delta / 120), "units")

        text.bind("<MouseWheel>", on_mousewheel)

        footer = tk.Frame(self, bg=BG)
        footer.pack(fill="x", padx=20, pady=(0, 16))
        self._dm_button = PillButton(
            footer,
            "Open Device Manager",
            lambda: open_device_manager(parent),
            width=190,
            height=36,
            variant="primary",
            bg=BG,
            parent_bg=BG,
            font_size=10,
            weight="bold",
        )
        self._dm_button.pack(side="left")
        close_button = PillButton(
            footer,
            "Close",
            self.destroy,
            width=100,
            height=36,
            variant="secondary",
            bg=BG,
            parent_bg=BG,
            font_size=10,
        )
        close_button.pack(side="right")
        tk.Label(
            footer,
            text="Admin approval (UAC) is required for driver changes.",
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
        ).pack(side="right", padx=(0, 14))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.focus_set()
        self._apply_dark_titlebar()

    def _apply_dark_titlebar(self) -> None:
        import ctypes

        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            value = ctypes.c_int(1)
            for attribute in (20, 19):
                if (
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd,
                        attribute,
                        ctypes.byref(value),
                        ctypes.sizeof(value),
                    )
                    == 0
                ):
                    break
        except Exception:
            pass


def open_guide(parent) -> DriverGuideDialog:
    dialog = DriverGuideDialog(parent.root)
    parent._guide_dialog = dialog
    return dialog
