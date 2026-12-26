import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QMainWindow

from src import config
from src.event_managers_and_notifiers.enemy_composition_notifier import (
    EnemyCompositionNotifier,
)


class EnemyCompositionNotifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_language = config.current_game_language
        self.notifier = EnemyCompositionNotifier(
            geometry_provider=lambda: (100, 200, 1920, 1080),
            single_shot=lambda delay, callback: QTimer.singleShot(delay, callback),
        )

    def tearDown(self):
        self.notifier.shutdown()
        config.current_game_language = self.previous_language
        QApplication.processEvents()

    def test_english_message_is_white_silent_and_auto_hides(self):
        config.current_game_language = "en"
        with patch(
            "src.event_managers_and_notifiers.enemy_composition_notifier.QTimer.singleShot"
        ) as single_shot, patch(
            "src.presentation_modules.message_presenter.shared_sound_manager.play"
        ) as play:
            self.assertTrue(self.notifier.show("Dominion Battlegroup"))

            self.assertEqual(
                self.notifier.message_presenter.text_label.text(),
                "Dominion Battlegroup",
            )
            self.assertEqual(
                self.notifier.message_presenter._last_color,
                "rgb(255,255,255)",
            )
            play.assert_not_called()
            single_shot.assert_called_once()
            self.assertEqual(
                single_shot.call_args.args[0],
                EnemyCompositionNotifier.DISPLAY_DURATION_MS,
            )
            self.assertTrue(self.notifier.message_presenter.isVisible())

            single_shot.call_args.args[1]()
            self.assertFalse(self.notifier.message_presenter.isVisible())

    def test_chinese_name_and_unknown_language_fallback(self):
        config.current_game_language = "zh"
        with patch(
            "src.event_managers_and_notifiers.enemy_composition_notifier.QTimer.singleShot"
        ):
            self.assertTrue(self.notifier.show("Dominion Battlegroup"))
            self.assertEqual(
                self.notifier.message_presenter.text_label.text(),
                "帝国战斗群",
            )

        self.notifier.reset()
        config.current_game_language = "unknown"
        with patch(
            "src.event_managers_and_notifiers.enemy_composition_notifier.QTimer.singleShot"
        ):
            self.assertTrue(self.notifier.show("Dominion Battlegroup"))
            self.assertEqual(
                self.notifier.message_presenter.text_label.text(),
                "Dominion Battlegroup",
            )

    def test_once_per_game_reset_and_old_timer_cannot_hide_new_message(self):
        config.current_game_language = "en"
        callbacks = []
        with patch(
            "src.event_managers_and_notifiers.enemy_composition_notifier.QTimer.singleShot",
            side_effect=lambda _duration, callback: callbacks.append(callback),
        ):
            self.assertTrue(self.notifier.show("Dominion Battlegroup"))
            self.assertFalse(self.notifier.show("Shadow Tech"))
            self.assertEqual(
                self.notifier.message_presenter.text_label.text(),
                "Dominion Battlegroup",
            )

            self.notifier.reset()
            self.assertFalse(self.notifier.message_presenter.isVisible())
            self.assertTrue(self.notifier.show("Shadow Tech"))

            callbacks[0]()
            self.assertTrue(self.notifier.message_presenter.isVisible())
            callbacks[1]()
            self.assertFalse(self.notifier.message_presenter.isVisible())

    def test_artifact_position_configuration_is_reused(self):
        config.current_game_language = "en"
        with patch(
            "src.event_managers_and_notifiers.enemy_composition_notifier.QTimer.singleShot"
        ):
            self.assertTrue(self.notifier.show("Dominion Battlegroup"))

        self.assertEqual(
            self.notifier.message_presenter.pos().x(),
            100 + config.ARTIFACT_ALERT_OFFSET_X,
        )
        self.assertEqual(
            self.notifier.message_presenter.pos().y(),
            200 + config.ARTIFACT_ALERT_OFFSET_Y,
        )
        self.assertEqual(
            self.notifier.message_presenter.height(),
            config.ARTIFACT_ALERT_HEIGHT,
        )

    def test_presenter_is_independent_from_timer_window_parent(self):
        parent = QMainWindow()
        notifier = EnemyCompositionNotifier(parent)
        try:
            self.assertIsNone(notifier.message_presenter.parentWidget())
        finally:
            notifier.shutdown()
            parent.deleteLater()


if __name__ == "__main__":
    unittest.main()
