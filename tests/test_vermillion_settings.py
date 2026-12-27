import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QEvent, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLineEdit

from src import config
from src.settings_window.setting_data_handler import SettingsHandler
from src.settings_window.settings_controller import SettingsController
from src.settings_window.settings_window import SettingsWindow, SwitchButton


class VermillionSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.handler = SettingsHandler(str(Path(temp.name) / "settings.json"))
        self.controller = SettingsController(None, project_root_getter=lambda: temp.name)
        for stub in (
            patch("src.settings_window.settings_window.get_project_root", return_value=temp.name),
            patch.object(SettingsHandler, "get_names_by_type", return_value=[]),
            patch.multiple(config, VERMILLION_WAIT_PERSISTENT=True, VERMILLION_WAIT_SECONDS=5,
                           ALERT_LAYOUT={}),
        ):
            stub.start()
            self.addCleanup(stub.stop)

    @patch.object(config, "VERMILLION_WAVE_SHORTCUT", "")
    def test_wave_shortcut_round_trip(self):
        key = "VERMILLION_WAVE_SHORTCUT"
        self.assertTrue(self.handler.save_all({})[0])
        dialog = SettingsWindow()
        self.addCleanup(dialog.close)
        field = dialog.widgets[key]["widget"]
        self.assertEqual(field.text(), "")
        field.setText("alt + f7")
        self.assertTrue(self.handler.save_all({key: dialog.get_ui_values()[key]})[0])
        self.controller.apply_user_settings()
        self.assertEqual(config.VERMILLION_WAVE_SHORTCUT, "alt + f7")
        self.assertTrue(self.handler.save_all({key: 123})[0])
        self.assertEqual(self.handler.load_config()[key], "alt + f7")

    @patch.object(config, "VERMILLION_WAVE_SHORTCUT", "ctrl + shift + v")
    def test_clear_and_rebind_shortcut(self):
        key = "VERMILLION_WAVE_SHORTCUT"
        dialog = SettingsWindow()
        self.addCleanup(dialog.close)
        field = dialog.widgets[key]["widget"]
        for code, name in [(Qt.Key_Delete, "del"), (Qt.Key_Backspace, "backspace")]:
            QTest.keyClick(field, code, Qt.ControlModifier)
            self.assertEqual(field.text(), "ctrl + " + name)
            QTest.keyClick(field, code)
            self.assertEqual(field.text(), "")
            self.app.sendEvent(field, QKeyEvent(QEvent.KeyPress, code, Qt.NoModifier, "", True))
            self.assertEqual(field.text(), "")
            self.assertTrue(self.handler.save_all({key: dialog.get_ui_values()[key]})[0])
            self.controller.apply_user_settings()
            self.assertEqual(config.VERMILLION_WAVE_SHORTCUT, "")
            QTest.keyClick(field, code)
            self.assertEqual(field.text(), name)

    def test_legacy_settings_toggle_and_round_trip(self):
        self.assertTrue(self.handler.save_all({})[0])
        dialog = SettingsWindow()
        self.addCleanup(dialog.close)
        switch = dialog.widgets["VERMILLION_WAIT_PERSISTENT"]["widget"]
        seconds = dialog.widgets["VERMILLION_WAIT_SECONDS"]["widget"]
        self.assertIsInstance(switch, SwitchButton)
        self.assertTrue(switch.isChecked())
        self.assertTrue(seconds.isEnabled())
        self.assertEqual(seconds.minimum(), 0)
        self.assertEqual(seconds.value(), 5)
        switch.click()
        self.assertTrue(seconds.isEnabled())
        seconds.setValue(0)
        self.assertEqual(seconds.value(), 1)
        seconds.setValue(7)
        switch.click()
        self.assertTrue(seconds.isEnabled())
        self.assertEqual(seconds.minimum(), 0)
        self.assertEqual(seconds.value(), 7)
        switch.click()
        values = dialog.get_ui_values()
        saved = {key: values[key] for key in ("VERMILLION_WAIT_PERSISTENT", "VERMILLION_WAIT_SECONDS")}
        self.assertTrue(self.handler.save_all(saved)[0])
        reopened = SettingsWindow()
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.widgets["VERMILLION_WAIT_SECONDS"]["widget"].isEnabled())
        self.assertEqual(reopened.widgets["VERMILLION_WAIT_SECONDS"]["widget"].value(), 7)
        self.controller.apply_user_settings()
        self.assertIs(config.VERMILLION_WAIT_PERSISTENT, False)
        self.assertEqual(config.VERMILLION_WAIT_SECONDS, 7)

    def test_zero_seconds_round_trip_for_persistent_mode(self):
        self.assertTrue(self.handler.save_all({
            "VERMILLION_WAIT_PERSISTENT": True, "VERMILLION_WAIT_SECONDS": 0,
        })[0])
        self.controller.apply_user_settings()
        self.assertEqual(config.VERMILLION_WAIT_SECONDS, 0)
        dialog = SettingsWindow()
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.get_ui_values()["VERMILLION_WAIT_SECONDS"], 0)
        dialog.widgets["VERMILLION_WAIT_PERSISTENT"]["widget"].click()
        self.assertEqual(dialog.get_ui_values()["VERMILLION_WAIT_SECONDS"], 1)

    def test_map_row_fits_at_150_percent(self):
        with patch("src.settings_window.settings_window.get_settings_window_dpi_scale",
                   return_value=(144, 1.5)):
            dialog = SettingsWindow()
        self.addCleanup(dialog.close)
        tabs = dialog.tabs
        tabs.setCurrentIndex(next(i for i in range(tabs.count()) if tabs.tabText(i) == "地图提醒"))
        dialog.show()
        switch = dialog.widgets["VERMILLION_WAIT_PERSISTENT"]["widget"]
        seconds = dialog.widgets["VERMILLION_WAIT_SECONDS"]["widget"]
        aliases = dialog.widgets["MAP_SEARCH_KEYWORDS"]["widget"]
        switch.click()
        seconds.setValue(seconds.maximum())
        self.app.processEvents()
        page = tabs.currentWidget()
        self.assertAlmostEqual(switch.mapTo(page, switch.rect().center()).y(),
                               seconds.mapTo(page, seconds.rect().center()).y(), delta=1)
        self.assertLess(seconds.mapTo(page, seconds.rect().bottomRight()).y(),
                        aliases.mapTo(page, QPoint()).y())
        line = seconds.findChild(QLineEdit)
        margins = line.textMargins()
        available = line.contentsRect().width() - margins.left() - margins.right()
        self.assertGreaterEqual(available, line.fontMetrics().horizontalAdvance(line.text()))

    def test_invalid_overrides_keep_defaults(self):
        for seconds in (-1, True, "bad", 10000):
            with self.subTest(seconds=seconds):
                self.assertTrue(self.handler.save_all({
                    "VERMILLION_WAIT_PERSISTENT": "false", "VERMILLION_WAIT_SECONDS": seconds,
                })[0])
                self.controller.apply_user_settings()
                loaded = self.handler.load_config()
                self.assertIs(loaded["VERMILLION_WAIT_PERSISTENT"], True)
                self.assertEqual(loaded["VERMILLION_WAIT_SECONDS"], 5)
                self.assertIs(config.VERMILLION_WAIT_PERSISTENT, True)
                self.assertEqual(config.VERMILLION_WAIT_SECONDS, 5)
