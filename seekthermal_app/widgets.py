"""Custom Canvas widgets used by the Tkinter viewer."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Iterable

from PIL import ImageTk

from .processing import Palette, colorbar_image
from .theme import (
    ACCENT,
    ACCENT_HI,
    ACCENT_TEXT,
    BG,
    BORDER,
    BORDER_HOVER,
    CARD,
    CARD_ALT,
    CARD_RAISED,
    DIM,
    FONT,
    FONT_NUM,
    MUTED,
    TEXT,
    TEXT_SOFT,
)


def rounded_polygon(
    x1: float, y1: float, x2: float, y2: float, radius: float
) -> list[float]:
    """Points for a Canvas polygon with smoothly rounded corners."""

    radius = max(0.0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    r = radius
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def draw_round_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    **kwargs,
) -> int:
    return canvas.create_polygon(
        rounded_polygon(x1, y1, x2, y2, radius),
        smooth=True,
        splinesteps=32,
        **kwargs,
    )


class PillButton(tk.Canvas):
    """A rounded, hoverable push button drawn on a Canvas."""

    VARIANTS = {
        "primary": (ACCENT, ACCENT_HI, ACCENT_TEXT, ACCENT),
        "secondary": (CARD_ALT, "#172333", TEXT, BORDER),
        "soft": ("#172331", "#203044", ACCENT_HI, "#2A3A4B"),
        "danger": ("#3A1B1E", "#4B2227", "#FFC1C1", "#683035"),
        "ghost": (CARD, CARD_RAISED, TEXT_SOFT, CARD),
    }

    def __init__(
        self,
        master,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        width: int = 140,
        height: int = 36,
        variant: str = "secondary",
        key: str | None = None,
        bg: str = CARD,
        font_size: int = 10,
        weight: str = "normal",
        radius: int | None = None,
        parent_bg: str | None = None,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=parent_bg or bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
        )
        self._width = width
        self._height = height
        self._text = text
        self._command = command
        self._variant = variant
        self._key = key
        self._radius = radius if radius is not None else height // 2
        self._font = (FONT, font_size, weight)
        self._key_font = (FONT, max(7, font_size - 2), "bold")
        self._enabled = True
        self._hover = False
        self._dragging = False
        self._bg = bg
        self.configure(cursor="hand2")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    # -- public API ---------------------------------------------------
    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._draw()

    def set_variant(self, variant: str) -> None:
        if variant != self._variant:
            self._variant = variant
            self._draw()

    def set_enabled(self, enabled: bool) -> None:
        if enabled != self._enabled:
            self._enabled = enabled
            self.configure(cursor="hand2" if enabled else "")
            self._draw()

    def set_key(self, key: str | None) -> None:
        if key != self._key:
            self._key = key
            self._draw()

    # -- events -------------------------------------------------------
    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._dragging = False
        self._draw()

    def _on_press(self, _event=None) -> None:
        if self._enabled:
            self._dragging = True

    def _on_release(self, event=None) -> None:
        was_dragging = self._dragging
        self._dragging = False
        if not self._enabled:
            return
        if event is not None and not (
            0 <= event.x <= self._width and 0 <= event.y <= self._height
        ):
            return
        if was_dragging and self._command is not None:
            self._command()
        self._draw()

    # -- drawing ------------------------------------------------------
    def _colors(self) -> tuple[str, str, str, str]:
        fill, hover_fill, text, border = self.VARIANTS.get(
            self._variant, self.VARIANTS["secondary"]
        )
        if not self._enabled:
            return "#101820", "#101820", DIM, BORDER
        if self._hover or self._dragging:
            return hover_fill, hover_fill, text, border
        return fill, hover_fill, text, border

    def _draw(self) -> None:
        self.delete("all")
        fill, _hover, text_color, border = self._colors()
        draw_round_rect(
            self,
            0,
            0,
            self._width,
            self._height,
            self._radius,
            fill=fill,
            outline=border,
            width=1,
        )

        if self._key:
            left_padding = 15
            key_font = tkfont.Font(family=self._key_font[0], size=self._key_font[1], weight=self._key_font[2])
            key_width = key_font.measure(self._key) + 13
            key_height = self._height - 14
            key_x2 = self._width - 10
            key_x1 = key_x2 - max(22, key_width)
            key_y1 = (self._height - key_height) / 2
            if self._variant == "primary":
                key_fill = "#D76B25"
                key_text = ACCENT_TEXT
            elif self._variant == "danger":
                key_fill = "#5A292E"
                key_text = "#FFD0D0"
            else:
                key_fill = "#202C3C"
                key_text = TEXT_SOFT
            draw_round_rect(
                self,
                key_x1,
                key_y1,
                key_x2,
                self._height - key_y1,
                max(4, key_height / 2),
                fill=key_fill,
                outline="",
            )
            self.create_text(
                (key_x1 + key_x2) / 2,
                self._height / 2,
                text=self._key,
                fill=key_text,
                font=self._key_font,
            )
            self.create_text(
                left_padding,
                self._height / 2,
                text=self._text,
                anchor="w",
                fill=text_color,
                font=self._font,
            )
        else:
            self.create_text(
                self._width / 2,
                self._height / 2,
                text=self._text,
                fill=text_color,
                font=self._font,
            )


class ToggleSwitch(tk.Canvas):
    def __init__(
        self,
        master,
        value: bool,
        command: Callable[[bool], None] | None = None,
        *,
        width: int = 40,
        height: int = 22,
        bg: str = CARD,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
            cursor="hand2",
        )
        self._value = bool(value)
        self._command = command
        self._cw = width
        self._h = height
        self.bind("<ButtonRelease-1>", self._toggle)
        self._draw()

    def get(self) -> bool:
        return self._value

    def set(self, value: bool, *, notify: bool = False) -> None:
        value = bool(value)
        if value == self._value:
            return
        self._value = value
        self._draw()
        if notify and self._command is not None:
            self._command(value)

    def _toggle(self, _event=None) -> None:
        self._value = not self._value
        self._draw()
        if self._command is not None:
            self._command(self._value)

    def _draw(self) -> None:
        self.delete("all")
        margin = 2
        radius = (self._h - 2 * margin) / 2
        if self._value:
            fill = ACCENT
            knob = "#FFF4E7"
            knob_x = self._cw - margin - radius
        else:
            fill = "#223040"
            knob = "#8D9CAF"
            knob_x = margin + radius
        draw_round_rect(
            self,
            margin,
            margin,
            self._cw - margin,
            self._h - margin,
            radius,
            fill=fill,
            outline="",
        )
        cy = self._h / 2
        knob_r = radius - 3
        self.create_oval(
            knob_x - knob_r,
            cy - knob_r,
            knob_x + knob_r,
            cy + knob_r,
            fill=knob,
            outline="",
        )


class SegmentedControl(tk.Canvas):
    def __init__(
        self,
        master,
        options: Iterable[tuple[str, object]],
        value: object,
        command: Callable[[object], None] | None = None,
        *,
        width: int = 186,
        height: int = 32,
        bg: str = CARD,
        font_size: int = 8,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
            cursor="hand2",
        )
        self._choices = list(options)
        self._value = value
        self._command = command
        self._cw = width
        self._h = height
        self._font = (FONT, font_size, "bold")
        self._hover_index: int | None = None
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self._draw()

    def set_value(self, value: object, *, notify: bool = False) -> None:
        if value == self._value:
            return
        self._value = value
        self._draw()
        if notify and self._command is not None:
            self._command(value)

    def _index_at(self, x: float) -> int:
        index = int(x // (self._cw / max(1, len(self._choices))))
        return max(0, min(len(self._choices) - 1, index))

    def _on_motion(self, event) -> None:
        index = self._index_at(event.x)
        if index != self._hover_index:
            self._hover_index = index
            self._draw()

    def _on_leave(self, _event=None) -> None:
        if self._hover_index is not None:
            self._hover_index = None
            self._draw()

    def _on_click(self, event) -> None:
        if 0 <= event.x <= self._cw and 0 <= event.y <= self._h:
            index = self._index_at(event.x)
            value = self._choices[index][1]
            if value != self._value:
                self._value = value
                self._draw()
                if self._command is not None:
                    self._command(value)

    def _draw(self) -> None:
        self.delete("all")
        draw_round_rect(
            self,
            0,
            0,
            self._cw,
            self._h,
            self._h / 2,
            fill=CARD_ALT,
            outline=BORDER,
            width=1,
        )
        segment = (self._cw - 4) / max(1, len(self._choices))
        for index, (label, value) in enumerate(self._choices):
            x1 = 2 + index * segment
            x2 = x1 + segment
            selected = value == self._value
            hovered = index == self._hover_index
            if selected:
                draw_round_rect(
                    self,
                    x1 + 2,
                    3,
                    x2 - 2,
                    self._h - 3,
                    (self._h - 6) / 2,
                    fill=ACCENT,
                    outline="",
                )
            elif hovered:
                draw_round_rect(
                    self,
                    x1 + 2,
                    3,
                    x2 - 2,
                    self._h - 3,
                    (self._h - 6) / 2,
                    fill="#172331",
                    outline="",
                )
            self.create_text(
                (x1 + x2) / 2,
                self._h / 2,
                text=label,
                fill=ACCENT_TEXT if selected else (TEXT if hovered else MUTED),
                font=self._font,
            )


class PaletteTile(tk.Canvas):
    _bar_cache: dict[tuple[str, int, int], ImageTk.PhotoImage] = {}

    def __init__(
        self,
        master,
        palette: Palette,
        command: Callable[[str], None] | None = None,
        *,
        selected: bool = False,
        width: int = 74,
        height: int = 56,
        bg: str = CARD,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
            cursor="hand2",
        )
        self.palette = palette
        self._command = command
        self._selected = selected
        self._cw = width
        self._h = height
        self._hover = False
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self._bar_image = self._make_bar(palette, width - 12, 21)
        self._draw()

    def _make_bar(self, palette: Palette, width: int, height: int) -> ImageTk.PhotoImage:
        key = (palette.id, width, height)
        cached = self._bar_cache.get(key)
        if cached is None:
            cached = ImageTk.PhotoImage(colorbar_image(palette, (width, height)))
            self._bar_cache[key] = cached
        return cached

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if selected != self._selected:
            self._selected = selected
            self._draw()

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._draw()

    def _on_click(self, _event=None) -> None:
        if self._command is not None:
            self._command(self.palette.id)

    def _draw(self) -> None:
        self.delete("all")
        border = ACCENT if self._selected else (BORDER_HOVER if self._hover else BORDER)
        draw_round_rect(
            self,
            1,
            1,
            self._cw - 1,
            self._h - 1,
            9,
            fill=CARD_ALT if not self._selected else "#12202D",
            outline=border,
            width=2 if self._selected else 1,
        )
        self.create_image(6, 6, image=self._bar_image, anchor="nw")
        self.create_text(
            self._cw / 2,
            self._h - 13,
            text=self.palette.name,
            fill=TEXT if self._selected else TEXT_SOFT,
            font=(FONT, 8, "bold" if self._selected else "normal"),
        )


class StatusPill(tk.Canvas):
    def __init__(
        self,
        master,
        *,
        width: int = 170,
        height: int = 32,
        bg: str = BG,
        text: str = "CONNECTING",
        color: str = "#FFB454",
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
        )
        self._cw = width
        self._h = height
        self._text = text
        self._color = color
        self._draw()

    def update_status(self, text: str, color: str) -> None:
        if text == self._text and color == self._color:
            return
        self._text = text
        self._color = color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        draw_round_rect(
            self,
            0,
            0,
            self._cw,
            self._h,
            self._h / 2,
            fill="#101A22",
            outline=BORDER,
            width=1,
        )
        self.create_oval(
            14,
            self._h / 2 - 4,
            22,
            self._h / 2 + 4,
            fill=self._color,
            outline="",
        )
        self.create_text(
            30,
            self._h / 2,
            text=self._text,
            anchor="w",
            fill=TEXT,
            font=(FONT_NUM, 9, "bold"),
        )


class RangeSlider(tk.Canvas):
    """A compact two-handle range control drawn on a Canvas."""

    def __init__(
        self,
        master,
        *,
        minimum: float = 0,
        maximum: float = 32768,
        low: float = 0,
        high: float = 1,
        command: Callable[[float, float], None] | None = None,
        width: int = 320,
        height: int = 34,
        bg: str = CARD,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            takefocus=0,
            cursor="sb_h_double_arrow",
        )
        self._cw = width
        self._ch = height
        self._minimum = float(minimum)
        self._maximum = float(maximum)
        self._low = self._clamp(low)
        self._high = self._clamp(high)
        if self._high < self._low:
            self._low, self._high = self._high, self._low
        self._command = command
        self._dragging: str | None = None
        self._hover: str | None = None
        self._pad = 12
        self._track_y = 17
        self._min_gap = 24.0
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Motion>", self._on_hover)
        self.bind("<Leave>", self._on_leave)
        self._draw()

    # -- geometry helpers ---------------------------------------------
    def _clamp(self, value: float) -> float:
        return max(self._minimum, min(self._maximum, float(value)))

    def _value_to_x(self, value: float) -> float:
        span = self._maximum - self._minimum
        if span <= 0:
            return self._pad
        usable = self._cw - 2 * self._pad
        return self._pad + (self._clamp(value) - self._minimum) / span * usable

    def _x_to_value(self, x: float) -> float:
        span = self._maximum - self._minimum
        usable = max(1.0, self._cw - 2 * self._pad)
        return self._minimum + (x - self._pad) / usable * span

    # -- public API ---------------------------------------------------
    def set_values(self, low: float, high: float) -> None:
        self._low = self._clamp(low)
        self._high = self._clamp(high)
        if self._high < self._low:
            self._low, self._high = self._high, self._low
        self._draw()

    def get(self) -> tuple[float, float]:
        return self._low, self._high

    # -- events -------------------------------------------------------
    def _nearest_handle(self, x: float) -> str:
        low_x = self._value_to_x(self._low)
        high_x = self._value_to_x(self._high)
        return "low" if abs(x - low_x) <= abs(x - high_x) else "high"

    def _on_press(self, event) -> None:
        which = self._nearest_handle(event.x)
        self._dragging = which
        self._hover = which
        self._move_handle(which, event.x)

    def _on_drag(self, event) -> None:
        if self._dragging is None:
            return
        self._move_handle(self._dragging, event.x)

    def _on_release(self, _event=None) -> None:
        self._dragging = None
        self._draw()

    def _on_hover(self, event) -> None:
        hover = self._nearest_handle(event.x)
        if hover != self._hover:
            self._hover = hover
            self._draw()

    def _on_leave(self, _event=None) -> None:
        if self._dragging is None and self._hover is not None:
            self._hover = None
            self._draw()

    def _move_handle(self, which: str, x: float) -> None:
        value = self._x_to_value(x)
        if which == "low":
            value = max(self._minimum, min(value, self._high - self._min_gap))
            self._low = value
        else:
            value = min(self._maximum, max(value, self._low + self._min_gap))
            self._high = value
        self._draw()
        if self._command is not None:
            self._command(self._low, self._high)

    # -- drawing ------------------------------------------------------
    def _draw(self) -> None:
        self.delete("all")
        x1 = self._pad
        x2 = self._cw - self._pad
        # Full track
        self.create_line(
            x1,
            self._track_y,
            x2,
            self._track_y,
            fill="#1D2A39",
            width=5,
            capstyle="round",
        )
        low_x = self._value_to_x(self._low)
        high_x = self._value_to_x(self._high)
        # Selected span
        if high_x - low_x >= 1:
            self.create_line(
                low_x,
                self._track_y,
                high_x,
                self._track_y,
                fill="#C96B2D",
                width=5,
                capstyle="round",
            )
        for which, value_x in (("low", low_x), ("high", high_x)):
            active = self._dragging == which or self._hover == which
            radius = 8 if active or self._dragging == which else 7
            fill = ACCENT if active or self._dragging == which else "#EAF0F7"
            self.create_oval(
                value_x - radius,
                self._track_y - radius,
                value_x + radius,
                self._track_y + radius,
                fill=fill,
                outline="#0A1119",
                width=2,
            )
            inner = 2.5 if radius >= 8 else 2.0
            self.create_oval(
                value_x - inner,
                self._track_y - inner,
                value_x + inner,
                self._track_y + inner,
                fill="#0A1119" if (active or self._dragging == which) else "#9A4F1F",
                outline="",
            )
