"""Image processing for Seek Compact frames.

The camera sends 14-bit-ish radiometric signal levels, not calibrated
temperatures.  The viewer maps those levels through an auto-ranging colour
lookup table and deliberately labels values as signal levels rather than °C.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class FrameStats:
    minimum: int
    maximum: int
    mean: float
    low: float
    high: float
    min_position: tuple[int, int]
    max_position: tuple[int, int]


@dataclass(frozen=True)
class Palette:
    id: str
    name: str
    description: str
    anchors: tuple[tuple[float, tuple[int, int, int]], ...]

    @lru_cache(maxsize=8)
    def lut(self) -> np.ndarray:
        positions = np.linspace(0.0, 1.0, 256)
        anchor_positions = np.array([a[0] for a in self.anchors], dtype=np.float64)
        colors = np.array([a[1] for a in self.anchors], dtype=np.float64)
        lut = np.empty((256, 3), dtype=np.uint8)
        for channel in range(3):
            lut[:, channel] = np.clip(
                np.rint(
                    np.interp(positions, anchor_positions, colors[:, channel])
                ),
                0,
                255,
            ).astype(np.uint8)
        return lut


PALETTES: tuple[Palette, ...] = (
    Palette(
        "ironbow",
        "Ironbow",
        "Classic thermal",
        (
            (0.00, (0, 0, 4)),
            (0.08, (10, 3, 30)),
            (0.22, (55, 7, 100)),
            (0.38, (125, 16, 111)),
            (0.52, (205, 43, 74)),
            (0.66, (242, 94, 35)),
            (0.80, (250, 150, 25)),
            (0.92, (251, 210, 82)),
            (1.00, (255, 255, 244)),
        ),
    ),
    Palette(
        "whitehot",
        "White Hot",
        "High contrast mono",
        (
            (0.00, (2, 2, 2)),
            (1.00, (255, 255, 255)),
        ),
    ),
    Palette(
        "blackhot",
        "Black Hot",
        "Inverted mono",
        (
            (0.00, (255, 255, 255)),
            (1.00, (2, 2, 2)),
        ),
    ),
    Palette(
        "rainbow",
        "Rainbow",
        "Full spectrum",
        (
            (0.00, (10, 0, 70)),
            (0.16, (0, 36, 168)),
            (0.33, (0, 148, 222)),
            (0.48, (0, 188, 114)),
            (0.62, (128, 216, 44)),
            (0.76, (255, 231, 34)),
            (0.89, (255, 127, 0)),
            (1.00, (208, 18, 18)),
        ),
    ),
    Palette(
        "amber",
        "Amber",
        "Warm monochrome",
        (
            (0.00, (0, 0, 0)),
            (0.30, (92, 12, 0)),
            (0.55, (191, 62, 0)),
            (0.78, (248, 151, 0)),
            (0.92, (255, 218, 97)),
            (1.00, (255, 255, 230)),
        ),
    ),
    Palette(
        "viridis",
        "Viridis",
        "Perceptual",
        (
            (0.00, (68, 1, 84)),
            (0.25, (59, 82, 139)),
            (0.50, (33, 145, 140)),
            (0.75, (94, 201, 98)),
            (1.00, (253, 231, 37)),
        ),
    ),
    Palette(
        "arctic",
        "Arctic",
        "Cool blue to white",
        (
            (0.00, (2, 6, 23)),
            (0.25, (9, 34, 92)),
            (0.50, (0, 120, 180)),
            (0.75, (77, 203, 222)),
            (1.00, (247, 252, 255)),
        ),
    ),
    Palette(
        "magma",
        "Magma",
        "Deep purple to cream",
        (
            (0.00, (0, 0, 4)),
            (0.25, (60, 15, 110)),
            (0.50, (183, 55, 121)),
            (0.75, (252, 137, 97)),
            (1.00, (252, 253, 191)),
        ),
    ),
)

PALETTE_BY_ID = {palette.id: palette for palette in PALETTES}
DEFAULT_PALETTE_ID = "ironbow"


def get_palette(palette_id: str) -> Palette:
    try:
        return PALETTE_BY_ID[palette_id]
    except KeyError:
        return PALETTE_BY_ID[DEFAULT_PALETTE_ID]


def compute_stats(
    image: np.ndarray,
    *,
    low_percentile: float = 0.5,
    high_percentile: float = 99.5,
) -> FrameStats:
    """Return robust statistics used by the UI for auto-ranging."""

    data = np.asarray(image)
    if data.size == 0:
        raise ValueError("Cannot compute statistics for an empty frame")
    min_index = int(np.argmin(data))
    max_index = int(np.argmax(data))
    height, width = data.shape
    return FrameStats(
        minimum=int(data.flat[min_index]),
        maximum=int(data.flat[max_index]),
        mean=float(data.mean()),
        low=float(np.percentile(data, low_percentile)),
        high=float(np.percentile(data, high_percentile)),
        min_position=(min_index // width, min_index % width),
        max_position=(max_index // width, max_index % width),
    )


def auto_levels(stats: FrameStats, *, min_span: float = 24.0) -> tuple[float, float]:
    low = stats.low
    high = stats.high
    if high - low < min_span:
        centre = (low + high) / 2.0
        low = centre - min_span / 2.0
        high = centre + min_span / 2.0
    return low, high


def build_dead_pixel_mask(calibration_image: np.ndarray) -> np.ndarray:
    """Derive a conservative bad-pixel mask from frame ID 4.

    The calibration frame is expected to be mostly flat.  A pixel is marked
    when it is a strong outlier compared with the median of its 5x5
    neighbourhood.  This catches stuck/hot/dead pixels without touching gently
    varying pixels (the older libseek-thermal heuristic can over-flag pixels on
    some camera revisions).
    """

    values = np.asarray(calibration_image, dtype=np.float32)
    if values.size == 0:
        return np.zeros((0, 0), dtype=bool)

    padded = np.pad(values, 2, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (5, 5))
    local_median = np.median(windows.reshape(values.shape[0], values.shape[1], 25), axis=2)
    residual = values - local_median
    mad = float(np.median(np.abs(residual)))
    threshold = max(350.0, 8.0 * mad)
    mask = np.abs(residual) > threshold

    # If the calibrations look nothing like a flat field, fall back to no repair
    # rather than damaging the live image.
    if mask.mean() > 0.04:
        return np.zeros(values.shape, dtype=bool)
    return mask


def apply_dead_pixel_filter(
    image: np.ndarray, mask: np.ndarray | None
) -> np.ndarray:
    """Replace masked pixels with the mean of their valid 4-neighbours."""

    result = np.array(image, dtype=np.int32, copy=True)
    if mask is None or not mask.any():
        return result

    height, width = result.shape
    mask = np.asarray(mask, dtype=bool)
    pending = {
        (int(y), int(x))
        for y, x in np.argwhere(mask)
        if 0 <= y < height and 0 <= x < width
    }
    if not pending:
        return result

    remaining = set(pending)
    for _ in range(6):
        filled: list[tuple[int, int]] = []
        for y, x in sorted(remaining):
            neighbours: list[int] = []
            if y > 0 and (y - 1, x) not in remaining:
                neighbours.append(int(result[y - 1, x]))
            if y + 1 < height and (y + 1, x) not in remaining:
                neighbours.append(int(result[y + 1, x]))
            if x > 0 and (y, x - 1) not in remaining:
                neighbours.append(int(result[y, x - 1]))
            if x + 1 < width and (y, x + 1) not in remaining:
                neighbours.append(int(result[y, x + 1]))
            if neighbours:
                result[y, x] = int(round(sum(neighbours) / len(neighbours)))
                filled.append((y, x))
        for position in filled:
            remaining.discard(position)
        if not remaining:
            break
    return result


def denoise(image: np.ndarray) -> np.ndarray:
    """Apply a gentle 3x3 binomial smoothing filter."""

    data = np.asarray(image, dtype=np.float32)
    padded = np.pad(data, 1, mode="edge")
    smoothed = (
        padded[:-2, :-2]
        + 2.0 * padded[:-2, 1:-1]
        + padded[:-2, 2:]
        + 2.0 * padded[1:-1, :-2]
        + 4.0 * padded[1:-1, 1:-1]
        + 2.0 * padded[1:-1, 2:]
        + padded[2:, :-2]
        + 2.0 * padded[2:, 1:-1]
        + padded[2:, 2:]
    ) / 16.0
    return smoothed


def level_image(
    image: np.ndarray,
    low: float,
    high: float,
    *,
    smooth: bool = False,
) -> np.ndarray:
    """Map signal levels to 8-bit indices, clipping outside [low, high]."""

    data = denoise(image) if smooth else np.asarray(image, dtype=np.float32)
    span = max(1.0, float(high) - float(low))
    scaled = (data - float(low)) * (255.0 / span)
    return np.clip(np.rint(scaled), 0, 255).astype(np.uint8)


def rotate_array(array: np.ndarray, degrees: int) -> np.ndarray:
    """Rotate an image clockwise by a multiple of 90 degrees."""

    steps = (int(degrees) // 90) % 4
    if steps == 0:
        return array
    return np.rot90(array, k=-steps)


def colorize(
    image: np.ndarray,
    palette: Palette,
    low: float,
    high: float,
    *,
    rotation: int = 0,
    smooth: bool = False,
    output_size: tuple[int, int] | None = None,
    resample: Image.Resampling = Image.Resampling.BICUBIC,
) -> Image.Image:
    """Convert a signal-level image to a resized RGB :class:`PIL.Image`."""

    normalized = level_image(image, low, high, smooth=smooth)
    normalized = rotate_array(normalized, rotation)
    grey = Image.fromarray(normalized)
    if output_size is not None and grey.size != output_size:
        grey = grey.resize(output_size, resample=resample)
    lut = palette.lut()
    return Image.fromarray(lut[np.asarray(grey)])


def colorbar_image(palette: Palette, size: tuple[int, int] = (280, 12)) -> Image.Image:
    ramp = np.tile(np.linspace(0, 255, 256, dtype=np.uint8), (size[1], 1))
    return Image.fromarray(palette.lut()[ramp]).resize(
        size, Image.Resampling.BILINEAR
    )


def thumbnail_image(
    image: np.ndarray,
    palette: Palette,
    size: tuple[int, int] = (164, 52),
) -> Image.Image:
    """A palette preview tile rendered from a real or synthetic frame."""

    low, high = float(image.min()), float(image.max())
    return colorize(
        image,
        palette,
        low,
        high,
        output_size=size,
        resample=Image.Resampling.BILINEAR,
    )
