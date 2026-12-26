"""Initial minimap flash, before the marker settles to a small core."""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.map_handlers.vermillion.minimap_ping_tracker import PingStream
from src.map_handlers.vermillion.observations import PingKind, SpawnFilter, SpawnZone
from src.map_handlers.vermillion.ping_shapes import PingShapes


def flash(radius, center=(220, 137), core="diamond"):
    image = np.zeros((259, 280, 3), np.uint8)
    tips = np.array([(1, 0), (0, 1), (-1, 0), (0, -1)], np.int32)
    red = (0, 0, 255)
    cv2.polylines(image, [tips * radius + center], True, red, 2)
    inner = round(0.68 * radius)
    if core == "diamond":
        cv2.fillConvexPoly(image, tips * inner + center, red)
    elif core == "circle":
        cv2.circle(image, center, inner, red, -1)
    elif core == "hollow":
        cv2.polylines(image, [tips * inner + center], True, red, 1)
    image[:, 264:] = 0
    return image


class FlashTests(unittest.TestCase):
    def test_measured_core_containment_during_contraction(self):
        detector = MinimapRedDotDetector()
        with patch.object(detector, "start_worker"), patch("time.perf_counter", return_value=1):
            inside = detector.start_monitor(float("inf"), (200, 116, 240, 158))
            outside = detector.start_monitor(float("inf"), (211, 116, 240, 158))
        for i, radius in enumerate((20, 15)):
            detector._process_minimap(flash(radius)[:, :264], 2 + i / 8, i, 123)
        dot, = detector.get_result(inside)["detections"]
        self.assertEqual(dot["core_bbox_minimap"], (210, 127, 21, 21))
        self.assertEqual(dot["confirmed_by"], "bright_contraction")
        self.assertEqual(detector.get_result(outside)["count"], 0)

    def test_clipped_flash_and_dimmed_map(self):
        for center, dim in [((249, 222), False), ((24, 138), True)]:
            stream = PingStream("match")
            stream.process_frame(np.zeros((259, 280, 3), np.uint8), 0, 210)
            hits = []
            for i, radius in enumerate((20, 15, 20, 15), 1):
                image = flash(radius, center)
                if dim:
                    image[:20, :20] = 245
                    image = cv2.convertScaleAbs(image, alpha=0.4)
                    image[:, 264:] = 255
                hits.extend(e for e in stream.process_frame(image, i / 8, 211)
                            if e.kind == PingKind.APPEARED)
            hit, = hits
            self.assertEqual(hit.first_center_px, center)
            self.assertEqual("clipped" in hit.evidence, center[0] == 249)

    def test_reject_wrong_inner_shapes_and_isolated_dim_markers(self):
        shapes = PingShapes(SpawnFilter())
        for core in ("circle", "hollow"):
            self.assertFalse(shapes.analyze(flash(20, core=core))[1])
        dim = cv2.convertScaleAbs(flash(20), alpha=0.4)
        self.assertFalse(shapes.analyze(dim)[1])
        dim[:20, :20] = 255
        self.assertFalse(shapes.analyze(dim)[1])


@unittest.skipUnless(os.environ.get("SC2_PING_RECORDINGS"), "set SC2_PING_RECORDINGS for MP4 replay")
class RecordingTests(unittest.TestCase):
    # Each window starts one second before the flash. Video time drives
    # sampling only. These tests do not evaluate the game-time predictor.
    PRE_ROLL = 8

    def windows(self, name, starts):
        path = Path(os.environ["SC2_PING_RECORDINGS"]) / f"SC2_20261226_{name}.mp4"
        capture = cv2.VideoCapture(str(path))
        try:
            self.assertEqual(capture.get(cv2.CAP_PROP_FPS), 8, path)
            for start in starts:
                self.assertTrue(capture.set(cv2.CAP_PROP_POS_FRAMES, start - self.PRE_ROLL))
                images = []
                for _ in range(self.PRE_ROLL + 10):
                    ok, image = capture.read()
                    self.assertTrue(ok, start)
                    self.assertEqual(image.shape[:2], (1440, 2560))
                    image = cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_AREA)
                    images.append(image[807:1066, 27:307].copy())
                yield start, images
        finally:
            capture.release()

    def test_right_side_flash(self):
        shapes = PingShapes(SpawnFilter())
        # Zero-based video frames at 2:03, 5:03, ... 17:03 on the HUD.
        for start, images in self.windows("233002", (673, 1709, 2745, 3781, 4816, 5849)):
            pulses = [(i, p) for i, image in enumerate(images[self.PRE_ROLL:]) for p in shapes.analyze(image)[1]
                      if 210 <= p.center[0] <= 230 and 127 <= p.center[1] <= 147]
            self.assertTrue(any(i < j <= 3 and b.contracts_from(a)
                                for i, a in pulses for j, b in pulses), start)
            detector = MinimapRedDotDetector()
            with patch.object(detector, "start_worker"), patch("time.perf_counter", return_value=1):
                key = detector.start_monitor(float("inf"), (185, 100, 255, 171))
            for i, image in enumerate(images):
                detector._process_minimap(image[:, :264], 2 + i / 8, i, None)
            dot, = detector.get_result(key)["detections"]
            self.assertEqual(dot["first_seen"], 2 + self.PRE_ROLL / 8, start)
            self.assertLessEqual(dot["confirmed_at"] - dot["first_seen"], 2 / 8, start)

    def test_vermillion_appearances(self):
        # Individually marked onsets, including both lanes of the split wave.
        starts = {
            1158: SpawnZone.WEST_9, 2039: SpawnZone.WEST_9, 2729: SpawnZone.NE_2,
            4601: SpawnZone.NE_2, 4613: SpawnZone.SOUTH_6, 5069: SpawnZone.NE_2,
            5669: SpawnZone.SE_5, 7606: SpawnZone.SE_5, 8030: SpawnZone.SE_5,
        }
        for start, images in self.windows("225926", starts):
            stream = PingStream("replay")
            hits = [e for i, image in enumerate(images)
                    for e in stream.process_frame(image, i / 8, i // 8)
                    if e.kind == PingKind.APPEARED]
            self.assertEqual(len(hits), 1, start)
            self.assertEqual(stream.geometry.zone_at(hits[0].first_center_px), starts[start], start)
            self.assertIn(hits[0].captured_at * 8 - self.PRE_ROLL, (1, 2), start)
