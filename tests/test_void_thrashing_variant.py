"""虚空撕裂首波判定，使用真实红点检测器和可控的头像框评分。"""

from bisect import bisect_right
from contextlib import closing
import os
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QComboBox, QTableWidget
from src.game_readers.dialogue_portrait_detector import DialoguePortraitDetector
from src.game_readers.minimap_red_dot_detector import MinimapRedDotDetector
from src.game_time_handler import update_game_time
from src.map_handlers.map_loader import handle_map_selection
from src.map_handlers import map_variant_auto_resolver as variants


MAP_A, MAP_B = "虚空撕裂-A", "虚空撕裂-B"
REPLAY = os.environ.get("SC2_VOID_RIGHT_REPLAY")


class VoidThrashingTests(unittest.TestCase):
    def setUp(self):
        self.dots = MinimapRedDotDetector()
        self.combo = Mock()
        self.combo.currentText.return_value = MAP_A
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

    def ping(self, second, x, y=121):
        for radius in (21, 15):
            image = np.zeros((259, 264, 3), np.uint8)
            points = np.array([(x, y - radius), (x + radius, y),
                               (x, y + radius), (x - radius, y)], np.int32)
            cv2.polylines(image, [points], True, (0, 0, 255), 2)
            cv2.circle(image, (x, y), 3, (0, 0, 255), -1)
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

    def empty_window(self, skip=None, copies=3, duplicate=False, blackout=False, gap=None,
                     home_fight=False):
        image = np.zeros((259, 264, 3), np.uint8)
        if not blackout:
            # 模拟有可见基地、出点仍在战争迷雾中的小地图。
            image[190:230, 25:70] = (90, 160, 70)
        if home_fight:
            for center in ((52, 159), (79, 188)):
                cv2.circle(image, center, 3, (0, 0, 255), -1)
        for second in range(180, 191):
            if second == gap:
                self.frame += 10
            if second == skip:
                continue
            for index in range(copies):
                if not duplicate or not index:
                    self.frame += 1
                self.dots._process_minimap(image, self.frame / 8, self.frame, second)

    def test_clear_window_switches_before_countdown_and_locks(self):
        self.tick(178)
        self.frame = 16  # 预热等待不能算成窗口内断帧。
        self.empty_window()
        self.assertFalse(self.tick(190))
        self.assertTrue(self.tick(191))
        self.assertEqual(self.combo.currentText(), MAP_B)
        self.assert_stopped()
        self.tick(240)
        self.assert_stopped()
        self.combo.setCurrentIndex.assert_called_once_with(1)
        self.assertIn("未见首波红点", self.resolver._show_variant_message.call_args.args[0])

    def test_incomplete_windows_never_infer_b(self):
        for params in (dict(skip=185), dict(gap=187), dict(copies=1),
                       dict(duplicate=True), dict(blackout=True)):
            with self.subTest(params=params):
                self.resolver.reset()
                self.tick(178)
                self.empty_window(**params)
                self.assertFalse(self.tick(191))
                self.assertEqual(self.combo.currentText(), MAP_A)
                self.tick(238)
                self.assertTrue(self.dots.has_active_monitors())

    def test_left_home_fight_does_not_block_b_inference(self):
        self.tick(178)
        # 左侧红点外圈跨过分界，核心仍在左边。
        self.ping(180, 116)
        self.empty_window(home_fight=True)
        key = self.resolver.monitor_ids[variants.VOID_RULES[0].rule_id]
        result = self.dots.get_result(key)
        self.assertFalse(result["detections"])
        self.assertEqual(result["suspect_frames"], 0)
        self.assertTrue(self.tick(191))
        self.assertEqual(self.combo.currentText(), MAP_B)

    def test_first_wave_covers_right_side_above_and_below_old_box(self):
        for x, y in ((136, 42), (150, 214)):
            with self.subTest(x=x, y=y):
                self.resolver.reset()
                self.combo.currentText.return_value = MAP_B
                self.tick(178)
                self.ping(184, x, y)
                self.assertTrue(self.tick(191))
                self.assertEqual(self.combo.currentText(), MAP_A)

    def test_suspicious_frames_and_dialogue_prevent_negative_inference(self):
        for conflict in ("partial", "portrait"):
            with self.subTest(conflict=conflict):
                self.resolver.reset()
                self.tick(178)
                if conflict == "partial":
                    image = np.zeros((259, 264, 3), np.uint8)
                    cv2.circle(image, (136, 42), 3, (0, 0, 255), -1)
                    self.frame += 1
                    self.dots._process_minimap(image, self.frame / 8, self.frame, 180)
                else:
                    self.dialogue(182, 183, 184)
                self.empty_window()
                self.assertFalse(self.tick(191))
                self.assertEqual(self.combo.currentText(), MAP_A)
                self.tick(238)
                self.assertTrue(self.dots.has_active_monitors())

    def test_a_wave_at_last_second_overrides_clear_frames(self):
        self.combo.currentText.return_value = MAP_B
        self.tick(178)
        self.empty_window()
        self.ping(190, 200)
        self.assertTrue(self.tick(191))
        self.assertEqual(self.combo.currentText(), MAP_A)
        self.assert_stopped()

    def test_clear_frames_do_not_survive_manual_selection_or_reset(self):
        self.tick(178)
        self.empty_window()
        self.resolver.manual_map_activated(MAP_A)
        self.assertFalse(self.tick(191))
        self.assert_stopped()
        self.resolver.reset()
        self.tick(178)
        self.assertFalse(self.tick(191))
        self.combo.setCurrentIndex.assert_not_called()

    def test_failed_early_selection_keeps_late_fallback(self):
        self.tick(178)
        self.empty_window()
        with patch.object(self.combo, "findText", return_value=-1):
            self.assertFalse(self.tick(191))
        self.resolver._show_variant_message.assert_not_called()
        self.tick(238)
        self.ping(246, 150, 24)
        self.assertTrue(self.tick(251))
        self.assertEqual(self.combo.currentText(), MAP_B)

    def test_stale_clock_and_duplicate_screens_do_not_count(self):
        self.tick(178)
        screen = np.zeros((1080, 1920, 3), np.uint8)
        screen[1000:1040, 50:100] = (90, 160, 70)
        state = variants.game_state_service.state
        with (patch.multiple(state, latest_screenshot=screen, screenshot_game_second=180,
                             screenshot_captured_at=1.0), patch("time.perf_counter", return_value=1.5)):
            self.dots._process_once()  # 过期
            state.screenshot_captured_at = 1.3
            state.screenshot_game_second = None
            self.dots._process_once()  # 时钟失效
            state.screenshot_captured_at = 1.4
            state.screenshot_game_second = 180
            self.dots._process_once()
            self.dots._process_once()
        key = self.resolver.monitor_ids[variants.VOID_RULES[0].rule_id]
        self.assertEqual(self.dots.get_result(key)["clear_frames"], {180: 1})
        self.assertFalse(self.tick(191))

    @patch("src.config.MAP_ALERT_SECONDS", 30)
    def test_dispatches_b_first_wave_from_three_thirty(self):
        self.app = QApplication.instance() or QApplication([])
        window = self.window
        window.logger, window.time_label = Mock(), Mock()
        window.table_area = QTableWidget()
        window.combo_box = QComboBox()
        window.combo_box.addItems(variants.VOID_MAPS)
        window.toast_manager = Mock()
        window.toast_manager.has_alert.return_value = False
        window.countdown_label, window.map_version_group = Mock(), Mock()
        window.version_buttons = [Mock(), Mock()]
        window.malwarfare_handler = None
        window.manual_map_selection = False
        window.sender = Mock(return_value=None)
        window._last_dispatch_game_second = None
        window.game_state = variants.game_state_service.state
        window.map_variant_auto_resolver = self.resolver
        window.combo_box.currentTextChanged.connect(lambda name: handle_map_selection(window, name))
        with (closing(sqlite3.connect("file:resources/db/maps.db?mode=ro", uri=True)) as conn,
              patch.multiple(window.game_state, current_selected_map=None, game_time=178,
                             is_in_game=True, active_mutators=[], enemy_composition=None)):
            conn.row_factory = sqlite3.Row
            window.maps_db = conn
            handle_map_selection(window, MAP_A)
            window.version_buttons[0].setText.assert_called_once_with("A")
            window.version_buttons[1].setText.assert_called_once_with("B")
            update_game_time(window)
            window.toast_manager.reset_mock()
            self.empty_window()
            for second in (191, 209, 210, 210):
                window.game_state.game_time = second
                update_game_time(window)
                self.assertEqual(window.game_state.current_selected_map, MAP_B)
            window.logger.error.assert_not_called()
        alert = window.toast_manager.show_map_countdown_alert
        alert.assert_called_once()
        args = alert.call_args.args
        self.assertEqual(args[1], 30)
        self.assertIn("4:00\t左\tT1", args[2])

    @unittest.skipUnless(REPLAY, "需要 B 分支实战录像")
    def test_b_recording_early_and_late_paths(self):
        # SC2_20261228_211257，8 fps。按工具时钟标注各游戏秒的首帧（从 0 开始）。
        early = (29, 32, 37, 44, 50, 55, 60, 66, 73, 79, 84, 91)
        late = (369, 375, 380, 387, 393, 396, 404, 409, 415, 419, 425, 432)
        capture = cv2.VideoCapture(REPLAY)
        try:
            self.assertTrue(capture.isOpened())
            self.assertEqual(capture.get(cv2.CAP_PROP_FPS), 8)
            for start, markers in ((180, early), (240, late)):
                capture.set(cv2.CAP_PROP_POS_FRAMES, markers[0])
                frames = []
                self.portrait.detector = DialoguePortraitDetector()
                self.portrait.reset()
                self.portrait.start_window(start - 2, start + 10)
                for index in range(markers[0], markers[-1]):
                    ok, image = capture.read()
                    self.assertTrue(ok)
                    scaled = cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_AREA)
                    second = start + bisect_right(markers, index) - 1
                    self.portrait.process_frame(scaled, index / 8, second)
                    frames.append((scaled[807:1066, 27:291].copy(), index / 8, index, second))
                samples, unavailable = self.portrait.snapshot()
                self.assertIsNone(unavailable)
                run = variants.void_portrait_run(samples, start, start + 10)
                self.assertEqual(run >= variants.MIN_PRESENT_SECONDS, start == 240)
                # 单独验证无头像时的两条红点路径，避免头像掩盖区域漏检。
                for stride, phase in ((1, 0), (2, 0), (2, 1)):
                    with self.subTest(start=start, stride=stride, phase=phase):
                        self.resolver.reset()
                        self.combo.currentText.return_value = MAP_A
                        self.tick(start - 2)
                        for args in frames[phase::stride]:
                            self.dots._process_minimap(*args)
                        if start == 240 and stride == 1:
                            key = self.resolver.monitor_ids[variants.VOID_RULES[1].rule_id]
                            dot, = self.dots.get_result(key)["detections"]
                            self.assertEqual((dot["first_seen"], dot["confirmed_at"]), (405 / 8, 406 / 8))
                        self.assertTrue(self.tick(start + 11))
                        self.assertEqual(self.combo.currentText(), MAP_B)
                        self.assert_stopped()
        finally:
            capture.release()

    def test_a_at_start_locks_even_when_already_selected(self):
        self.tick(178)
        self.ping(180, 172)
        self.dialogue(180)
        self.assertFalse(self.tick(181))
        self.assert_stopped()
        self.tick(240)
        self.tick(251)
        self.combo.setCurrentIndex.assert_not_called()
        self.resolver._show_variant_message.assert_called_once_with("首波红点和头像框匹配虚空撕裂-A")

    def test_no_a_evidence_waits_for_b_and_switches_once(self):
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
        self.assertEqual(self.combo.currentText(), MAP_B)
        self.tick(251)
        self.combo.setCurrentIndex.assert_called_once_with(1)
        self.assert_stopped()

    def test_end_seconds_inclusive_and_dot_only_fallback(self):
        for initial, end, x in ((MAP_B, 190, 172), (MAP_A, 250, 60)):
            with self.subTest(end=end):
                self.resolver.reset()
                self.combo.currentText.return_value = initial
                self.tick(end - 1)
                self.ping(end, x)
                self.assertFalse(self.tick(end))
                self.assertTrue(self.tick(end + 1))
                self.assertNotEqual(self.combo.currentText(), initial)
                self.assert_stopped()

    def test_b_top_spawn_without_portrait_and_gap_between_regions(self):
        self.tick(238)
        self.ping(243, 115, 75)
        self.ping(246, 150, 24)
        key = self.resolver.monitor_ids[variants.VOID_RULES[1].rule_id]
        dot, = self.dots.get_result(key)["detections"]
        self.assertEqual(dot["first_game_second"], 246)
        self.assertTrue(self.tick(251))
        self.assertEqual(self.combo.currentText(), MAP_B)
        self.assert_stopped()

    def test_skipped_ticks_and_unavailable_portrait(self):
        self.tick(185)
        self.dialogue(185, 186)
        self.tick(243)
        self.assertEqual(self.portrait.snapshot(), ((), None))
        self.dialogue(243, status="unsupported_geometry")
        self.ping(244, 60)
        self.assertTrue(self.tick(245))
        self.assertEqual(self.combo.currentText(), MAP_B)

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
        self.resolver.manual_map_activated(MAP_B)
        self.tick(240)
        self.assertTrue(self.resolver.disabled_by_manual)
        self.assert_stopped()
        self.resolver.reset()
        self.tick(240)
        self.dialogue(240)
        self.resolver.map_changed(MAP_A, variants.TEMPLE_MAPS[0])
        self.assert_stopped()
        self.combo.currentText.return_value = variants.TEMPLE_MAPS[0]
        self.tick(188)
        self.assertEqual((self.portrait.start_second, self.portrait.end_second), (188, 199))
        self.resolver.map_changed(variants.TEMPLE_MAPS[0], MAP_A)
        self.combo.currentText.return_value = MAP_A
        self.tick(180)
        self.assertTrue(self.dots.has_active_monitors())
        self.resolver.shutdown()
        self.tick(240)
        self.assert_stopped()
