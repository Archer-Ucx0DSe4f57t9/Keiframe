"""Synthetic 1920-wide BGR captures, 264x259 inner ROI, no live client."""

import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.game_state_service import state
from src.map_handlers.vermillion import (
    PingKind, SpawnFilter, SpawnZone, VermillionWavePredictor,
)
from src.map_handlers.vermillion.minimap_ping_tracker import MinimapPingTracker, PingStream


WEST, NE, SOUTH, SE = (22, 138), (240, 38), (144, 230), (251, 230)
RED = (0, 0, 255)


def frame(*markers, width=264, crop=None, core=True, circle=False, color=RED):
    image = np.zeros((259, width, 3), np.uint8)
    for (x, y), r in markers:
        if r and circle:
            cv2.circle(image, (x, y), r, color, 2)
        elif r:
            vertices = [(x - r, y), (x, y - r), (x + r, y), (x, y + r)]
            cv2.polylines(image, [np.array(vertices, np.int32)], True, color, 2)
        if core:
            cv2.circle(image, (x, y), 3, color, -1)
    if crop is not None:
        image[:, crop:] = 0
    return image


def appearances(events):
    return [event for event in events if event.kind == PingKind.APPEARED]


class MinimapTests(unittest.TestCase):
    def setUp(self):
        self.stream = PingStream("session")
        self.events = []
        self.index = 0

    def send(self, image, second=None):
        at = self.index / 8
        self.index += 1
        events = self.stream.process_frame(image, at, 210 + int(at) if second is None else second)
        self.events.extend(events)
        return events

    def test_map_boundaries_offset_and_padding(self):
        geometry = SpawnFilter()
        for center, zone in zip((WEST, NE, SOUTH, SE), SpawnZone):
            self.assertEqual(geometry.zone_at(center), zone)
        self.assertIsNone(geometry.zone_at((265, 230)))
        self.assertIsNone(geometry.zone_at((132, 129)))
        for distance, expected in [(20, SpawnZone.WEST_9), (20.01, None)]:
            pixel = ((25.31 + distance - 10) * 264 / 180, (184 - 88.4) * 259 / 180)
            self.assertEqual(geometry.zone_at(pixel), expected)
        shifted = SpawnFilter(left=5, top=9, width=180, height=172, padded=False)
        self.assertEqual(shifted.world((5, 9)), (10, 180))
        self.assertEqual(shifted.world((185, 181)), (190, 8))
        self.assertEqual(shifted.normalized((95, 95)), (0.5, 0.5))

    def test_four_zones_first_center_and_clock(self):
        self.send(frame(), 212)
        self.send(frame(*[(p, 21) for p in (WEST, NE, SOUTH, SE)]), 213)
        self.send(frame(*[((x+2, y-1), 14) for x, y in (WEST, NE, SOUTH, SE)]), 214)
        hits = appearances(self.events)
        self.assertEqual(len(hits), 4)
        for hit, point, zone in zip(hits, (WEST, NE, SOUTH, SE), SpawnZone):
            self.assertEqual(hit.first_center_px, point)
            self.assertNotEqual(hit.first_center_px, hit.center_px)
            self.assertEqual(hit.last_empty_second, 212)
            candidate = self.stream.geometry.candidate(hit)
            self.assertEqual(candidate.zone, zone)
            self.assertEqual((candidate.first_seen, candidate.confirmed_at), (213, 214))
            self.assertEqual(candidate.position_world, self.stream.geometry.world(point))

    def test_short_southeast_pulse_with_capture_margin_and_hud_clipping(self):
        for width, crop in [(280, None), (264, None), (280, 264), (280, 259), (280, 256)]:
            with self.subTest(width=width, crop=crop):
                stream = PingStream("se")
                stream.process_frame(frame(width=width), 0, 212)
                stream.process_frame(frame((SE, 23), width=width, crop=crop), 0.1, 213)
                events = stream.process_frame(frame((SE, 15), width=width, crop=crop), 0.2, 213)
                hit, = appearances(events)
                self.assertEqual(hit.first_center_px, SE)
                self.assertEqual("clipped" in hit.evidence, width == 264 or crop is not None)
                self.assertEqual(stream.geometry.candidate(hit).zone, SpawnZone.SE_5)

    def test_repeated_pulses_core_only_and_short_occlusion_count_once(self):
        self.send(frame())
        for r in (22, 19, 15, 10, 0, 0, 0, 0, 22, 15, 12):
            self.send(frame((SE, r)))
        self.send(frame())
        for r in (21, 14, 11):
            self.send(frame((SE, r)))
        self.assertEqual(len(appearances(self.events)), 1)
        self.assertNotIn(PingKind.LEFT, [e.kind for e in self.events])

    def test_same_zone_appears_again_ten_game_seconds_later(self):
        self.send(frame())
        for _ in range(2):
            for r in (22, 15):
                self.send(frame((SE, r)))
            for _ in range(78):
                self.send(frame())
        first, second = appearances(self.events)
        self.assertEqual(second.first_game_second - first.first_game_second, 10)
        self.assertNotEqual(first.track_id, second.track_id)
        self.assertEqual(sum(e.kind == PingKind.LEFT for e in self.events), 2)

    def test_fringe_pixels_release_old_track_but_a_central_core_does_not(self):
        self.send(frame())
        for r in (21, 14):
            self.send(frame((WEST, r)))
        for offset in (0, 4):
            patch = frame()
            patch[WEST[1] + offset, WEST[0] - 1:WEST[0] + 2] = RED
            for _ in range(6):
                self.send(patch)
            self.assertEqual(sum(e.kind == PingKind.LEFT for e in self.events), int(offset != 0))
        for r in (21, 14):
            self.send(frame(((24, 124), r)))
        self.assertEqual(len(appearances(self.events)), 2)

    def test_ordinary_small_core_does_not_get_extra_confirmation_time(self):
        self.send(frame())
        for r in (21, 0, 0, 0, 0, 0, 0, 14):
            self.send(frame((SE, r)))
        self.assertFalse(appearances(self.events))

    def test_movement_split_and_merge_do_not_create_extra_confirmation(self):
        self.send(frame())
        for r in (21, 15):
            self.send(frame((SOUTH, r)))
        for x in (139, 132, 125, 120):
            self.send(frame(((x, 230), 12)))
        for r in (18, 12, 18, 12):
            self.send(frame(((120, 230), 12), ((166, 230), r)))
        self.send(frame((SOUTH, 12)))
        self.assertIn(PingKind.MOVED, [e.kind for e in self.events])
        self.assertEqual(len(appearances(self.events)), 1)

    def test_reject_noise_circles_missing_core_and_outside(self):
        for options, center, radii in [
                ({}, WEST, (18, 18, 18)), ({}, WEST, (15, 19, 23)),
                ({}, SE, (0, 0, 0)), ({"circle": True}, SE, (23, 16, 12)),
                ({"circle": True}, SOUTH, (23, 15, 10)),
                ({"core": False}, SE, (22, 16, 10)),
                ({"crop": 250}, SE, (23, 16, 10)), ({"crop": 251}, SE, (23, 16, 10)),
                ({"color": (0, 0, 90)}, SOUTH, (21, 15, 10)),
                ({}, (130, 120), (21, 15, 10))]:
            with self.subTest(options=options, center=center, radii=radii):
                stream = PingStream("noise")
                stream.process_frame(frame(), 0, 210)
                for i, r in enumerate(radii, 1):
                    image = frame((center, r), **options)
                    self.assertFalse(appearances(stream.process_frame(image, i / 8, 210)))

    def test_existing_marker_entering_fence_is_not_new(self):
        self.send(frame())
        for x, r in ((111, 23), (116, 21), (119, 14)):
            self.send(frame(((x, 230), r)))
        self.assertFalse(appearances(self.events))

    def test_core_surviving_interruption_is_not_a_fresh_start(self):
        self.send(frame())
        self.stream.interrupt(0.1)
        self.send(frame((SE, 0)))
        self.send(frame((SE, 23)))
        self.send(frame((SE, 15)))
        self.assertFalse(appearances(self.events))
        for _ in range(4):
            self.send(frame())
        self.send(frame((SE, 23)))
        self.send(frame((SE, 15)))
        self.assertEqual(len(appearances(self.events)), 1)

    def test_normalized_synthetic_resolutions(self):
        for width in (1920, 2560, 3840):
            with self.subTest(width=width):
                stream = PingStream("scaled")
                stream.process_frame(frame(), 0, 212)
                for i, r in enumerate((23, 15), 1):
                    image = frame(*[(p, r) for p in (WEST, NE, SOUTH, SE)], width=280, crop=264)
                    native = cv2.resize(image, None, fx=width/1920, fy=width/1920)
                    roi = cv2.resize(native, (280, 259), interpolation=cv2.INTER_AREA)
                    events = stream.process_frame(roi, i/8, 213)
                self.assertEqual(len(appearances(events)), 4)

    def test_two_observations_within_one_second_after_valid_departure(self):
        self.send(frame())
        for r in (22, 15):
            self.send(frame((SE, r)))
        for _ in range(3):
            self.send(frame())
        for r in (22, 15):
            self.send(frame((SE, r)))
        self.assertEqual(len(appearances(self.events)), 2)

    def test_gap_cannot_supply_empty_frame_or_pair_across_loss(self):
        self.send(frame())
        self.send(frame((SE, 22)))
        gap, = self.stream.process_frame(None, 0.15, None)
        self.assertEqual(gap.kind, PingKind.INTERRUPTED)
        self.assertFalse(gap.coverage_valid)
        self.assertEqual(self.stream.process_frame(frame(), 0.16, None), [])
        for r in (15, 22, 15):
            self.send(frame((SE, r)))
        self.assertFalse(appearances(self.events))
        for _ in range(4):
            self.send(frame())
        for r in (21, 15):
            self.send(frame((SE, r)))
        self.assertEqual(len(appearances(self.events)), 1)

    def test_mid_pulse_start_duplicate_frame_and_clock_jump(self):
        for r in (22, 15):
            self.send(frame((SE, r)))
        self.assertFalse(appearances(self.events))
        for _ in range(4):
            self.send(frame())
        self.send(frame((SE, 22)))
        self.assertFalse(self.stream.process_frame(frame((SE, 15)), 0.75, 210))
        events = self.send(frame((SE, 15)), 220)
        self.assertEqual(events[0].kind, PingKind.INTERRUPTED)
        self.assertFalse(appearances(events))


