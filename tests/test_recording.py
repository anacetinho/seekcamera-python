from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from seekthermal_app.processing import colorize, get_palette
from seekthermal_app.recording import MJPEGWriter, save_capture


class RecordingTests(unittest.TestCase):
    def _frames(self, count: int) -> list[Image.Image]:
        image = np.linspace(1000, 12000, 154 * 207, dtype=np.int32).reshape(154, 207)
        palette = get_palette("ironbow")
        return [
            colorize(
                image + i * 10,
                palette,
                0,
                20000,
                output_size=(414, 308),
            )
            for i in range(count)
        ]

    def test_mjpeg_avi_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.avi"
            frames = self._frames(4)
            with MJPEGWriter(path, width=414, height=308, fps=9.0) as writer:
                for frame in frames:
                    writer.add_frame(frame)
            data = path.read_bytes()
            self.assertEqual(data[0:4], b"RIFF")
            self.assertEqual(data[8:12], b"AVI ")
            self.assertEqual(struct.unpack_from("<I", data, 4)[0], len(data) - 8)
            # hdrl must contain avih, strl, strh, strf
            for token in (b"avih", b"strl", b"strh", b"strf", b"movi", b"idx1"):
                self.assertIn(token, data)

            # avih starts at offset 24, payload at 32; total frames at +16.
            self.assertEqual(data[24:28], b"avih")
            self.assertEqual(struct.unpack_from("<I", data, 32 + 16)[0], 4)
            self.assertEqual(struct.unpack_from("<I", data, 32 + 32)[0], 414)
            self.assertEqual(struct.unpack_from("<I", data, 32 + 36)[0], 308)

            # Validate each indexed chunk and the JPEG markers.
            idx_pos = data.rfind(b"idx1")
            idx_size = struct.unpack_from("<I", data, idx_pos + 4)[0]
            self.assertEqual(idx_size, 16 * 4)
            movi_pos = data.find(b"movi")
            for index in range(4):
                ckid, flags, offset, length = struct.unpack_from(
                    "<4sIII", data, idx_pos + 8 + index * 16
                )
                self.assertEqual(ckid, b"00dc")
                self.assertEqual(flags, 0x10)
                chunk_pos = movi_pos + offset
                self.assertEqual(data[chunk_pos : chunk_pos + 4], b"00dc")
                self.assertEqual(
                    struct.unpack_from("<I", data, chunk_pos + 4)[0], length
                )
                jpeg = data[chunk_pos + 8 : chunk_pos + 8 + length]
                self.assertTrue(jpeg.startswith(b"\xff\xd8"))
                self.assertTrue(jpeg.endswith(b"\xff\xd9"))
            self.assertGreater(len(data), 4000)

    def test_mjpeg_padding_keeps_chunks_aligned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "odd.avi"
            frame = Image.new("RGB", (101, 77), (200, 100, 50))
            writer = MJPEGWriter(path, width=101, height=77, fps=7.5)
            writer.open()
            writer.add_frame(frame)
            writer.add_frame(frame)
            writer.close()
            data = path.read_bytes()
            idx_pos = data.rfind(b"idx1")
            offsets = [
                struct.unpack_from("<III", data, idx_pos + 12 + i * 16)[1:]
                for i in range(2)
            ]
            self.assertEqual(len(offsets), 2)
            # Second chunk must start after the padded first chunk.
            self.assertEqual(offsets[1][0] % 2, 0)

    def test_save_capture_writes_color_raw_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = np.arange(154 * 207, dtype=np.int32).reshape(154, 207) % 14000
            color = colorize(
                image,
                get_palette("amber"),
                0,
                20000,
                output_size=(414, 308),
            )
            paths = save_capture(
                color_image=color,
                raw_image=image,
                rotation=90,
                metadata={"palette": "Amber", "unit_test": True},
                directory=Path(tmp),
            )
            self.assertTrue(paths.color.is_file())
            self.assertTrue(paths.raw.is_file())
            self.assertTrue(paths.metadata.is_file())
            with Image.open(paths.color) as check:
                self.assertEqual(check.size, (414, 308))
                self.assertEqual(check.mode, "RGB")
            with Image.open(paths.raw) as raw:
                self.assertEqual(raw.size, (154, 207))
                self.assertEqual(raw.mode, "I;16")
            metadata = json.loads(paths.metadata.read_text(encoding="utf-8"))
            self.assertEqual(metadata["palette"], "Amber")
            self.assertTrue(metadata["unit_test"])
            self.assertEqual(metadata["rotation_clockwise_degrees"], 90)


if __name__ == "__main__":
    unittest.main()
