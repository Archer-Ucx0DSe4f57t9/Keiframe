"""虚空撕裂首波判定，使用真实红点检测器和可控的头像框评分。"""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.map_handlers import map_variant_auto_resolver as variants


LEFT, RIGHT = variants.VOID_MAPS


class VoidThrashingTests(unittest.TestCase):
    def setUp(self):
        self.dots = MinimapRedDotDetector()
        self.combo = Mock()
        self.combo.currentText.return_value = LEFT
        self.combo.findText.side_effect = variants.VOID_MAPS.index
        self.combo.setCurrentIndex.side_effect = self.select
        self.window = SimpleNamespace(combo_box=self.combo)
        self.resolver = variants.MapVariantAutoResolver(self.window)
        self.resolver._show_variant_message = Mock()
        self.portrait = self.resolver.portrait
        self.portrait.detector = Mock()
        self.frame = 0
        for context in (
            patch.object(variants, "red_dot_detector", self.dots),
            patch.object(self.dots, "start_worker"),
            patch.object(self.portrait, "start"),
            patch.object(variants.game_state_service.state, "app_closing", False),
            patch("time.perf_counter", return_value=0.0),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.addCleanup(self.resolver.shutdown)

    def select(self, index):
        self.assertTrue(self.window.auto_map_variant_switching)
        previous = self.combo.currentText()
        self.combo.currentText.return_value = variants.VOID_MAPS[index]
        self.resolver.map_changed(previous, self.combo.currentText())

    def tick(self, second):
        return self.resolver.update(second, True)

    def ping(self, second, x):
        for radius in (21, 15):
            image = np.zeros((259, 264, 3), np.uint8)
            points = np.array([(x, 121 - radius), (x + radius, 121),
                               (x, 121 + radius), (x - radius, 121)], np.int32)
            cv2.polylines(image, [points], True, (0, 0, 255), 2)
            cv2.circle(image, (x, 121), 3, (0, 0, 255), -1)
            self.frame += 1
            self.dots._process_minimap(image, self.frame / 8, self.frame, second)

    def dialogue(self, *seconds, status="active"):
        self.portrait.detector.detect_frame.return_value = dict(status=status, score=.9)
        for second in seconds:
            for _ in range(2):
                self.frame += 1
                self.portrait.process_frame(None, self.frame / 8, second)

    def assert_stopped(self):
        self.assertFalse(self.resolver.monitor_ids)
        self.assertFalse(self.dots.has_active_monitors())
        self.assertEqual(self.portrait.snapshot(), ((), None))

    def test_left_at_start_locks_even_when_already_selected(self):
        self.tick(178)
        self.ping(180, 172)
        self.dialogue(180)
        self.assertFalse(self.tick(181))
        self.assert_stopped()
        self.tick(240)
        self.tick(251)
        self.combo.setCurrentIndex.assert_not_called()
        self.resolver._show_variant_message.assert_called_once_with("首波红点和头像框匹配虚空撕裂-左")

    def test_no_left_evidence_waits_for_right_and_switches_once(self):
        self.tick(178)
        self.ping(179, 172)
        self.ping(184, 60)
        self.ping(191, 172)
        self.assertFalse(self.tick(191))
        self.tick(237)
        self.assert_stopped()
        self.resolver._show_variant_message.assert_not_called()
        self.tick(238)
        self.ping(240, 60)
        self.dialogue(241)
        self.assertTrue(self.tick(242))
        self.assertFalse(self.window.auto_map_variant_switching)
        self.assertEqual(self.combo.currentText(), RIGHT)
        self.tick(251)
        self.combo.setCurrentIndex.assert_called_once_with(1)
        self.assert_stopped()

    def test_end_seconds_inclusive_and_dot_only_fallback(self):
        for initial, end, x in ((RIGHT, 190, 172), (LEFT, 250, 60)):
            with self.subTest(end=end):
                self.resolver.reset()
                self.combo.currentText.return_value = initial
                self.tick(end - 1)
                self.ping(end, x)
                self.assertFalse(self.tick(end))
                self.assertTrue(self.tick(end + 1))
                self.assertNotEqual(self.combo.currentText(), initial)
                self.assert_stopped()

    def test_skipped_ticks_and_unavailable_portrait(self):
        self.tick(185)
        self.dialogue(185, 186)
        self.tick(243)
        self.assertEqual(self.portrait.snapshot(), ((), None))
        self.dialogue(243, status="unsupported_geometry")
        self.ping(244, 60)
        self.assertTrue(self.tick(245))
        self.assertEqual(self.combo.currentText(), RIGHT)

    def test_portrait_alone_requires_fresh_consecutive_seconds(self):
        for seconds, expected in (((238, 239, 240, 241, 242), False), ((240, 242, 243), False),
                                  ((240, 241), False), ((248, 249, 250), True)):
            with self.subTest(seconds=seconds):
                self.resolver.reset()
                self.tick(238)
                self.dialogue(*seconds)
                self.assertFalse(self.tick(250))
                self.assertEqual(self.tick(251), expected)
                self.assert_stopped()

    def test_no_evidence_retains_map_and_reports_once(self):
        self.tick(180)
        self.tick(191)
        self.tick(240)
        self.ping(245, 172)
        self.ping(251, 60)
        self.tick(251)
        self.tick(252)
        self.combo.setCurrentIndex.assert_not_called()
        self.resolver._show_variant_message.assert_called_once()
        self.assertIn("证据不足", self.resolver._show_variant_message.call_args.args[0])
        self.assert_stopped()

    def test_manual_override_reset_map_change_and_shutdown(self):
        self.tick(180)
        self.ping(181, 172)
        self.resolver.manual_map_activated(RIGHT)
        self.tick(240)
        self.assertTrue(self.resolver.disabled_by_manual)
        self.assert_stopped()
        self.resolver.reset()
        self.tick(240)
        self.dialogue(240)
        self.resolver.map_changed(LEFT, variants.TEMPLE_MAPS[0])
        self.assert_stopped()
        self.combo.currentText.return_value = variants.TEMPLE_MAPS[0]
        self.tick(188)
        self.assertEqual((self.portrait.start_second, self.portrait.end_second), (188, 199))
        self.resolver.map_changed(variants.TEMPLE_MAPS[0], LEFT)
        self.combo.currentText.return_value = LEFT
        self.tick(180)
        self.assertTrue(self.dots.has_active_monitors())
        self.resolver.shutdown()
        self.tick(240)
        self.assert_stopped()
