import unittest
from unittest.mock import Mock, patch

from src.event_managers_and_notifiers import artifact_notifier as module


class ArtifactDisappearanceTests(unittest.TestCase):
    def setUp(self):
        for context in (
            patch.object(module, "MessagePresenter"),
            patch.object(module, "is_game_active", return_value=True),
            patch.multiple(module.config, ARTIFACT_ALERT_ENABLED=True,
                           ARTIFACT_READY_DETECTION_MODE="ready",
                           ARTIFACT_TIMED_TRIGGER_SECONDS=117,
                           ARTIFACT_TIMED_COUNTDOWN_ADVANCE_SECONDS=15),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.n = module.ArtifactNotifier()
        self.n._show_message = Mock()
        self.n._hide_message = Mock()
        self.n._get_current_sample_color = Mock(return_value=(42, 45, 80))
        self.n._has_hero_alive_icon = Mock(return_value=True)
        self.n._ready_region_hit_ratio = Mock()
        self.n._state = self.n.STATE_MONITORING

    def tick(self, second, score, alive=True):
        self.n._has_hero_alive_icon.return_value = alive
        self.n._ready_region_hit_ratio.return_value = score
        self.n.update_game_time(second)

    def test_first_anchor_and_subsequent_timed_alert(self):
        n = self.n
        self.tick(300, 1.6)
        self.tick(301, 1.7)  # 中心像素仍像空闲，区域仍就绪
        self.tick(302, -0.20)
        self.tick(302, -0.70)
        self.assertIsNone(n._idle_anchor_second)
        self.tick(303, -0.70)
        self.assertEqual(n._idle_anchor_second, 302)
        self.tick(404, -0.70)
        self.assertEqual(n._state, n.STATE_TIMED_COUNTDOWN)
        self.tick(419, -0.70)
        self.assertEqual(n._state, n.STATE_READY_DETECTED)
        n._hide_message.reset_mock()  # 独立提示窗切换倒计时与就绪文案时会先隐藏
        self.tick(420, -0.70)
        self.tick(421, 1.6)
        self.tick(422, 1.7)
        self.tick(423, -0.70)
        n._hide_message.assert_not_called()
        self.tick(424, -0.70)
        n._hide_message.assert_called_once()
        self.assertEqual(n._idle_anchor_second, 423)

    def test_interruptions_break_confirmation(self):
        self.tick(300, 1.6)
        for second, score, alive in [
            (301, -0.7, True), (302, -0.19, True),
            (303, -0.7, True), (304, None, True),
            (305, -0.7, True), (306, -0.7, False),
            (307, -0.7, True), (309, -0.7, True),
            (310, 1.6, True), (311, -0.7, True),
        ]:
            self.tick(second, score, alive)
            self.assertIsNone(self.n._idle_anchor_second)
        self.tick(312, -0.7)
        self.assertEqual(self.n._idle_anchor_second, 311)

    def test_image_cooldown_uses_first_idle_second(self):
        module.config.ARTIFACT_TIMED_TRIGGER_SECONDS = 100
        module.config.ARTIFACT_READY_DETECTION_MODE = "not_idle"
        self.n._get_current_sample_color.return_value = (0, 180, 90)
        self.tick(300, 1.6)
        self.tick(301, -0.7)
        self.assertEqual(self.n._state, self.n.STATE_READY_DETECTED)
        self.tick(302, -0.7)
        self.assertEqual(self.n._state, self.n.STATE_COOLDOWN)
        self.assertEqual(self.n._cooldown_start_time, 301)

    def test_recovery_waits_for_confirmed_disappearance(self):
        self.n.request_force_recovery()
        self.tick(300, 1.6)
        self.tick(301, -0.7)
        self.tick(302, 1.6)
        self.assertTrue(self.n._force_recovery_waiting_for_idle_first)
        self.tick(303, -0.7)
        self.tick(304, -0.7)
        self.tick(305, 1.6)
        self.assertEqual(self.n._state, self.n.STATE_READY_DETECTED)
        self.tick(306, -0.7)
        self.n.reset()
        self.assertIsNone(self.n._idle_candidate_second)
        self.assertEqual(self.n._state, self.n.STATE_VALIDATING)
