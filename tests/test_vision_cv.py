"""Synthetic OpenCV image tests for corner transparency mask, multi-instance NMS, and threshold boundaries."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    import cv2  # type: ignore[import-untyped]
    import numpy as np  # type: ignore[import-untyped]

    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

from jyauto.core.vision.matcher import (
    VisionEngine,
    build_corner_transparency_mask,
    imwrite_unicode,
)


@unittest.skipUnless(HAS_CV2, "Requires opencv-python-headless and numpy (runs in Windows CI)")
class TestVisionOpenCV(unittest.TestCase):
    def test_corner_transparency_mask_and_nms_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_dir = Path(tmp)

            # Build 20x20 icon with magenta (255, 0, 255) corner background and bright cyan cross foreground
            tpl_a = np.full((20, 20, 3), (255, 0, 255), dtype=np.uint8)
            tpl_a[5:15, 8:12] = (255, 255, 0)
            tpl_a[8:12, 5:15] = (255, 255, 0)

            mask = build_corner_transparency_mask(tpl_a)
            self.assertIsNotNone(mask)
            assert mask is not None
            self.assertEqual(int(mask[0, 0]), 0)
            self.assertEqual(int(mask[10, 10]), 255)

            # Save under a Chinese filename to also verify Unicode IO on Windows
            self.assertTrue(imwrite_unicode(tpl_dir / "团练-上.png", tpl_a))

            # Build a 200x100 scene with a DIFFERENT dark-blue background (40, 20, 10)
            # and stamp two foreground icons at x=30 and x=110
            frame = np.full((100, 200, 3), (40, 20, 10), dtype=np.uint8)
            fg = mask > 0
            for ox in (30, 110):
                patch = frame[40:60, ox : ox + 20]
                patch[fg] = tpl_a[fg]

            engine = VisionEngine(templates_dir=tpl_dir)
            matches = engine.find_all_templates(
                frame,
                ["团练-上.png"],
                roi_name="full_screen",
                threshold=0.90,
                use_corner_mask=True,
                min_distance_px=20,
            )
            self.assertEqual(len(matches), 2)
            self.assertLess(matches[0].center_x, matches[1].center_x)
            self.assertAlmostEqual(matches[0].center_x, 40, delta=2)
            self.assertAlmostEqual(matches[1].center_x, 120, delta=2)


if __name__ == "__main__":
    unittest.main()
