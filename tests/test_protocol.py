from __future__ import annotations

import unittest

import numpy as np

from seekthermal_app.demo import DemoTransport
from seekthermal_app.protocol import SeekThermalCompact


class ProtocolTests(unittest.TestCase):
    def test_demo_transport_initialises_and_streams(self) -> None:
        camera = SeekThermalCompact(DemoTransport(frame_interval=0))
        try:
            camera.open()
            self.assertTrue(camera.is_open)
            self.assertEqual(camera.dead_pixel_count, 5)
            self.assertEqual(camera.firmware_display, "04.02.01.00")
            self.assertEqual(camera.chip_id, b"DEMO-COMPACT")

            frames = [camera.read_frame() for _ in range(32)]
            self.assertEqual(
                [frame.image.shape for frame in frames],
                [(154, 207)] * len(frames),
            )
            self.assertEqual(
                [frame.raw.shape for frame in frames],
                [(154, 207)] * len(frames),
            )
            self.assertTrue(all(frame.frame_id == 3 for frame in frames))
            self.assertTrue(any(frame.ffc_updated for frame in frames))
            self.assertEqual(
                [frame.sequence for frame in frames],
                list(range(1, len(frames) + 1)),
            )
            self.assertEqual(
                [frame.frame_id for frame in frames],
                [3] * len(frames),
            )
            self.assertGreater(max(f.image.max() for f in frames), 11000)
        finally:
            camera.close()
        self.assertFalse(camera.is_open)

    def test_close_is_idempotent(self) -> None:
        camera = SeekThermalCompact(DemoTransport(frame_interval=0))
        camera.close()
        camera.open()
        camera.close()
        camera.close()
        self.assertFalse(camera.is_open)

    def test_read_before_open_fails(self) -> None:
        camera = SeekThermalCompact(DemoTransport(frame_interval=0))
        from seekthermal_app.errors import ProtocolError

        with self.assertRaises(ProtocolError):
            camera.read_frame()

    def test_raw_frame_metadata_offsets(self) -> None:
        transport = DemoTransport(frame_interval=0)
        camera = SeekThermalCompact(transport)
        camera.open()
        try:
            raw = camera._read_raw_frame()
            self.assertEqual(raw.shape, (156, 208))
            self.assertEqual(raw.dtype, np.uint16)
            self.assertEqual(int(raw.flat[10]), 3)
            self.assertEqual(int(raw.flat[40]), 4)
        finally:
            camera.close()


if __name__ == "__main__":
    unittest.main()
