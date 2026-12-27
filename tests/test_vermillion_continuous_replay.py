"""Opt-in full recordings. Keep one continuous tracker through every frame."""

from collections import deque
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import cv2

from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.map_handlers.vermillion.minimap_ping_tracker import PingStream
from src.map_handlers.vermillion.observations import PingKind, SpawnZone


W, NE, S, SE = SpawnZone.WEST_9, SpawnZone.NE_2, SpawnZone.SOUTH_6, SpawnZone.SE_5
# Zero-based first bright frames, including both lanes when wave 4 splits.
REPLAYS = {
    "20261227_003805": (10319, [
        (1080, W), (1977, W), (2559, W), (4424, SE), (5335, SE),
        (5826, SE), (7422, SE), (8468, SE), (9306, SE), (10003, SE),
    ]),
    "20261226_225926": (8748, [
        (1158, W), (2039, W), (2729, NE), (4601, NE), (4613, S),
        (5069, NE), (5669, SE), (7606, SE), (8030, SE),
    ]),
    "20261226_174727": (9586, [
        (1227, W), (2111, W), (2834, W), (4666, NE), (4676, S),
        (5192, S), (5913, NE), (7457, SE), (8049, SE),
    ]),
}


@unittest.skipUnless(os.environ.get("SC2_TVP_FULL_REPLAY"), "set SC2_TVP_FULL_REPLAY for full MP4s")
class ContinuousReplayTests(unittest.TestCase):
    def minimaps(self, name):
        path = Path(os.environ["SC2_TVP_FULL_REPLAY"]) / f"SC2_{name}.mp4"
        capture = cv2.VideoCapture(str(path))
        try:
            self.assertEqual(capture.get(cv2.CAP_PROP_FPS), 8, path)
            for i in range(REPLAYS[name][0]):
                ok, image = capture.read()
                self.assertTrue(ok, (path, i))
                self.assertEqual(image.shape[:2], (1440, 2560))
                # Aligned 4:3 crop gives the same pixels as resizing to 1920x1080
                # then extracting [807:1066, 27:307], including the HUD margin.
                yield cv2.resize(image[1076:1424, 36:412], (282, 261),
                                 interpolation=cv2.INTER_AREA)[:259, :280]
            self.assertFalse(capture.grab(), path)
        finally:
            capture.release()

    def test_continuous_appearances(self):
        for name, (length, expected) in REPLAYS.items():
            with self.subTest(name=name):
                stream = PingStream(name)
                recent = deque(maxlen=17)
                actual = []
                count = 0
                for i, image in enumerate(self.minimaps(name)):
                    count += 1
                    if name == "20261227_003805":
                        recent.append(image)
                        if i - 8 in (4424, 5826, 7422):
                            self.check_window_parity(recent, i - 8)
                    # Stand-in monotonic clock for image tracking, not a game-time forecast.
                    for event in stream.process_frame(image, i / 8, i // 8):
                        self.assertNotEqual(event.kind, PingKind.INTERRUPTED, i)
                        if event.kind == PingKind.APPEARED:
                            actual.append((i, stream.geometry.zone_at(event.first_center_px)))
                self.assertEqual(count, length)
                self.assertEqual(len(actual), len(expected), actual)
                for (confirmed, zone), (start, wanted) in zip(actual, expected):
                    self.assertEqual(zone, wanted, start)
                    self.assertIn(confirmed - start, (1, 2), start)

    def check_window_parity(self, images, start):
        # Compare the standard window to the continuous stream, then drop
        # both frames immediately after the initial large flash.
        for skip, evidence in [((), "contraction"), ((9, 10), "compact_pair")]:
            stream = PingStream("comparison")
            detector = MinimapRedDotDetector()
            with patch.object(detector, "start_worker"), patch("time.perf_counter", return_value=1):
                key = detector.start_monitor(float("inf"), (220, 195, 264, 255), "center_in")
            hits = []
            for i, image in enumerate(images):
                if i in skip:
                    continue
                detector._process_minimap(image[:, :264], 2 + i / 8, i, i // 8)
                hits.extend(event for event in stream.process_frame(image, 2 + i / 8, i // 8)
                            if event.kind == PingKind.APPEARED)
            self.assertEqual(len(hits), 1, start)
            self.assertIn(evidence, hits[0].evidence, start)
            self.assertEqual(stream.geometry.zone_at(hits[0].first_center_px), SE)
            dot, = detector.get_result(key)["detections"]
            self.assertEqual(dot["confirmed_by"], "bright_contraction", start)
            self.assertEqual(dot["confirmed_at"], hits[0].captured_at, start)
