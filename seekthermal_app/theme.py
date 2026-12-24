"""Colour palette and typography for the desktop viewer."""

from __future__ import annotations

BG = "#070B10"
PANEL = "#0D141C"
CARD = "#101720"
CARD_ALT = "#0A1119"
CARD_RAISED = "#16202C"
BORDER = "#1F2A38"
BORDER_HOVER = "#34465B"
IMAGE_BG = "#05090D"
TEXT = "#EAF0F7"
TEXT_SOFT = "#C6D0DC"
MUTED = "#8896A8"
DIM = "#5B6A7D"
ACCENT = "#FF8A3D"
ACCENT_HI = "#FFAA66"
ACCENT_LO = "#3A2112"
ACCENT_TEXT = "#160C05"
LIVE = "#49DEA0"
WARN = "#FFB454"
DEMO = "#B89CFF"
DANGER = "#FF6B6B"
SLIDER_TROUGH = "#1B2634"

FONT = "Segoe UI"
FONT_NUM = "Bahnschrift"
FONT_MONO = "Consolas"


def font(size: int, weight: str = "normal", family: str = FONT):
    return (family, size, weight)
