from __future__ import annotations

import unittest

import numpy as np

from seekthermal_app.processing import (
    PALETTES,
    apply_dead_pixel_filter,
    auto_levels,
    build_dead_pixel_mask,
    colorize,
    compute_stats,
    denoise,
    get_palette,
    rotate_array,
)


class ProcessingTests(unittest.TestCase):
    def test_palettes_have_unique_ids_and_256_entry_luts(self) -> None:
        ids = [p.id for p in PALETTES]
        self.assertEqual(len(ids), len(set(ids)))
        for palette in PALETTES:
            lut = palette.lut()
            self.assertEqual(lut.shape, (256, 3))
            self.assertEqual(lut.dtype, np.uint8)
        self.assertIs(get_palette("missing"), get_palette("ironbow"))
        self.assertIs(get_palette("ironbow"), get_palette("ironbow"))

    def test_known_palette_endpoints(self) -> None:
        white = get_palette("whitehot").lut()
        self.assertTrue(np.all(white[0] < 5))
        self.assertTrue(np.all(white[-1] > 250))
        black = get_palette("blackhot").lut()
        self.assertTrue(np.all(black[0] > 250))
        self.assertTrue(np.all(black[-1] < 5))

    def test_stats_and_auto_levels(self) -> None:
        image = np.arange(154 * 207, dtype=np.int32).reshape(154, 207) % 12000
        stats = compute_stats(image)
        self.assertEqual(image.shape, (154, 207))
        self.assertLessEqual(stats.minimum, stats.low)
        self.assertLessEqual(stats.low, stats.high)
        self.assertLessEqual(stats.high, stats.maximum)
        low, high = auto_levels(stats)
        self.assertLess(low, high)

    def test_auto_levels_enforce_minimum_span(self) -> None:
        image = np.full((20, 20), 1000, dtype=np.int32)
        low, high = auto_levels(compute_stats(image))
        self.assertGreaterEqual(high - low, 24)

    def test_dead_pixel_mask_and_repair(self) -> None:
        calibration = np.full((30, 40), 10000.0, dtype=np.float32)
        calibration += np.linspace(0, 120, 40, dtype=np.float32)[None, :]
        calibration[10, 11] = 0
        calibration[20, 25] = 56000
        calibration[15, 15] = 0
        calibration[15, 16] = 0
        mask = build_dead_pixel_mask(calibration)
        self.assertEqual(mask.dtype, bool)
        self.assertEqual(int(mask.sum()), 4)
        self.assertTrue(mask[10, 11])
        self.assertTrue(mask[20, 25])

        image = np.full((30, 40), 5000, dtype=np.int32)
        image[10, 11] = -100
        image[20, 25] = 30000
        image[15, 15] = -100
        image[15, 16] = -100
        repaired = apply_dead_pixel_filter(image, mask)
        self.assertEqual(repaired[10, 11], 5000)
        self.assertEqual(repaired[20, 25], 5000)
        self.assertEqual(repaired[15, 15], 5000)
        self.assertEqual(repaired[15, 16], 5000)

    def test_unusual_calibration_is_not_mass_flagged(self) -> None:
        rng = np.random.default_rng(1)
        calibration = rng.integers(0, 20000, size=(154, 207)).astype(np.float32)
        mask = build_dead_pixel_mask(calibration)
        self.assertFalse(mask.any())

    def test_colorize_rotation_and_output_size(self) -> None:
        image = np.arange(154 * 207, dtype=np.int32).reshape(154, 207)
        img = colorize(
            image,
            get_palette("ironbow"),
            0,
            30000,
            rotation=0,
            output_size=(414, 308),
        )
        self.assertEqual(img.size, (414, 308))
        self.assertEqual(img.mode, "RGB")
        rotated = colorize(
            image,
            get_palette("rainbow"),
            0,
            30000,
            rotation=90,
            output_size=(308, 414),
        )
        self.assertEqual(rotated.size, (308, 414))
        self.assertEqual(rotate_array(image, 90).shape, (207, 154))
        self.assertTrue(np.array_equal(rotate_array(image, 360), image))
        self.assertTrue(np.array_equal(rotate_array(image, 0), image))

    def test_denoise_preserves_shape_and_constant(self) -> None:
        constant = np.full((10, 12), 1234, dtype=np.int32)
        smoothed = denoise(constant)
        self.assertEqual(smoothed.shape, constant.shape)
        self.assertTrue(np.allclose(smoothed, 1234))


if __name__ == "__main__":
    unittest.main()
