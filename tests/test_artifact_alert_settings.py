import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt5.QtWidgets import QApplication

from src import config
from src.event_managers_and_notifiers import artifact_notifier
from src.settings_window.setting_data_handler import SettingsHandler
from src.settings_window.settings_controller import SettingsController
from src.settings_window.settings_window import SettingsWindow


class ArtifactAlertSettingsTests(unittest.TestCase):
    def test_switch_default_and_persistence(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as root, patch(
            "src.settings_window.settings_window.get_project_root", return_value=root
        ), patch.object(SettingsHandler, "get_names_by_type", return_value=[]):
            handler = SettingsHandler(os.path.join(root, "settings.json"))
            self.assertTrue(handler.save_all({})[0])
            dialog = SettingsWindow()
            try:
                item = dialog.widgets["ARTIFACT_ALERT_ENABLED"]
                self.assertEqual(item["type"], "switch")
                self.assertTrue(item["widget"].isChecked())
                item["widget"].click()
                value = dialog.get_ui_values()["ARTIFACT_ALERT_ENABLED"]
                self.assertIs(value, False)
                self.assertTrue(handler.save_all({"ARTIFACT_ALERT_ENABLED": value})[0])
                self.assertIs(handler.load_config()["ARTIFACT_ALERT_ENABLED"], False)
            finally:
                dialog.close()

    @patch.object(config, "ARTIFACT_ALERT_ENABLED", True)
    @patch.object(artifact_notifier, "MessagePresenter")
    @patch.object(artifact_notifier, "is_game_active", return_value=True)
    def test_toggle_and_game_reset(self, game_active, presenter):
        notifier = artifact_notifier.ArtifactNotifier()
        notifier._get_current_sample_color = Mock(return_value=None)
        window = SimpleNamespace(artifact_notifier=notifier, logger=Mock())
        apply_settings = SettingsController(window).handle_settings_update
        notifier.set_manual_detection_enabled(True)
        apply_settings({"ARTIFACT_ALERT_ENABLED": True})
        self.assertTrue(notifier.is_activation_confirmed())

        presenter.return_value.hide.reset_mock()
        apply_settings({"ARTIFACT_ALERT_ENABLED": False})
        presenter.return_value.hide.assert_called_once()
        self.assertFalse(notifier.is_active())
        notifier.reset()
        notifier.set_manual_detection_enabled(True)
        notifier.request_force_recovery()
        notifier.update_game_time(50)
        self.assertFalse(notifier.is_activation_confirmed())
        self.assertFalse(notifier.is_active())
        notifier._get_current_sample_color.assert_not_called()

        apply_settings({"ARTIFACT_ALERT_ENABLED": True})
        notifier.update_game_time(51)
        notifier._get_current_sample_color.assert_called_once()
