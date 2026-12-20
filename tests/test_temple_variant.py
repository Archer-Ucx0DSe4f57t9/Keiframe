"""Temple decisions and optional end-to-end replay of labelled minimap captures."""

from bisect import bisect_right
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.map_handlers import map_variant_auto_resolver as variants
from src.recognition_controller import RecognitionController


class TempleVariantTests(unittest.TestCase):
    def setUp(self):
        self.detector = MinimapRedDotDetector()
        self.resolver = variants.MapVariantAutoResolver()
        self.resolver._show_variant_message = Mock()
        self.resolver._get_current_map_name = Mock(return_value=variants.TEMPLE_MAPS[1])
        self.resolver._switch_map = Mock(return_value=True)
        for context in (
            patch.object(variants, "red_dot_detector", self.detector),
            patch.object(self.detector, "start_worker"),
            patch.object(variants.PortraitMonitor, "start"),
            patch.multiple(variants.game_state_service.state, enemy_race=None, is_in_game=True),
            patch("time.perf_counter", return_value=0.0),
        ):
            context.start()
            self.addCleanup(context.stop)

    def publish(self, low, high, start=190, empty_seconds=()):
        self.resolver.update(190, True)
        dot = dict(first_game_second=high, previous_empty_second=low,
                   coverage_start_second=start, confirmed_game_second=high + 1,
                   prior_empty_seconds=empty_seconds)
        with patch.object(self.detector, "get_result", return_value={"detections": [dot]}):
            self.resolver.update(206, True)  # late GUI callback still uses capture time

    def test_timing_bands(self):
        for low, high, branch in ((193, 194, "B"), (194, 198, "B"), (200, 204, "A"), (198, 199, None),
                                  (199, 200, None), (193, 195, None), (203, 205, None)):
            with self.subTest(low=low, high=high):
                self.assertEqual(variants.classify_temple_onset(low, high), branch)

    def test_pending_prompt_once_then_review_once(self):
        for race, expected in (("Protoss", "A"), ("Terran", "B"), ("Zerg", "B")):
            with self.subTest(race=race):
                self.resolver.reset()
                self.resolver._show_variant_message.reset_mock()
                self.resolver._switch_map.reset_mock()
                variants.game_state_service.state.enemy_race = None
                self.publish(199, 199)
                self.resolver.update(230, True)
                self.resolver.map_changed(variants.TEMPLE_MAPS[1], variants.TEMPLE_MAPS[1])
                self.resolver._show_variant_message.assert_called_once()
                self.resolver._switch_map.assert_not_called()
                variants.game_state_service.state.enemy_race = race
                self.assertTrue(self.resolver.review_temple_race())
                self.assertFalse(self.resolver.review_temple_race())
                self.resolver._switch_map.assert_called_once_with("往日神庙-" + expected)

    def test_early_race_and_inconclusive_interval(self):
        variants.game_state_service.state.enemy_race = "Protoss"
        self.publish(199, 200)
        self.resolver._switch_map.assert_called_once_with("往日神庙-A")
        self.resolver.reset()
        self.resolver._switch_map.reset_mock()
        self.publish(198, 200)
        self.resolver._switch_map.assert_not_called()

    def test_race_callback_cannot_reload_old_map_after_switch(self):
        self.publish(199, 199)
        window = SimpleNamespace(combo_box=Mock(), map_variant_auto_resolver=self.resolver,
                                 mutator_manager=None, logger=Mock())
        window.combo_box.currentText.return_value = variants.TEMPLE_MAPS[1]
        loader = Mock()
        RecognitionController(window, map_loader_module=loader).handle_mutator_and_enemy_race_recognition_update(
            {"race": "Protoss"}
        )
        self.resolver._switch_map.assert_called_once_with(variants.TEMPLE_MAPS[0])
        loader.handle_map_selection.assert_not_called()

    def test_missing_coverage_or_onset_keeps_current_map(self):
        for low, start in ((200, 199), (None, 190)):
            self.resolver.reset()
            self.publish(low, 200, start)
            self.resolver._switch_map.assert_not_called()
            self.assertIsNone(self.resolver._temple_pending)

    def test_clock_stall_or_sampling_gap_breaks_coverage(self):
        for stalled_second, resume_time in ((None, 1.5), (194, 3.5)):
            self.resolver.reset()
            self.resolver.update(190, True)
            monitor, = self.detector._monitors.values()
            for i, (ts, sec) in enumerate(((1, 194), (1.25, stalled_second), (resume_time, 200))):
                self.detector._update_monitors_with_candidates([], ts, i, sec)
            self.assertEqual(monitor.coverage_start, 200)
            self.detector._update_monitors_with_candidates([], resume_time + 0.1, 4, 206)
            self.assertEqual(monitor.last_second, 200)
            self.resolver.update(206, True)
            self.resolver._switch_map.assert_not_called()

    def test_pending_review_cancelled_on_lifecycle_changes(self):
        for cancel in (lambda: self.resolver.manual_map_activated(variants.TEMPLE_MAPS[0]),
                       lambda: self.resolver.map_changed(variants.TEMPLE_MAPS[1], "虚空撕裂-左"),
                       lambda: self.resolver.update(200, False), self.resolver.reset,
                       self.resolver.shutdown):
            self.resolver.reset()
            variants.game_state_service.state.enemy_race = None
            self.publish(199, 199)
            cancel()
            variants.game_state_service.state.enemy_race = "Protoss"
            self.assertFalse(self.resolver.review_temple_race())
            self.resolver._switch_map.assert_not_called()

    def test_after_gap_requires_observed_empty_b_band_and_bounded_onset(self):
        for empty, low, expected in ((range(194, 199), 201, True), (range(195, 199), 201, False),
                                     (range(194, 199), None, False)):
            self.resolver.reset()
            self.resolver._switch_map.reset_mock()
            self.publish(low, 202, start=200, empty_seconds=empty)
            self.assertEqual(self.resolver._switch_map.called, expected)

    def test_fresh_api_samples_survive_a_skipped_second(self):
        image = np.zeros((259, 264, 3), np.uint8)
        self.resolver.update(190, True)
        monitor, = self.detector._monitors.values()
        for i, sec in enumerate((194, 195, None, 197)):
            self.detector._process_minimap(image, i * 0.125, i, sec)
        self.assertEqual((monitor.coverage_start, monitor.last_empty_second), (194, 197))
        self.assertEqual(monitor.frame_updates, 3)

    def test_real_capture_gap_after_b_window_preserves_only_prior_observations(self):
        self.resolver.update(190, True)
        moment = 1.0
        blank = np.zeros((259, 264, 3), np.uint8)
        for second in range(194, 199):
            self.detector._process_minimap(blank, moment, second, second)
            moment += 0.6
        moment += 1.5
        self.detector._process_minimap(blank, moment, 201, 201)
        for index, radius in enumerate((20, 13), 1):
            image = blank.copy()
            corners = np.array([(47, 211-radius), (47+radius, 211),
                                (47, 211+radius), (47-radius, 211)], np.int32)
            cv2.polylines(image, [corners], True, (0, 0, 255), 2)
            cv2.circle(image, (47, 211), 3, (0, 0, 255), -1)
            self.detector._process_minimap(image, moment + index * 0.125, 201 + index, 202)
        self.resolver.update(203, True)
        self.resolver._switch_map.assert_called_once_with(variants.TEMPLE_MAPS[0])

    @unittest.skipUnless(os.environ.get("SC2_TEMPLE_RECORDINGS"), "set SC2_TEMPLE_RECORDINGS to replay MP4s")
    def test_recordings_at_all_sampling_phases(self):
        # Frame indices read from the HUD for each integer game second, 3:10..3:26.
        cases = (
            ("1920templeA", "A", None, (27,33,39,44,50,56,62,68,73,79,85,91,96,102,108,114,119)),
            ("1920templeAP", "A", "Protoss", (29,34,40,46,52,57,63,69,75,81,86,92,98,104,110,115,121)),
            ("2560templeA", "A", None, (29,35,41,46,52,58,64,69,75,81,86,92,99,104,110,116,122)),
            ("2560templeA2", "A", None, (30,36,41,47,53,59,65,70,77,83,88,94,100,106,111,117,123)),
            ("2560templeAP_zeratul", "A", "Protoss", (31,36,42,48,54,60,65,71,77,83,88,94,100,106,112,117,123)),
            ("3840TempleA", "A", None, (28,33,38,44,50,56,62,67,73,79,85,90,96,102,108,113,120)),
            ("3840TempleAP", "A", "Protoss", (30,35,41,47,52,58,64,70,75,81,87,93,98,104,109,115,121)),
            ("3840templeB", "B", None, (29,35,41,46,52,58,64,70,75,81,87,92,98,104,110,116,122)),
            ("TempleABilllzardT", "A", "Terran", (29,35,41,47,52,58,64,70,75,81,87,93,99,104,110,116,122)),
            ("TempleABlizzardProtoss", "A", "Protoss", (26,32,37,43,49,54,60,66,71,77,83,89,94,100,106,112,117)),
            ("TempleBBlizzardProtoss", "B", "Protoss", (26,32,38,43,49,55,61,66,72,78,84,89,95,101,106,112,118)),
            ("TempleBBlizzardZerg", "B", "Zerg", (27,33,39,44,51,57,62,68,73,79,85,91,97,102,108,114,119)),
        )
        pulses = {"TempleABilllzardT": (104, 105), "TempleABlizzardProtoss": (87, 90),
                  "TempleBBlizzardProtoss": (59, 62), "TempleBBlizzardZerg": (77, 80)}
        for name, branch, race, starts in cases:
            onset, contraction = pulses.get(name, (-1, -1))
            capture = cv2.VideoCapture(str(Path(os.environ["SC2_TEMPLE_RECORDINGS"]) / (name + ".mp4")))
            frames = []
            full_map = self.detector.start_monitor(60, region_mode="center_in")
            try:
                self.assertEqual(capture.get(cv2.CAP_PROP_FPS), 8)
                for i in range(starts[-1] + 1):
                    ok, image = capture.read()
                    self.assertTrue(ok, name)
                    canonical = cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_AREA)
                    if i <= contraction:
                        minimap = canonical[807:1066, 27:291]
                        self.detector._process_minimap(minimap, i / 8, i, None)
                        result = self.detector.get_result(full_map)
                        self.assertEqual(result["count"], int(i == contraction), (name, i))
                        if i == contraction:
                            dot, = result["detections"]
                            self.assertEqual(dot["first_seen"], onset / 8)
                            self.assertEqual(dot["confirmed_by"], "bright_contraction")
                    # Include two pre-roll seconds at the observed ~6 frames/game second.
                    if i >= starts[0] - 12:
                        second = 187 + bisect_right((starts[0]-12, starts[0]-6, *starts), i)
                        frames.append((second, canonical))
            finally:
                capture.release()
                self.detector.stop_monitor(full_map)
            for stride in (1, 2, 4):
                for phase in range(stride):
                    for clock in ("aligned", "skipped", "poll_delay"):
                        with self.subTest(name=name, stride=stride, phase=phase, clock=clock):
                            self.replay(frames, stride, phase, clock, branch, race)

    def replay(self, frames, stride, phase, clock, branch, race):
        # Exercise the production shared-frame reader and map switch, starting from B.
        combo = Mock()
        combo.currentText.return_value = variants.TEMPLE_MAPS[1]
        combo.findText.side_effect = variants.TEMPLE_MAPS.index

        def select(index):
            combo.currentText.return_value = variants.TEMPLE_MAPS[index]

        combo.setCurrentIndex.side_effect = select
        resolver = variants.MapVariantAutoResolver(SimpleNamespace(combo_box=combo))
        resolver._show_variant_message = Mock()
        state = variants.game_state_service.state
        base = self.detector._last_processed_screenshot_ts + 2
        with (patch.object(resolver, "_resolve_temple_evidence", wraps=resolver._resolve_temple_evidence) as resolve,
              patch.multiple(state, latest_screenshot=None, screenshot_game_second=None,
                             screenshot_captured_at=base, enemy_race=None),
              patch("time.perf_counter") as now):
            previous = None
            for index, (second, frame) in enumerate(frames):
                now.return_value = base + index / 8
                api = frames[max(0, index - 2)][0] if clock == "poll_delay" else second
                if clock != "aligned" and api == 196:
                    api = 195
                if api != previous:
                    resolver.update(api, True)
                    previous = api
                if index % stride == phase:
                    state.latest_screenshot = frame
                    state.screenshot_captured_at = now.return_value
                    state.screenshot_game_second = api
                    if api <= 199 and not resolver.resolved_rule_ids:
                        resolver.portrait._process_once()
                    self.detector._process_once()
            resolver.update(207, True)
            self.assertIsNone(resolver._temple_pending)
            resolve.assert_called_once()
            dot, _, portrait = resolve.call_args.args[1]
            self.assertEqual((portrait.branch, portrait.grade), (branch, "strong"), portrait)
            self.assertTrue(dot, "Missing red dot")
            low, high = dot["previous_empty_second"], dot["first_game_second"]
            if low <= 199 <= high:
                if race:
                    self.assertEqual(variants.classify_temple_onset(low, high, race), branch)
            else:
                self.assertEqual(variants.classify_temple_onset(low, high), branch)
        self.assertEqual(combo.currentText(), "往日神庙-" + branch)
        self.assertEqual(combo.setCurrentIndex.call_count, int(branch == "A"))
        self.assertIn("匹配庙 " + branch, resolver._show_variant_message.call_args.args[0])
