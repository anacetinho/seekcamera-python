"""Tkinter desktop interface for Seek Thermal Viewer."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from typing import Any

from PIL import Image, ImageTk

from . import APP_NAME, __version__
from .errors import SeekAppError
from .guide import open_device_manager, open_guide
from .processing import (
    DEFAULT_PALETTE_ID,
    PALETTES,
    FrameStats,
    Palette,
    auto_levels,
    colorbar_image,
    colorize,
    get_palette,
    rotate_array,
)
from .protocol import SeekFrame
from .recording import (
    MJPEGWriter,
    default_capture_directory,
    record_path,
    save_capture,
)
from .service import CameraService, DeviceDetails, ServiceStatus
from .theme import (
    ACCENT_HI,
    BG,
    BORDER,
    CARD,
    DANGER,
    DIM,
    FONT,
    FONT_NUM,
    IMAGE_BG,
    LIVE,
    MUTED,
    TEXT,
    TEXT_SOFT,
    WARN,
)
from .widgets import (
    PaletteTile,
    PillButton,
    RangeSlider,
    SegmentedControl,
    StatusPill,
    ToggleSwitch,
    draw_round_rect,
)

log = logging.getLogger(__name__)

FRAME_WIDTH = 207
FRAME_HEIGHT = 154
SLIDER_MAX = 24576


class SeekViewerApp:
    """Main application window."""

    def __init__(self, root: tk.Tk, *, demo: bool = False) -> None:
        self.root = root
        self.root.title(f"{APP_NAME}")
        self.root.configure(bg=BG)
        self.root.minsize(1120, 780)
        self._center_window(1340, 860)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<KeyPress>", self._on_key)

        self._guide_dialog = None
        self._closing = False
        self._service: CameraService | None = None
        self._demo_active = bool(demo)
        self._details = DeviceDetails(demo=demo)
        self._last_fps = 0.0

        self._status = ServiceStatus(state="connecting", demo=demo)
        self._status_signature: tuple[Any, ...] | None = None
        self._latest_sequence = -1
        self._display_frame: SeekFrame | None = None
        self._display_stats: FrameStats | None = None
        self._frozen = False
        self._frozen_frame: SeekFrame | None = None
        self._last_recorded_sequence = -1

        self._palette_id = DEFAULT_PALETTE_ID
        self._rotation = 0
        self._auto_range = True
        self._smooth = True
        self._auto_initialized = False
        self._auto_low = 0.0
        self._auto_high = 1.0
        self._manual_low = 8000.0
        self._manual_high = 14000.0
        self._current_low = 8000.0
        self._current_high = 14000.0

        self._photo_image = None
        self._photo_item: int | None = None
        self._canvas_geometry: tuple[int, int, int, int, int, int] | None = None
        self._hover_canvas: tuple[int, int] | None = None
        self._hover_data: tuple[int, int, int] | None = None
        self._last_canvas_size = (0, 0)
        self._resize_after: str | None = None
        self._legend_cache: dict[tuple[str, int, int], ImageTk.PhotoImage] = {}

        self._recording = False
        self._record_writer: MJPEGWriter | None = None
        self._record_path: Path | None = None
        self._record_size: tuple[int, int] | None = None
        self._record_fps = 9.0
        self._record_started_at = 0.0

        self._overlay_key: tuple[Any, ...] | None = None
        self._toast_after: str | None = None
        self._status_pill_key: tuple[str, str] | None = None
        self._render_after: str | None = None

        self._load_assets()
        self._build_ui()
        self._apply_theme_titlebar()
        self._show_connecting_overlay()
        self.root.after(60, self._start_initial_service)
        self.root.after(20, self._on_tick)

    # ------------------------------------------------------------------
    # Window and assets
    # ------------------------------------------------------------------
    def _center_window(self, width: int, height: int) -> None:
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2 - 8)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _load_assets(self) -> None:
        assets = Path(__file__).resolve().parent / "assets"
        self._icon_36 = None
        self._icon_72 = None
        try:
            icon_png = assets / "icon.png"
            if icon_png.is_file():
                image = Image.open(icon_png).convert("RGBA")
                self._icon_36 = ImageTk.PhotoImage(
                    image.resize((36, 36), Image.Resampling.LANCZOS)
                )
                self._icon_72 = ImageTk.PhotoImage(
                    image.resize((68, 68), Image.Resampling.LANCZOS)
                )
            icon_ico = assets / "icon.ico"
            if icon_ico.is_file():
                self.root.iconbitmap(default=str(icon_ico))
        except Exception:
            log.debug("Could not load icons", exc_info=True)

    def _apply_theme_titlebar(self) -> None:
        if os.name != "nt":
            return
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            value = ctypes.c_int(1)
            for attribute in (20, 19):
                result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
                )
                if result == 0:
                    break
        except Exception:
            pass

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self._build_header()

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, minsize=350, weight=0)

        self._build_left_card(body)
        self._build_sidebar(body)

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=22, pady=(13, 11))

        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left")
        if self._icon_36 is not None:
            icon_label = tk.Label(brand, image=self._icon_36, bg=BG, bd=0)
            icon_label.pack(side="left", padx=(0, 11))
        titles = tk.Frame(brand, bg=BG)
        titles.pack(side="left")
        tk.Label(
            titles,
            text="Seek Thermal",
            bg=BG,
            fg=TEXT,
            font=(FONT, 14, "bold"),
        ).pack(anchor="w")
        tk.Label(
            titles,
            text="COMPACT THERMAL VIEWER",
            bg=BG,
            fg=ACCENT_HI,
            font=(FONT_NUM, 8, "bold"),
        ).pack(anchor="w", pady=(1, 0))

        self.status_pill = StatusPill(
            header,
            width=174,
            height=32,
            bg=BG,
            text="CONNECTING",
            color=WARN,
        )
        self.status_pill.pack(side="right")
        self.guide_button = PillButton(
            header,
            "Driver guide",
            self._open_guide,
            width=122,
            height=32,
            variant="secondary",
            bg=BG,
            parent_bg=BG,
            font_size=9,
        )
        self.guide_button.pack(side="right", padx=(0, 10))

        version_label = tk.Label(
            header,
            text=f"v{__version__}",
            bg=BG,
            fg=DIM,
            font=(FONT_NUM, 8),
        )
        version_label.pack(side="right", padx=(0, 12))

    def _build_left_card(self, body: tk.Frame) -> None:
        card = tk.Frame(
            body,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        head = tk.Frame(card, bg=CARD)
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(13, 9))
        tk.Label(
            head,
            text="Live view",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 11, "bold"),
        ).pack(side="left")
        self.view_subtitle = tk.Label(
            head,
            text="207 × 154 · relative signal levels",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 9),
        )
        self.view_subtitle.pack(side="left", padx=(12, 0), pady=(2, 0))
        self.recording_hint = tk.Label(
            head,
            text="",
            bg=CARD,
            fg=ACCENT_HI,
            font=(FONT_NUM, 9, "bold"),
        )
        self.recording_hint.pack(side="right")

        self.image_container = tk.Frame(card, bg=IMAGE_BG)
        self.image_container.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.image_container.grid_rowconfigure(0, weight=1)
        self.image_container.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            self.image_container,
            bg=IMAGE_BG,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", self._on_mouse_leave)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double_click)

        self.overlay = tk.Frame(self.image_container, bg=IMAGE_BG)

        self.toast = tk.Label(
            self.image_container,
            text="",
            bg="#1A2633",
            fg=TEXT,
            font=(FONT, 9),
            padx=14,
            pady=7,
            highlightthickness=1,
            highlightbackground="#2A3B4E",
            bd=0,
        )

    def _make_card(self, parent: tk.Frame, title: str) -> tuple[tk.Frame, tk.Frame, tk.Frame]:
        card = tk.Frame(
            parent,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="x", padx=14, pady=(11, 12))
        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        tk.Label(
            head,
            text=title.upper(),
            bg=CARD,
            fg=MUTED,
            font=(FONT_NUM, 8, "bold"),
        ).pack(side="left")
        return card, inner, head

    def _build_sidebar(self, body: tk.Frame) -> None:
        sidebar = tk.Frame(body, bg=BG, width=350)
        sidebar.grid(row=0, column=1, sticky="nsew")
        sidebar.grid_propagate(False)
        self.sidebar = sidebar

        self._build_palette_card(sidebar)
        self._build_display_card(sidebar)
        self._build_capture_card(sidebar)
        self._build_device_card(sidebar)

    def _build_palette_card(self, parent: tk.Frame) -> None:
        card, inner, head = self._make_card(parent, "Palette")
        card.pack(fill="x", pady=(0, 10))
        self.palette_name_label = tk.Label(
            head,
            text=get_palette(self._palette_id).name,
            bg=CARD,
            fg=ACCENT_HI,
            font=(FONT, 8, "bold"),
        )
        self.palette_name_label.pack(side="right")

        grid = tk.Frame(inner, bg=CARD)
        grid.pack(fill="x", pady=(10, 0))
        self.palette_tiles: dict[str, PaletteTile] = {}
        for index, palette in enumerate(PALETTES):
            row, column = divmod(index, 4)
            tile = PaletteTile(
                grid,
                palette,
                self._on_palette_selected,
                selected=palette.id == self._palette_id,
                width=74,
                height=56,
            )
            pad_right = 7 if column < 3 else 0
            pad_bottom = 6 if row == 0 else 0
            tile.grid(row=row, column=column, padx=(0, pad_right), pady=(0, pad_bottom))
            self.palette_tiles[palette.id] = tile

    def _build_display_card(self, parent: tk.Frame) -> None:
        card, inner, _head = self._make_card(parent, "Display")
        card.pack(fill="x", pady=(0, 10))

        orientation_row = tk.Frame(inner, bg=CARD)
        orientation_row.pack(fill="x", pady=(9, 0))
        tk.Label(
            orientation_row,
            text="Orientation",
            bg=CARD,
            fg=TEXT_SOFT,
            font=(FONT, 9),
        ).pack(side="left")
        self.rotation_control = SegmentedControl(
            orientation_row,
            [
                ("0°", 0),
                ("90°", 90),
                ("180°", 180),
                ("270°", 270),
            ],
            self._rotation,
            self._on_rotation_selected,
            width=184,
            height=32,
            bg=CARD,
            font_size=8,
        )
        self.rotation_control.pack(side="right")

        toggles = tk.Frame(inner, bg=CARD)
        toggles.pack(fill="x", pady=(9, 0))
        row_auto = tk.Frame(toggles, bg=CARD)
        row_auto.pack(fill="x")
        tk.Label(
            row_auto,
            text="Auto range",
            bg=CARD,
            fg=TEXT_SOFT,
            font=(FONT, 9),
        ).pack(side="left")
        self.auto_toggle = ToggleSwitch(
            row_auto,
            self._auto_range,
            self._on_auto_range_changed,
            width=40,
            height=22,
            bg=CARD,
        )
        self.auto_toggle.pack(side="right")

        row_smooth = tk.Frame(toggles, bg=CARD)
        row_smooth.pack(fill="x", pady=(4, 0))
        tk.Label(
            row_smooth,
            text="Denoise",
            bg=CARD,
            fg=TEXT_SOFT,
            font=(FONT, 9),
        ).pack(side="left")
        self.smooth_toggle = ToggleSwitch(
            row_smooth,
            self._smooth,
            self._on_smooth_changed,
            width=40,
            height=22,
            bg=CARD,
        )
        self.smooth_toggle.pack(side="right")

        sep = tk.Frame(inner, bg=BORDER, height=1)
        sep.pack(fill="x", pady=(10, 7))

        range_head = tk.Frame(inner, bg=CARD)
        range_head.pack(fill="x")
        tk.Label(
            range_head,
            text="Level range",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8, "bold"),
        ).pack(side="left")
        self.range_value_label = tk.Label(
            range_head,
            text="AUTO  8,000 – 14,000",
            bg=CARD,
            fg=ACCENT_HI,
            font=(FONT_NUM, 8, "bold"),
        )
        self.range_value_label.pack(side="right")

        scales = tk.Frame(inner, bg=CARD)
        scales.pack(fill="x", pady=(4, 0))
        self.range_slider = RangeSlider(
            scales,
            minimum=0,
            maximum=SLIDER_MAX,
            low=8000,
            high=14000,
            command=self._on_range_slider_changed,
            width=320,
            height=34,
            bg=CARD,
        )
        self.range_slider.pack(fill="x")
        self._set_slider_values(8000.0, 14000.0)
        self._update_range_labels()

    def _build_capture_card(self, parent: tk.Frame) -> None:
        card, inner, _head = self._make_card(parent, "Capture")
        card.pack(fill="x", pady=(0, 10))

        self.save_button = PillButton(
            inner,
            "Save snapshot",
            self._save_snapshot,
            width=320,
            height=38,
            variant="primary",
            key="S",
            bg=CARD,
            font_size=10,
            weight="bold",
        )
        self.save_button.pack(fill="x", pady=(9, 0))
        self.save_button.set_enabled(False)

        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        self.record_button = PillButton(
            row,
            "Record",
            self._toggle_recording,
            width=156,
            height=34,
            variant="secondary",
            key="R",
            bg=CARD,
            font_size=9,
        )
        self.record_button.pack(side="left")
        self.freeze_button = PillButton(
            row,
            "Freeze",
            self._toggle_freeze,
            width=156,
            height=34,
            variant="secondary",
            key="Space",
            bg=CARD,
            font_size=9,
        )
        self.freeze_button.pack(side="right")
        self.record_button.set_enabled(False)
        self.freeze_button.set_enabled(False)

    def _build_device_card(self, parent: tk.Frame) -> None:
        card, inner, _head = self._make_card(parent, "Camera")
        card.pack(fill="x")
        self.device_name_label = tk.Label(
            inner,
            text="Seek Thermal Compact",
            bg=CARD,
            fg=TEXT,
            font=(FONT, 10, "bold"),
            anchor="w",
            justify="left",
        )
        self.device_name_label.pack(fill="x", pady=(7, 2))
        self.device_meta_label = tk.Label(
            inner,
            text="289D:0010",
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor="w",
            justify="left",
            wraplength=304,
        )
        self.device_meta_label.pack(fill="x")
        self.demo_exit_button = PillButton(
            inner,
            "Return to live camera",
            lambda: self._switch_service(False),
            width=320,
            height=30,
            variant="soft",
            bg=CARD,
            font_size=9,
        )
        self.demo_exit_button.set_enabled(False)

        self.device_footer = tk.Frame(inner, bg=CARD)
        self.device_footer.pack(fill="x", pady=(7, 0))
        tk.Label(
            self.device_footer,
            text="Images are relative signal levels, not calibrated °C.",
            bg=CARD,
            fg=DIM,
            font=(FONT, 8),
            anchor="w",
            justify="left",
        ).pack(side="left")

    # ------------------------------------------------------------------
    # Service lifecycle
    # ------------------------------------------------------------------
    def _start_initial_service(self) -> None:
        self._start_service()

    def _start_service(self) -> None:
        if self._closing:
            return
        if self._service is not None and self._service.is_alive():
            return
        self._service = CameraService(demo=self._demo_active)
        self._service.start()

    def _switch_service(self, demo: bool) -> None:
        if self._closing:
            return
        if self._recording:
            self._stop_recording(show_message=False)
        old_service = self._service
        if old_service is not None:
            old_service.stop(timeout=5.0)
        self._demo_active = bool(demo)
        self._reset_for_reconnect(starting_demo=demo)
        self._service = CameraService(demo=demo)
        self._service.start()

    def _reset_for_reconnect(self, *, starting_demo: bool = False) -> None:
        self._clear_frame_display()
        self._latest_sequence = -1
        self._last_recorded_sequence = -1
        self._auto_initialized = False
        self._frozen = False
        self._frozen_frame = None
        self._freeze_button_visual(False)
        self._overlay_key = None
        self._status_signature = None
        self._status = ServiceStatus(state="connecting", demo=starting_demo)
        self._details = DeviceDetails(demo=starting_demo)
        self._show_connecting_overlay()
        self._update_device_card()
        self._update_action_states()
        self._update_status_pill()

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._recording:
            self._stop_recording(show_message=False)
        if self._toast_after:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
        service = self._service
        if service is not None:
            service.stop(timeout=0.6)
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Main loop and state handling
    # ------------------------------------------------------------------
    def _on_tick(self) -> None:
        if self._closing:
            return
        service = self._service
        if service is not None:
            frame, stats, fps, status, details = service.latest()
            signature = (
                status.state,
                status.error.code if status.error else None,
                status.demo,
                status.error.message if status.error else None,
            )
            if signature != self._status_signature:
                self._status_signature = signature
                self._on_status_changed(status, details)
            self._update_status_pill(fps=fps)

            if (
                status.state == "live"
                and frame is not None
                and stats is not None
                and frame.sequence != self._latest_sequence
            ):
                self._latest_sequence = frame.sequence
                self._handle_new_frame(frame, stats)
            if self._recording and status.state == "live" and frame is not None:
                if frame.sequence != self._last_recorded_sequence:
                    self._append_record_frame(frame)

        self.root.after(30, self._on_tick)

    def _on_status_changed(self, status: ServiceStatus, details: DeviceDetails) -> None:
        self._status = status
        self._details = details
        self._update_device_card()
        if status.state == "live":
            if self._recording is False:
                self._freeze_button_visual(self._frozen)
            self._hide_overlay()
        elif status.state == "connecting":
            self._clear_frame_display()
            self._show_connecting_overlay()
        elif status.state == "error":
            if self._recording:
                self._stop_recording(show_message=False)
            self._clear_frame_display()
            self._frozen = False
            self._frozen_frame = None
            self._freeze_button_visual(False)
            self._latest_sequence = -1
            self._show_error_overlay(status.error)
        elif status.state == "stopped":
            pass
        self._update_action_states()
        self._update_status_pill()

    def _update_status_pill(self, fps: float | None = None) -> None:
        state = self._status.state
        if state == "live":
            if fps is None:
                fps = self._last_fps
            self._last_fps = float(fps)
            label = "DEMO" if self._demo_active else "LIVE"
            text = f"{label} · {fps:.1f} FPS" if fps > 0 else label
            color = "#B89CFF" if self._demo_active else LIVE
        elif state == "connecting":
            self._last_fps = 0.0
            text, color = "CONNECTING", WARN
        elif state == "error":
            self._last_fps = 0.0
            text, color = "OFFLINE", DANGER
        else:
            self._last_fps = 0.0
            text, color = "STOPPED", DIM
        key = (text, color)
        if key != self._status_pill_key:
            self._status_pill_key = key
            self.status_pill.update_status(text, color)

    def _update_device_card(self) -> None:
        status = self._status
        details = self._details
        self.recording_hint.configure(
            text="RECORDING" if self._recording else ""
        )
        if status.state == "live":
            self.device_name_label.configure(text=details.name)
            if details.demo:
                meta = "Simulated USB stream · 207 × 154\nDiagnostic preview mode"
            else:
                parts = [f"USB {details.usb_id}"]
                if details.firmware:
                    parts.append(f"FW {details.firmware}")
                first = " · ".join(parts)
                second = " · ".join(
                    part
                    for part in (details.bus, details.speed)
                    if part
                )
                third = (
                    f"{details.dead_pixels} bad pixel(s) repaired"
                    if details.dead_pixels
                    else "Live USB stream"
                )
                meta = "\n".join(part for part in (first, second, third) if part)
            self.device_meta_label.configure(text=meta)
        elif status.state == "error" and status.error is not None:
            error = status.error
            self.device_name_label.configure(text="Seek Thermal Compact")
            if error.code == "DRIVER_MISSING":
                meta = "Connected on USB · driver not assigned yet"
            elif error.code == "NO_DEVICE":
                meta = "Not detected · waiting for a USB connection"
            elif error.code in ("DEVICE_BUSY", "ACCESS_DENIED"):
                meta = "In use by another application"
            else:
                meta = "Reconnecting automatically"
            self.device_meta_label.configure(text=meta)
        else:
            self.device_name_label.configure(text="Seek Thermal Compact")
            self.device_meta_label.configure(text="Opening USB camera…")

        if self._demo_active:
            if not self.demo_exit_button.winfo_ismapped():
                self.demo_exit_button.pack(
                    fill="x", pady=(9, 0), before=self.device_footer
                )
            self.demo_exit_button.set_enabled(status.state == "live")
        else:
            if self.demo_exit_button.winfo_ismapped():
                self.demo_exit_button.pack_forget()

    def _update_action_states(self) -> None:
        live = self._status.state == "live"
        has_frame = self._display_frame is not None
        self.save_button.set_enabled(live and has_frame)
        self.freeze_button.set_enabled(live and has_frame)
        self.record_button.set_enabled(live and has_frame)

    # ------------------------------------------------------------------
    # Frame handling
    # ------------------------------------------------------------------
    def _clear_frame_display(self) -> None:
        self._display_frame = None
        self._display_stats = None
        self._canvas_geometry = None
        self._hover_data = None
        self._photo_image = None
        self._photo_item = None
        self.canvas.delete("all")
        self.canvas.configure(cursor="arrow")
        self._last_canvas_size = (0, 0)
        self._update_action_states()

    def _handle_new_frame(self, frame: SeekFrame, stats: FrameStats) -> None:
        if self._frozen:
            # The worker keeps running and recording continues, but the
            # displayed pixels stay latched.
            return
        if self._auto_range:
            self._update_auto_levels(stats)
        self._display_frame = frame
        self._display_stats = stats
        self._set_current_levels_from_mode()
        self._sync_level_controls()
        self._update_action_states()
        self._render_current()

    def _update_auto_levels(self, stats: FrameStats) -> None:
        low, high = auto_levels(stats)
        if not self._auto_initialized:
            self._auto_initialized = True
            self._auto_low = low
            self._auto_high = high
            return
        alpha = 0.24
        self._auto_low += alpha * (low - self._auto_low)
        self._auto_high += alpha * (high - self._auto_high)
        if self._auto_high - self._auto_low < 24.0:
            centre = (self._auto_low + self._auto_high) / 2.0
            self._auto_low = centre - 12.0
            self._auto_high = centre + 12.0

    def _set_current_levels_from_mode(self) -> None:
        if self._auto_range:
            self._current_low = self._auto_low
            self._current_high = self._auto_high
        else:
            self._current_low = self._manual_low
            self._current_high = self._manual_high

    def _sync_level_controls(self) -> None:
        self._set_slider_values(self._current_low, self._current_high)
        self._update_range_labels()

    def _set_slider_values(self, low: float, high: float) -> None:
        self.range_slider.set_values(low, high)

    def _update_range_labels(self) -> None:
        mode = "AUTO" if self._auto_range else "MANUAL"
        self.range_value_label.configure(
            text=f"{mode}  {self._current_low:,.0f} – {self._current_high:,.0f}"
        )

    # ------------------------------------------------------------------
    # Canvas rendering
    # ------------------------------------------------------------------
    def _on_canvas_configure(self, event) -> None:
        size = (int(event.width), int(event.height))
        if size == self._last_canvas_size:
            return
        self._last_canvas_size = size
        if self._display_frame is None:
            return
        if self._resize_after is not None:
            try:
                self.root.after_cancel(self._resize_after)
            except Exception:
                pass
        self._resize_after = self.root.after(30, self._render_after_resize)

    def _render_after_resize(self) -> None:
        self._resize_after = None
        if not self._closing and self._display_frame is not None:
            self._render_current()

    def _canvas_size(self) -> tuple[int, int]:
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width <= 1 or height <= 1:
            width = max(1, self._last_canvas_size[0])
            height = max(1, self._last_canvas_size[1])
        return int(width), int(height)

    def _data_dimensions(self) -> tuple[int, int]:
        if self._rotation in (90, 270):
            return FRAME_HEIGHT, FRAME_WIDTH
        return FRAME_WIDTH, FRAME_HEIGHT

    def _render_current(self) -> None:
        frame = self._display_frame
        if frame is None:
            return
        canvas_w, canvas_h = self._canvas_size()
        if canvas_w < 40 or canvas_h < 40:
            return

        data_w, data_h = self._data_dimensions()
        padding = 10
        available_w = max(1, canvas_w - 2 * padding)
        available_h = max(1, canvas_h - 2 * padding)
        scale = min(available_w / data_w, available_h / data_h)
        display_w = max(1, int(round(data_w * scale)))
        display_h = max(1, int(round(data_h * scale)))
        x0 = (canvas_w - display_w) // 2
        y0 = (canvas_h - display_h) // 2

        palette = get_palette(self._palette_id)
        image = colorize(
            frame.image,
            palette,
            self._current_low,
            self._current_high,
            rotation=self._rotation,
            smooth=self._smooth,
            output_size=(display_w, display_h),
            resample=Image.Resampling.BICUBIC,
        )
        self._photo_image = ImageTk.PhotoImage(image)

        if self._photo_item is None:
            self._photo_item = self.canvas.create_image(
                x0, y0, anchor="nw", image=self._photo_image, tags=("photo",)
            )
        else:
            self.canvas.coords(self._photo_item, x0, y0)
            self.canvas.itemconfigure(self._photo_item, image=self._photo_image)
        self.canvas.tag_lower(self._photo_item)
        self._canvas_geometry = (x0, y0, display_w, display_h, data_w, data_h)
        self.canvas.configure(cursor="crosshair")
        self._compute_hover_data()
        self._draw_overlays()

    def _draw_overlays(self) -> None:
        self.canvas.delete("overlay")
        geometry = self._canvas_geometry
        if geometry is None or self._display_frame is None:
            return
        x0, y0, display_w, display_h, data_w, data_h = geometry

        # image hairline border
        self.canvas.create_rectangle(
            x0 - 1,
            y0 - 1,
            x0 + display_w,
            y0 + display_h,
            outline="#233040",
            tags=("overlay",),
        )

        self._draw_mode_badge(x0, y0)
        self._draw_stats_box(x0, y0, display_w)
        self._draw_legend(x0, y0, display_w, display_h)
        if self._recording:
            self._draw_recording_badge(x0, y0, display_w)
        if self._hover_data is not None and self._hover_canvas is not None:
            self._draw_hover(*self._hover_data)

    def _draw_mode_badge(self, x0: int, y0: int) -> None:
        if self._frozen:
            text = "FROZEN"
            color = WARN
        elif self._demo_active:
            text = "DEMO"
            color = "#B89CFF"
        else:
            text = "LIVE"
            color = LIVE
        font = tkfont.Font(family=FONT_NUM, size=8, weight="bold")
        width = max(74, font.measure(text) + 34)
        height = 26
        bx, by = x0 + 12, y0 + 12
        draw_round_rect(
            self.canvas,
            bx,
            by,
            bx + width,
            by + height,
            height / 2,
            fill="#081018",
            outline="#2A3A4A",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_oval(
            bx + 12,
            by + height / 2 - 3.5,
            bx + 19,
            by + height / 2 + 3.5,
            fill=color,
            outline="",
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + 26,
            by + height / 2,
            text=text,
            anchor="w",
            fill=TEXT,
            font=(FONT_NUM, 8, "bold"),
            tags=("overlay",),
        )

    def _draw_stats_box(self, x0: int, y0: int, display_w: int) -> None:
        stats = self._display_stats
        if stats is None:
            return
        width = 148
        height = 50
        bx = x0 + display_w - 12 - width
        by = y0 + 12
        if bx < x0 + 100:
            bx = x0 + display_w - 8 - width
        draw_round_rect(
            self.canvas,
            bx,
            by,
            bx + width,
            by + height,
            9,
            fill="#081018",
            outline="#2A3A4A",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + 12,
            by + 14,
            text="MAX",
            anchor="w",
            fill=WARN,
            font=(FONT_NUM, 7, "bold"),
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + width - 12,
            by + 14,
            text=f"{stats.maximum:,}",
            anchor="e",
            fill=TEXT,
            font=(FONT_NUM, 10, "bold"),
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + 12,
            by + 35,
            text="MIN",
            anchor="w",
            fill="#7DD3FC",
            font=(FONT_NUM, 7, "bold"),
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + width - 12,
            by + 35,
            text=f"{stats.minimum:,}",
            anchor="e",
            fill=TEXT_SOFT,
            font=(FONT_NUM, 10, "bold"),
            tags=("overlay",),
        )

    def _legend_photo(self, palette: Palette, width: int, height: int) -> ImageTk.PhotoImage:
        key = (palette.id, width, height)
        cached = self._legend_cache.get(key)
        if cached is None:
            cached = ImageTk.PhotoImage(colorbar_image(palette, (width, height)))
            self._legend_cache[key] = cached
        return cached

    def _draw_legend(self, x0: int, y0: int, display_w: int, display_h: int) -> None:
        if display_w < 280 or display_h < 120:
            return
        width = min(308, display_w - 24)
        height = 48
        bx = x0 + (display_w - width) // 2
        by = y0 + display_h - 12 - height
        palette = get_palette(self._palette_id)
        draw_round_rect(
            self.canvas,
            bx,
            by,
            bx + width,
            by + height,
            9,
            fill="#081018",
            outline="#2A3A4A",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + 12,
            by + 12,
            text=palette.name.upper(),
            anchor="w",
            fill=TEXT,
            font=(FONT_NUM, 7, "bold"),
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + width - 12,
            by + 12,
            text="AUTO RANGE" if self._auto_range else "MANUAL RANGE",
            anchor="e",
            fill=MUTED,
            font=(FONT_NUM, 7, "bold"),
            tags=("overlay",),
        )
        bar_width = width - 24
        photo = self._legend_photo(palette, bar_width, 8)
        self.canvas.create_image(
            bx + 12, by + 21, anchor="nw", image=photo, tags=("overlay",)
        )
        self.canvas.create_text(
            bx + 12,
            by + 38,
            text=f"{self._current_low:,.0f}",
            anchor="w",
            fill=TEXT_SOFT,
            font=(FONT_NUM, 7),
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + width - 12,
            by + 38,
            text=f"{self._current_high:,.0f}",
            anchor="e",
            fill=TEXT_SOFT,
            font=(FONT_NUM, 7),
            tags=("overlay",),
        )

    def _draw_recording_badge(self, x0: int, y0: int, display_w: int) -> None:
        elapsed = max(0.0, time.monotonic() - self._record_started_at)
        minutes, seconds = divmod(int(elapsed), 60)
        text = f"REC {minutes:02d}:{seconds:02d}"
        width = 104
        height = 26
        bx = x0 + (display_w - width) // 2
        by = y0 + 12
        draw_round_rect(
            self.canvas,
            bx,
            by,
            bx + width,
            by + height,
            height / 2,
            fill="#170B0D",
            outline="#5B252C",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_oval(
            bx + 12,
            by + height / 2 - 4,
            bx + 20,
            by + height / 2 + 4,
            fill=DANGER,
            outline="",
            tags=("overlay",),
        )
        self.canvas.create_text(
            bx + 27,
            by + height / 2,
            text=text,
            anchor="w",
            fill="#FFD0D0",
            font=(FONT_NUM, 8, "bold"),
            tags=("overlay",),
        )

    def _draw_hover(self, row: int, col: int, value: int) -> None:
        if self._hover_canvas is None or self._canvas_geometry is None:
            return
        mx, my = self._hover_canvas
        x0, y0, display_w, display_h, data_w, data_h = self._canvas_geometry
        if not (x0 <= mx <= x0 + display_w and y0 <= my <= y0 + display_h):
            return
        radius = 9
        self.canvas.create_oval(
            mx - radius,
            my - radius,
            mx + radius,
            my + radius,
            outline="#FFFFFF",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_line(
            mx - 16,
            my,
            mx - radius - 3,
            my,
            fill="#FFFFFF",
            tags=("overlay",),
        )
        self.canvas.create_line(
            mx + radius + 3,
            my,
            mx + 16,
            my,
            fill="#FFFFFF",
            tags=("overlay",),
        )
        self.canvas.create_line(
            mx,
            my - 16,
            mx,
            my - radius - 3,
            fill="#FFFFFF",
            tags=("overlay",),
        )
        self.canvas.create_line(
            mx,
            my + radius + 3,
            mx,
            my + 16,
            fill="#FFFFFF",
            tags=("overlay",),
        )
        label = f"LEVEL {value:,}"
        sub = f"X {col:03d}  Y {row:03d}"
        font = (FONT_NUM, 9, "bold")
        sub_font = (FONT, 8)
        width = max(104, tkfont.Font(family=FONT_NUM, size=9, weight="bold").measure(label) + 24)
        width = max(width, tkfont.Font(family=FONT, size=8).measure(sub) + 24)
        height = 44
        tx = mx + 20
        ty = my + 18
        if tx + width > x0 + display_w - 8:
            tx = mx - 20 - width
        if ty + height > y0 + display_h - 8:
            ty = my - 18 - height
        tx = max(x0 + 8, min(tx, x0 + display_w - width - 8))
        ty = max(y0 + 8, min(ty, y0 + display_h - height - 8))
        draw_round_rect(
            self.canvas,
            tx,
            ty,
            tx + width,
            ty + height,
            8,
            fill="#0B1420",
            outline="#3B4E63",
            width=1,
            tags=("overlay",),
        )
        self.canvas.create_text(
            tx + 10,
            ty + 13,
            text=label,
            anchor="w",
            fill=TEXT,
            font=font,
            tags=("overlay",),
        )
        self.canvas.create_text(
            tx + 10,
            ty + 31,
            text=sub,
            anchor="w",
            fill=MUTED,
            font=sub_font,
            tags=("overlay",),
        )

    # ------------------------------------------------------------------
    # Pointer interaction
    # ------------------------------------------------------------------
    def _on_mouse_move(self, event) -> None:
        self._hover_canvas = (int(event.x), int(event.y))
        self._compute_hover_data()
        if self._display_frame is not None:
            self._draw_overlays()

    def _on_mouse_leave(self, _event=None) -> None:
        self._hover_canvas = None
        self._hover_data = None
        self.canvas.delete("overlay")
        self._draw_overlays()

    def _on_canvas_double_click(self, _event=None) -> None:
        if self._display_frame is not None:
            self._toggle_fullscreen()

    def _compute_hover_data(self) -> None:
        geometry = self._canvas_geometry
        frame = self._display_frame
        if (
            geometry is None
            or frame is None
            or self._hover_canvas is None
        ):
            self._hover_data = None
            return
        x0, y0, display_w, display_h, data_w, data_h = geometry
        mx, my = self._hover_canvas
        if not (x0 <= mx < x0 + display_w and y0 <= my < y0 + display_h):
            self._hover_data = None
            return
        col = min(data_w - 1, max(0, int((mx - x0) * data_w / display_w)))
        row = min(data_h - 1, max(0, int((my - y0) * data_h / display_h)))
        rotated = rotate_array(frame.image, self._rotation)
        if row < rotated.shape[0] and col < rotated.shape[1]:
            value = int(rotated[row, col])
            self._hover_data = (row, col, value)
        else:
            self._hover_data = None

    # ------------------------------------------------------------------
    # Control callbacks
    # ------------------------------------------------------------------
    def _on_palette_selected(self, palette_id: str) -> None:
        if palette_id == self._palette_id:
            return
        self._palette_id = palette_id
        for key, tile in self.palette_tiles.items():
            tile.set_selected(key == palette_id)
        self.palette_name_label.configure(text=get_palette(palette_id).name)
        if self._display_frame is not None:
            self._render_current()

    def _on_rotation_selected(self, rotation: int) -> None:
        if self._recording:
            self.show_toast("Stop recording before changing orientation.")
            self.rotation_control.set_value(self._rotation)
            return
        self._rotation = int(rotation)
        if self._display_frame is not None:
            self._render_current()

    def _on_smooth_changed(self, value: bool) -> None:
        self._smooth = bool(value)
        if self._display_frame is not None:
            self._render_current()

    def _on_auto_range_changed(self, value: bool) -> None:
        self._auto_range = bool(value)
        if self._auto_range:
            stats = self._display_stats
            if stats is not None:
                low, high = auto_levels(stats)
                self._auto_low, self._auto_high = low, high
                self._auto_initialized = True
            else:
                self._auto_initialized = False
        else:
            self._manual_low = float(self._current_low)
            self._manual_high = float(self._current_high)
        self._set_current_levels_from_mode()
        self._sync_level_controls()
        if self._display_frame is not None:
            self._render_current()

    def _on_range_slider_changed(self, low: float, high: float) -> None:
        if self._auto_range:
            self._auto_range = False
            self.auto_toggle.set(False)
        self._manual_low = float(low)
        self._manual_high = float(high)
        self._apply_manual_levels()

    def _apply_manual_levels(self) -> None:
        self._current_low = float(self._manual_low)
        self._current_high = float(self._manual_high)
        self._update_range_labels()
        if self._display_frame is not None:
            self._render_current()

    # ------------------------------------------------------------------
    # Snapshots, recording, freeze
    # ------------------------------------------------------------------
    def _toggle_freeze(self) -> None:
        if self._status.state != "live" or self._display_frame is None:
            return
        if self._frozen:
            self._frozen = False
            self._frozen_frame = None
            self._latest_sequence = -1
            self._freeze_button_visual(False)
            if self._display_frame is not None:
                self._render_current()
        else:
            self._frozen = True
            self._frozen_frame = self._display_frame
            self._freeze_button_visual(True)
            self._render_current()

    def _freeze_button_visual(self, frozen: bool) -> None:
        self.freeze_button.set_text("Unfreeze" if frozen else "Freeze")
        self.freeze_button.set_variant("soft" if frozen else "secondary")

    def _save_snapshot(self) -> None:
        if self._status.state != "live" or self._display_frame is None:
            return
        frame = self._display_frame
        palette = get_palette(self._palette_id)
        data_w, data_h = self._data_dimensions()
        output_size = (data_w * 4, data_h * 4)
        try:
            color_image = colorize(
                frame.image,
                palette,
                self._current_low,
                self._current_high,
                rotation=self._rotation,
                smooth=self._smooth,
                output_size=output_size,
                resample=Image.Resampling.BICUBIC,
            )
            paths = save_capture(
                color_image=color_image,
                raw_image=frame.image,
                rotation=self._rotation,
                metadata={
                    "palette": palette.name,
                    "range": {
                        "low": round(float(self._current_low), 2),
                        "high": round(float(self._current_high), 2),
                        "mode": "auto" if self._auto_range else "manual",
                    },
                    "denoise": self._smooth,
                    "frozen": self._frozen,
                    "frame_id": frame.frame_id,
                    "frame_counter": frame.frame_counter,
                    "camera_usb_id": self._details.usb_id,
                    "camera_firmware": self._details.firmware,
                },
            )
        except Exception as exc:
            log.exception("Snapshot failed")
            self.show_toast(f"Snapshot failed: {exc}")
            return
        self.show_toast(f"Snapshot saved · {paths.color.parent.name}/{paths.color.name}")

    def _toggle_recording(self) -> None:
        if self._recording:
            self._stop_recording(show_message=True)
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if self._status.state != "live" or self._display_frame is None:
            return
        data_w, data_h = self._data_dimensions()
        record_size = (data_w * 4, data_h * 4)
        fps = 9.0
        service = self._service
        if service is not None:
            _f, _s, measured_fps, _status, _details = service.latest()
            if 2.0 <= measured_fps <= 30.0:
                fps = float(round(measured_fps, 1))
        path = record_path(default_capture_directory("videos"))
        writer = MJPEGWriter(
            path,
            width=record_size[0],
            height=record_size[1],
            fps=fps,
            quality=88,
        )
        try:
            writer.open()
        except Exception as exc:
            log.exception("Could not open AVI writer")
            self.show_toast(f"Could not start recording: {exc}")
            return
        self._record_writer = writer
        self._record_path = path
        self._record_size = record_size
        self._record_fps = fps
        self._recording = True
        self._record_started_at = time.monotonic()
        self._last_recorded_sequence = self._latest_sequence
        self.record_button.set_text("Stop recording")
        self.record_button.set_variant("danger")
        self.recording_hint.configure(text="RECORDING")
        self._render_current()
        self.show_toast(f"Recording started · {fps:.1f} fps")

    def _append_record_frame(self, frame: SeekFrame) -> None:
        writer = self._record_writer
        if writer is None or self._record_size is None:
            return
        try:
            image = colorize(
                frame.image,
                get_palette(self._palette_id),
                self._current_low,
                self._current_high,
                rotation=self._rotation,
                smooth=self._smooth,
                output_size=self._record_size,
                resample=Image.Resampling.BICUBIC,
            )
            writer.add_frame(image)
            self._last_recorded_sequence = frame.sequence
        except Exception as exc:
            log.exception("Recording frame failed")
            self._stop_recording(show_message=False)
            self.show_toast(f"Recording stopped: {exc}")

    def _stop_recording(self, *, show_message: bool) -> None:
        writer, self._record_writer = self._record_writer, None
        path, self._record_path = self._record_path, None
        self._recording = False
        self._record_size = None
        frames = 0
        if writer is not None:
            frames = writer.frame_count
            try:
                writer.close()
            except Exception:
                log.exception("Could not finalise AVI")
        self.record_button.set_text("Record")
        self.record_button.set_variant("secondary")
        self.recording_hint.configure(text="")
        if self._display_frame is not None and not self._closing:
            self._render_current()
        if show_message and path is not None:
            duration = max(0.0, time.monotonic() - self._record_started_at)
            self.show_toast(
                f"Video saved · {path.parent.name}/{path.name} "
                f"({frames} frames, {duration:.0f}s)"
            )

    # ------------------------------------------------------------------
    # Overlay
    # ------------------------------------------------------------------
    def _clear_overlay_contents(self) -> None:
        for child in self.overlay.winfo_children():
            child.destroy()

    def _show_connecting_overlay(self) -> None:
        key = ("connecting", self._demo_active)
        if self._overlay_key == key:
            return
        self._overlay_key = key
        self._clear_overlay_contents()
        self._place_overlay()
        wrapper = tk.Frame(self.overlay, bg=IMAGE_BG)
        wrapper.pack(expand=True, fill="both", padx=30, pady=24)
        content = tk.Frame(wrapper, bg=IMAGE_BG)
        content.pack(expand=True)
        if self._icon_72 is not None:
            tk.Label(content, image=self._icon_72, bg=IMAGE_BG, bd=0).pack(
                pady=(0, 16)
            )
        tk.Label(
            content,
            text="STARTING DEMO" if self._demo_active else "CONNECTING",
            bg=IMAGE_BG,
            fg=ACCENT_HI,
            font=(FONT_NUM, 8, "bold"),
        ).pack()
        tk.Label(
            content,
            text=(
                "Preparing the simulated camera"
                if self._demo_active
                else "Opening the Seek Compact"
            ),
            bg=IMAGE_BG,
            fg=TEXT,
            font=(FONT, 20, "bold"),
        ).pack(pady=(6, 6))
        tk.Label(
            content,
            text=(
                "The demo transport speaks the same protocol as the real camera."
                if self._demo_active
                else "This usually takes a second. The first frame warms up the sensor."
            ),
            bg=IMAGE_BG,
            fg=MUTED,
            font=(FONT, 10),
        ).pack()

    def _place_overlay(self) -> None:
        self.overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.overlay.lift()
        if self.toast.winfo_ismapped():
            self.toast.lift()

    def _hide_overlay(self) -> None:
        self.overlay.place_forget()
        self._clear_overlay_contents()
        self._overlay_key = None

    def _show_error_overlay(self, error: SeekAppError | None) -> None:
        code = error.code if error is not None else "UNKNOWN"
        key = ("error", code)
        if self._overlay_key == key:
            return
        self._overlay_key = key
        self._clear_overlay_contents()
        self._place_overlay()

        if error is None:
            title = "Camera connection interrupted"
            body = "The camera stopped responding. It will reconnect automatically."
            steps: list[str] = []
            primary_buttons = [("Rescan now", self._rescan, "primary")]
            secondary_buttons = [("Setup guide", self._open_guide, "secondary"), ("Try demo", self._try_demo, "soft")]
        elif code == "NO_DEVICE":
            title = "Plug in your Seek Compact"
            body = (
                "No Seek Thermal Compact was found on USB. Connect it directly "
                "to a USB-C data port and it will appear here automatically."
            )
            steps = [
                "Use a data-capable USB-C port or adapter — charge-only adapters will not work.",
                "Wait a few seconds while Windows enumerates the camera.",
            ]
            primary_buttons = [("Try demo view", self._try_demo, "primary")]
            secondary_buttons = [("Setup guide", self._open_guide, "secondary")]
        elif code == "DRIVER_MISSING":
            title = "One driver step left"
            body = (
                "Windows sees the Seek Compact, but its data interface "
                "(iAP Interface, interface 0) is not using WinUSB yet. "
                "This is a one-time setup."
            )
            steps = [
                "Open Device Manager and find “iAP Interface” — hardware ID USB\\VID_289D&PID_0010&MI_00.",
                "Update driver → Browse my computer → Let me pick from a list → Universal Serial Bus devices → WinUsb Device. Accept the warning.",
                "Back here, choose Finish setup (admin) and approve the UAC prompt. It registers the interface libusb needs, then resets the camera's USB port.",
                "The viewer reconnects automatically. Replug the camera once if it does not.",
            ]
            primary_buttons = [
                ("Open Device Manager", self._open_device_manager, "primary"),
                ("Finish setup", self._finish_setup, "secondary"),
            ]
            secondary_buttons = [
                ("Setup guide", self._open_guide, "secondary"),
                ("Try demo", self._try_demo, "soft"),
            ]
        elif code in ("DEVICE_BUSY", "ACCESS_DENIED"):
            title = "The camera is in use"
            body = (
                "Windows reports that another application is using the Seek "
                "Compact. Close it and the viewer will reconnect automatically."
            )
            steps = [
                "Close other thermal or camera apps and any browser tab using WebUSB.",
                "If nothing else is open, unplug and reconnect the camera.",
            ]
            primary_buttons = [("Try demo view", self._try_demo, "primary")]
            secondary_buttons = [
                ("Setup guide", self._open_guide, "secondary"),
                ("Rescan now", self._rescan, "secondary"),
            ]
        elif code == "USB_LIBRARY_ERROR":
            title = "USB library failed to start"
            body = (
                "The bundled libusb component could not be loaded. Reinstall the "
                "app or run it from the original folder with its native/ files."
            )
            steps = [
                "Check that the seekthermal_app/native/arm64 folder contains libusb-1.0.dll.",
                "Run the app with --check in a terminal for a detailed diagnostic.",
            ]
            primary_buttons = [("Try demo view", self._try_demo, "primary")]
            secondary_buttons = [("Close", self._on_close, "secondary")]
        else:
            title = "Camera connection interrupted"
            body = (
                "The Seek Compact stopped responding or returned an unexpected "
                "frame. The viewer reconnects automatically."
            )
            steps = [
                "Wait a few seconds. If it does not recover, unplug the camera and plug it back in once.",
                "Avoid USB hubs and charge-only adapters.",
            ]
            primary_buttons = [("Try demo view", self._try_demo, "primary")]
            secondary_buttons = [
                ("Setup guide", self._open_guide, "secondary"),
                ("Rescan now", self._rescan, "secondary"),
            ]

        wrapper = tk.Frame(self.overlay, bg=IMAGE_BG)
        wrapper.pack(expand=True, fill="both", padx=28, pady=22)
        content = tk.Frame(wrapper, bg=IMAGE_BG)
        content.pack(expand=True)

        if self._icon_72 is not None:
            tk.Label(content, image=self._icon_72, bg=IMAGE_BG, bd=0).pack(
                pady=(0, 10)
            )
        tk.Label(
            content,
            text="SEEK COMPACT",
            bg=IMAGE_BG,
            fg=ACCENT_HI,
            font=(FONT_NUM, 8, "bold"),
        ).pack()
        tk.Label(
            content,
            text=title,
            bg=IMAGE_BG,
            fg=TEXT,
            font=(FONT, 21, "bold"),
        ).pack(pady=(4, 6))
        tk.Label(
            content,
            text=body,
            bg=IMAGE_BG,
            fg=TEXT_SOFT,
            font=(FONT, 10),
            wraplength=640,
            justify="center",
        ).pack(pady=(0, 12 if steps else 16))

        if steps:
            box = tk.Frame(
                content,
                bg="#0A1119",
                highlightbackground=BORDER,
                highlightthickness=1,
            )
            box.pack(pady=(0, 16))
            inner = tk.Frame(box, bg="#0A1119")
            inner.pack(padx=15, pady=11)
            for number, step in enumerate(steps, start=1):
                row = tk.Frame(inner, bg="#0A1119")
                row.pack(fill="x", pady=3)
                badge = tk.Canvas(
                    row,
                    width=22,
                    height=22,
                    bg="#0A1119",
                    highlightthickness=0,
                    bd=0,
                )
                badge.pack(side="left", anchor="n", padx=(0, 9))
                badge.create_oval(1, 1, 21, 21, fill="#1B2A3B", outline="")
                badge.create_text(
                    11,
                    11,
                    text=str(number),
                    fill=ACCENT_HI,
                    font=(FONT_NUM, 8, "bold"),
                )
                tk.Label(
                    row,
                    text=step,
                    bg="#0A1119",
                    fg=TEXT_SOFT,
                    font=(FONT, 9),
                    wraplength=575,
                    justify="left",
                    anchor="w",
                ).pack(side="left", fill="x", expand=True)

        buttons = tk.Frame(content, bg=IMAGE_BG)
        buttons.pack()
        for label, command, variant in primary_buttons + secondary_buttons:
            button = PillButton(
                buttons,
                label,
                command,
                width=self._button_width(label),
                height=36,
                variant=variant,
                bg=IMAGE_BG,
                parent_bg=IMAGE_BG,
                font_size=9,
                weight="bold" if variant == "primary" else "normal",
            )
            button.pack(side="left", padx=4)

    @staticmethod
    def _button_width(label: str) -> int:
        widths = {
            "Open Device Manager": 172,
            "Finish setup": 120,
            "Setup guide": 112,
            "Try demo": 96,
            "Try demo view": 128,
            "Rescan now": 112,
            "Close": 80,
        }
        return widths.get(label, 120)

    # ------------------------------------------------------------------
    # Toast
    # ------------------------------------------------------------------
    def show_toast(self, message: str, duration_ms: int = 2800) -> None:
        self.toast.configure(text=message)
        self.toast.place(relx=0.5, rely=0.955, anchor="s")
        self.toast.lift()
        if self._toast_after is not None:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
        self._toast_after = self.root.after(duration_ms, self._hide_toast)

    def _hide_toast(self) -> None:
        self._toast_after = None
        self.toast.place_forget()

    # ------------------------------------------------------------------
    # External actions and keyboard
    # ------------------------------------------------------------------
    def _open_guide(self) -> None:
        try:
            open_guide(self)
        except Exception:
            log.exception("Could not open guide")
            self.show_toast("Could not open the setup guide.")

    def _open_device_manager(self) -> None:
        if open_device_manager(self):
            self.show_toast(
                "Device Manager opened. This app reconnects automatically when ready."
            )

    def _finish_setup(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        helper = project_root / "Finish-SeekSetup.bat"
        script = project_root / "scripts" / "Finish-SeekSetup.ps1"
        if not script.is_file():
            self.show_toast("Setup helper is missing from the app folder.")
            return
        try:
            if os.name == "nt":
                if helper.is_file():
                    os.startfile(str(helper))  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(
                        [
                            "powershell.exe",
                            "-NoProfile",
                            "-ExecutionPolicy",
                            "Bypass",
                            "-File",
                            str(script),
                        ]
                    )
            else:
                self.show_toast("The driver helper is only available on Windows.")
                return
        except Exception as exc:
            log.exception("Could not launch setup helper")
            self.show_toast(f"Could not launch the setup helper: {exc}")
            return
        self.show_toast("Finish-SeekSetup started. Approve the UAC prompt if shown.")

    def _rescan(self) -> None:
        self._switch_service(self._demo_active)
        self.show_toast("Scanning USB again…")

    def _try_demo(self) -> None:
        self._switch_service(True)

    def _toggle_fullscreen(self) -> None:
        try:
            current = bool(self.root.attributes("-fullscreen"))
            self.root.attributes("-fullscreen", not current)
        except tk.TclError:
            pass

    def _on_key(self, event) -> str | None:
        keysym = (event.keysym or "").lower()
        # Ignore shortcuts while a modal guide dialog has focus.
        if self._guide_dialog is not None:
            try:
                if self._guide_dialog.winfo_exists():
                    return None
            except tk.TclError:
                self._guide_dialog = None

        if keysym == "f11":
            self._toggle_fullscreen()
            return "break"
        if keysym == "escape":
            try:
                if self.root.attributes("-fullscreen"):
                    self.root.attributes("-fullscreen", False)
                    return "break"
            except tk.TclError:
                pass
            return None
        if keysym == "s":
            if self.save_button._enabled:
                self._save_snapshot()
            return "break"
        if keysym == "r":
            if self._recording or self.record_button._enabled:
                self._toggle_recording()
            return "break"
        if keysym == "space":
            if self.freeze_button._enabled:
                self._toggle_freeze()
            return "break"
        return None


def run_app(*, demo: bool = False) -> None:
    root = tk.Tk()
    app = SeekViewerApp(root, demo=demo)
    root.mainloop()
    if app._guide_dialog is not None:
        try:
            app._guide_dialog.destroy()
        except Exception:
            pass


if __name__ == "__main__":  # pragma: no cover
    run_app()
