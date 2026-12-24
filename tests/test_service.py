from __future__ import annotations

import time
import unittest

from seekthermal_app.service import CameraService


class ServiceTests(unittest.TestCase):
    def test_demo_service_reaches_live_and_stops(self) -> None:
        service = CameraService(
            demo=True,
            retry_interval=0.2,
            demo_frame_interval=0.005,
        )
        service.start()
        try:
            deadline = time.monotonic() + 6.0
            frame = None
            status = None
            details = None
            while time.monotonic() < deadline:
                frame, stats, fps, status, details = service.latest()
                if status.state == "live" and frame is not None and frame.sequence >= 2:
                    break
                time.sleep(0.02)
            self.assertEqual(status.state, "live")
            self.assertIsNotNone(frame)
            self.assertIsNotNone(stats)
            self.assertGreater(frame.sequence, 0)
            self.assertEqual(frame.image.shape, (154, 207))
            self.assertTrue(details.demo)
            self.assertGreater(details.dead_pixels, 0)
        finally:
            service.stop(timeout=5.0)
        self.assertFalse(service.is_alive())


if __name__ == "__main__":
    unittest.main()