class SharedWorkerTests(unittest.TestCase):
    def setUp(self):
        self.detector = MinimapRedDotDetector()
        self.tracker = MinimapPingTracker(self.detector)
        worker = patch.object(self.detector, "start_worker")
        worker.start()
        self.addCleanup(worker.stop)
        clock = patch("time.perf_counter", return_value=1)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.addCleanup(self.tracker.shutdown)
        self.key = self.tracker.start_continuous_monitor("match")

    def feed(self, image, at, second, game="match"):
        large = np.zeros((1080, 1920, 3), np.uint8)
        large[807:1066, 27:27 + image.shape[1]] = image
        self.clock.return_value = at + 0.01
        with patch.multiple(state, latest_screenshot=large, screenshot_captured_at=at,
                            screenshot_game_second=second, screenshot_game_id=game):
            self.detector._process_once()
            self.detector._process_once()

    def test_diagnostics_are_windowed_and_cleared_on_reset(self):
        self.feed(frame(), 2, 212)
        self.feed(frame((SE, 23)), 2.1, 213)
        self.feed(frame((SE, 15)), 2.3, 213)
        details = self.tracker.diagnostics(213, 214)
        self.assertIn("frames=2 max_gap=0.200s", details)
        self.assertIn("213/SE_5/confirmed", details)
        self.assertNotIn(self.key, details)
        self.tracker.reset()
        self.assertIn("frames=0", self.tracker.diagnostics(213, 214))

    def test_subscribers_share_read_only_analysis_and_keep_raw_api(self):
        seen, raw = [], []
        extra = self.detector.subscribe_diamonds(lambda observation, *args: seen.append(observation))
        original = self.detector.subscribe_frames(lambda image, *args: raw.append(image))
        self.addCleanup(self.detector.unsubscribe_diamonds, extra)
        self.addCleanup(self.detector.unsubscribe_frames, original)
        analyzer = self.detector._analyzer
        with patch.object(analyzer, "analyze_diamonds", wraps=analyzer.analyze_diamonds) as analyze:
            self.feed(frame((SE, 23), width=280), 2, 212)
            self.assertEqual(analyze.call_count, 1)
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].mask.flags.writeable)
        self.assertEqual(seen[0].pulses[0].center, SE)
        self.assertEqual(raw[0].shape, (259, 280, 3))
        self.assertFalse(raw[0].flags.writeable)
        self.tracker.reset()
        self.detector.unsubscribe_frames(original)
        self.assertTrue(self.detector.has_active_monitors())
        self.detector.unsubscribe_diamonds(extra)
        self.assertFalse(self.detector.has_active_monitors())

    def test_shared_worker_to_predictor_and_independent_stop(self):
        other = self.detector.start_monitor(float("inf"))
        self.assertEqual(self.key, self.tracker.start_continuous_monitor("match"))
        self.feed(frame(), 2, 212)
        self.feed(frame((SE, 23), width=280), 2.1, 213)
        self.feed(frame((SE, 15), width=280), 2.2, 214)
        events = self.tracker.drain_observations(self.key)
        self.assertEqual([e.kind for e in events], [PingKind.EMPTY, PingKind.APPEARED])
        self.assertNotIn("clipped", events[-1].evidence)
        self.assertFalse(self.tracker.drain_observations(self.key))
        candidates = [c for e in events if (c := self.tracker.geometry.candidate(e))]
        snapshot = VermillionWavePredictor().advance(214, candidates)
        self.assertEqual(snapshot.ground_delay, 3)
        self.assertEqual(snapshot.next_wave, 2)
        self.tracker.stop_monitor(self.key)
        self.tracker.stop_monitor(self.key)
        self.assertTrue(self.detector.has_active_monitors())
        self.assertEqual(self.detector.get_result(other)["frame_updates"], 3)
        self.detector.stop_monitor(other)
        self.assertFalse(self.detector.has_active_monitors())

    def test_wrong_game_invalid_clock_and_stale_capture(self):
        self.feed(frame(), 2, 212)
        self.feed(frame((WEST, 22)), 2.1, 213)
        self.feed(frame((WEST, 15)), 2.2, 213, "old")
        self.feed(frame(), 2.3, None)
        self.feed(frame((WEST, 22)), 2.4, 213)
        self.feed(frame((WEST, 15)), 2.5, 214)
        self.clock.return_value = 3
        with patch.multiple(state, latest_screenshot=frame(), screenshot_captured_at=2.5):
            self.detector._process_once()
        events = self.tracker.drain_observations(self.key)
        self.assertFalse(appearances(events))
        self.assertEqual(sum(e.kind == PingKind.INTERRUPTED for e in events), 2)
        self.assertIn("213/missing_frame", self.tracker.diagnostics(212, 214))

    def test_new_session_ignores_late_callback_and_stop(self):
        (old_consumer, _), = self.detector._diamond_consumers.values()
        self.feed(frame(), 2, 212)
        self.tracker.reset()
        self.tracker.reset()
        new = self.tracker.start_continuous_monitor("match")
        self.assertNotEqual(self.key, new)
        old_consumer(self.detector._analyzer.analyze_diamonds(frame()), 2.1, 213, "match")
        self.tracker.stop_monitor(self.key)
        self.feed(frame(), 2.2, 214)
        self.assertFalse(self.tracker.drain_observations(self.key))
        event, = self.tracker.drain_observations(new)
        self.assertEqual(event.session_id, new)
        self.tracker.shutdown()
        self.tracker.shutdown()
        self.assertFalse(self.detector.has_active_monitors())

    def test_queue_loss_is_explicit(self):
        tracker = MinimapPingTracker(self.detector, capacity=2)
        self.addCleanup(tracker.shutdown)
        key = tracker.start_continuous_monitor("match")
        self.feed(frame(), 2, 212)
        for i, r in enumerate((22, 15), 1):
            self.feed(frame((WEST, r), (SOUTH, r), (SE, r)), 2 + i / 10, 213)
        events = tracker.drain_observations(key)
        self.assertLessEqual(len(events), 2)
        self.assertEqual(events[-1].kind, PingKind.INTERRUPTED)

    def test_queued_moves_coalesce_and_preserve_first_center(self):
        self.feed(frame(), 2, 212)
        for i, (x, r) in enumerate(((144, 22), (144, 15), (146, 15), (150, 16)), 1):
            self.feed(frame(((x, 230), r)), 2 + i / 10, 213)
        events = self.tracker.drain_observations(self.key)
        self.assertEqual([e.kind for e in events], [PingKind.EMPTY, PingKind.APPEARED, PingKind.MOVED])
        self.assertEqual(events[-1].first_center_px, SOUTH)
        self.assertEqual(events[-1].center_px, (150, 230))
