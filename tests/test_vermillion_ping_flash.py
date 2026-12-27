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
    def test_support_requires_expanded_flash_and_real_contraction(self):
        center = (249, 222)
        big = flash(20, center)
        blank = np.zeros_like(big)
        dot = blank.copy()
        cv2.circle(dot, center, 3, (0, 0, 255), -1)
        fused = dot.copy()
        for r in (12, 11, 8):
            tips = np.array([(r, 0), (0, r), (-r, 0), (0, -r)], np.int32)
            cv2.polylines(fused, [tips + center], True, (0, 0, 255), 1)
        cv2.line(fused, center, (249, 234), (0, 0, 255), 1)
        circle = dot.copy()
        cv2.circle(circle, center, 12, (0, 0, 255), 2)
        self.assertFalse(PingShapes(SpawnFilter()).analyze(fused)[1])
        for images, expected in [
                ([big, fused], "fused"), ([big, dot, dot], "compact_pair"),
                ([fused, dot, dot], None), ([big, dot], None),
                ([big, dot, blank, dot], None), ([big, circle, circle], None),
                ([big, None, fused, dot, dot], None),
                ([big, big, big], None)]:
            with self.subTest(expected=expected, frames=len(images)):
                stream = PingStream("flash")
                hits = [e for i, image in enumerate([blank] + images)
                        for e in stream.process_frame(image, i / 8, 210 + i)
                        if e.kind == PingKind.APPEARED]
                self.assertEqual(len(hits), int(expected is not None))
                if not any(image is None for image in images):
                    self.check_window(images, hits)
                if expected:
                    self.assertIn(expected, hits[0].evidence)
                    self.assertEqual(hits[0].first_game_second, 211)

    def check_window(self, images, hits):
        detector = MinimapRedDotDetector()
        with patch.object(detector, "start_worker"), patch("time.perf_counter", return_value=1):
            key = detector.start_monitor(float("inf"), (220, 195, 264, 255), "center_in")
        for i, image in enumerate(images, 1):
            detector._process_minimap(image[:, :264], 2 + i / 8, i, 210 + i)
        detections = detector.get_result(key)["detections"]
        self.assertEqual([dot["confirmed_at"] - 2 for dot in detections],
                         [event.captured_at for event in hits])
        for dot in detections:
            self.assertEqual(dot["confirmed_by"], "bright_contraction")

    def test_extended_pair_needs_strong_start_and_continuous_coverage(self):
        center = (249, 222)
        big, small = flash(20, center), flash(15, center)
        for times, expected in [([0.5, 0.975], True), ([0.5, 1.125], False), ([0.975], False)]:
            stream = PingStream("flash")
            stream.process_frame(np.zeros_like(big), 0, 210)
            stream.process_frame(big, 0.1, 210)
            for at in times[:-1]:
                stream.process_frame(big, at, 210)
            hits = [e for e in stream.process_frame(small, times[-1], 211)
                    if e.kind == PingKind.APPEARED]
            self.assertEqual(len(hits), int(expected), times)
            if expected:
                self.assertIn("delayed", hits[0].evidence)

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
