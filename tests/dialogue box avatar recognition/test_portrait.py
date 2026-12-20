import unittest

import cv2
import numpy as np

from build_templates import read_image
from portrait_detector import PAD, RACES, ROOT, PortraitStateMachine, detect_frame


class PortraitTests(unittest.TestCase):
    def test_hysteresis_and_pause(self):
        machine = PortraitStateMachine()

        def feed(*scores):
            return [machine.update(dict(status="paused" if s is None else "active",
                                        score=s)) for s in scores]

        self.assertEqual(feed(.9, .4, .9, None, .9), [None]*4 + ["on"])
        self.assertEqual(feed(0, 0, .4, None, 0, 0), [None]*6)
        self.assertTrue(machine.is_present)
        self.assertEqual(feed(None, 0), [None, "off"])
        machine.reset()
        self.assertEqual(feed(.9), [None])
        machine.reset()
        self.assertEqual(feed(.9), [None])

    def test_invalid_geometry_and_blackout(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertEqual(detect_frame(frame)["status"], "paused")
        with self.assertRaises(ValueError):
            detect_frame(frame[:, :1000])

    @unittest.skipUnless((ROOT / "ref").exists(), "local references required")
    def test_ring_and_transformations(self):
        for stem, race in RACES.items():
            frame = read_image(ROOT / "ref" / f"{stem}.png")
            baseline = detect_frame(frame)["score"]
            frame[332:653, 23:235] = 0
            self.assertAlmostEqual(detect_frame(frame)["score"], baseline, places=5)
            for img in (cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA),
                        cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                        np.roll(frame, (PAD, -PAD), axis=(0, 1)),
                        np.roll(frame, (-PAD, PAD), axis=(0, 1))):
                with self.subTest(race=race, shape=img.shape):
                    result = detect_frame(img)
                    self.assertTrue(result["is_present"])
                    self.assertEqual(result["race"], race)

    @unittest.skipUnless((ROOT / "neg").exists(), "local screenshots required")
    def test_menu_over_portrait(self):
        menu = read_image(ROOT / "neg" / "screenshot_2026-12-20_19-16-50.png")
        frame = read_image(ROOT / "ref" / "人.png")
        menu[290:700, :270] = frame[290:700, :270]
        result = detect_frame(menu)
        self.assertEqual(result["status"], "paused")
        self.assertFalse(result["is_present"])
        self.assertFalse(result["matches"])
