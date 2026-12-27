import json
import os
import sqlite3
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt5 import sip
from PyQt5.QtCore import QEvent, QPoint, Qt, QTimer
from PyQt5.QtGui import QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from src import config
from src.game_state_service import state
from src.settings_window.setting_data_handler import SettingsHandler
from src.settings_window.settings_window import SettingsWindow
from src.settings_window.settings_controller import SettingsController
from src.settings_window.alert_layout_editor import preview_frame


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "settings.json"
        self.path.write_text('{"TOAST_OFFSET_X": 120, "TOAST_OFFSET_Y": 360}', encoding="utf8")
        for mock in (patch("src.settings_window.settings_window.get_project_root", return_value=tmp.name),
                     patch.object(SettingsHandler, "get_names_by_type", return_value=[])):
            mock.start()
            self.addCleanup(mock.stop)
        self.dialog = self.make_dialog()
        self.editor = self.dialog.layout_editor
        self.canvas = self.editor.canvas
        self.editor.open_group("map")

    def make_dialog(self):
        dialog = SettingsWindow()
        self.addCleanup(self.dispose, dialog)
        return dialog

    def dispose(self, widget):
        if not sip.isdeleted(widget):
            widget.close()
            widget.deleteLater()
            self.app.sendPostedEvents(widget, QEvent.DeferredDelete)

    def test_close_releases_preview_and_ignores_late_callbacks(self):
        editor = self.editor
        self.assertIs(editor._label.parent(), editor)
        editor.frame = (QPixmap(80, 45), (1920, 1080))
        self.canvas.background = editor.frame[0]
        self.dialog.reject()
        editor.shutdown()
        editor.stop_overlay(False)
        self.assertTrue(editor.closing)
        self.assertIsNone(editor.settings)
        self.assertIsNone(editor.frame)
        self.assertIsNone(self.canvas.background)
        self.assertFalse(self.canvas.samples)
        self.assertIsNone(editor._label._cached_pixmap)
        with patch.object(self.dialog, "_clamp_position_to_available_screen") as move, \
                patch("src.settings_window.alert_layout_overlay.client_rect") as lookup:
            self.dialog._finish_initial_show_layout()
            editor.start_overlay()
            move.assert_not_called()
            lookup.assert_not_called()

    def test_controller_destroys_each_parented_dialog(self):
        parent = QWidget()
        self.addCleanup(self.dispose, parent)
        parent.settings_window = parent.maps_db = parent.mutators_db = None
        parent.handle_settings_update = Mock()
        hotkeys = Mock()
        dialogs = []

        def create(owner):
            dialog = SettingsWindow(owner)
            dialogs.append(dialog)
            QTimer.singleShot(0, dialog.accept if len(dialogs) == 1 else dialog.reject)
            return dialog

        controller = SettingsController(parent, settings_window_class=create, hotkeys_module=hotkeys)
        controller.apply_user_settings = Mock()
        for _ in range(2):
            controller.open_settings()
            self.assertIsNone(parent.settings_window)
            dialog = dialogs[-1]
            self.assertTrue(dialog.layout_editor.closing)
            self.app.sendPostedEvents(dialog, QEvent.DeferredDelete)
            self.assertTrue(sip.isdeleted(dialog))
            self.assertEqual(parent.findChildren(SettingsWindow), [])
        self.assertEqual(hotkeys.init_global_hotkeys.call_count, 2)

    def test_interrupted_exec_during_exit_skips_restore_and_reopen(self):
        owner = SimpleNamespace(settings_window=None, handle_settings_update=Mock(),
                                alert_layout=SimpleNamespace(closed=False, reload=Mock()))
        factory = Mock(return_value=self.dialog)
        hotkeys = Mock()
        controller = SettingsController(owner, settings_window_class=factory, hotkeys_module=hotkeys)
        controller.apply_user_settings = Mock()

        def interrupt():
            owner.alert_layout.closed = True
            raise RuntimeError("interrupted")

        with patch.object(self.dialog, "exec_", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                controller.open_settings()
        controller.open_settings()
        self.assertIsNone(owner.settings_window)
        self.assertTrue(self.editor.closing)
        factory.assert_called_once_with(owner)
        hotkeys.init_global_hotkeys.assert_not_called()
        controller.apply_user_settings.assert_not_called()
        owner.alert_layout.reload.assert_not_called()
        self.app.sendPostedEvents(self.dialog, QEvent.DeferredDelete)
        self.assertTrue(sip.isdeleted(self.dialog))

    @patch("src.settings_window.alert_layout_overlay.client_rect", return_value=(0, 0, 1920, 1080))
    def test_reset_then_exit_during_live_edit(self, geometry):
        editor = self.editor
        editor.x_pos.setValue(300)
        before = deepcopy(self.canvas.draft)
        editor.frame = (QPixmap(80, 45), (1920, 1080))
        editor.resolution.insertItem(0, "最近截图", "frame")
        editor.resolution.setCurrentIndex(0)
        self.assertIsNotNone(self.canvas.background)
        QTimer.singleShot(0, editor.stop_overlay)
        editor.start_overlay()
        self.assertFalse(editor.closing)
        self.assertIsNone(editor.frame)
        self.assertIsNone(self.canvas.background)
        self.assertTrue(self.canvas.samples)
        self.assertEqual(self.canvas.draft, before)

        live = []

        def exit_during_edit():
            live.append(editor.overlay)
            editor.stop_overlay(closing=True)
            editor.stop_overlay(closing=True)

        with patch.object(self.dialog, "activateWindow") as activate, \
                patch.object(self.dialog, "setWindowOpacity") as opacity:
            QTimer.singleShot(0, exit_during_edit)
            editor.start_overlay()
            activate.assert_not_called()
            opacity.assert_called_once_with(0)
        self.assertTrue(editor.closing)
        self.assertIsNone(editor.overlay)
        self.assertFalse(live[0].timer.isActive())
        self.assertFalse(live[0].canvas.samples)
        self.app.sendPostedEvents(live[0], QEvent.DeferredDelete)
        self.assertTrue(sip.isdeleted(live[0]))

    def test_legacy_no_edit_and_4k_roundtrip(self):
        editor = self.editor
        self.assertEqual(editor.values()["ALERT_LAYOUT"], {})
        editor.resolution.setCurrentIndex(2)
        self.assertEqual(self.canvas.screen_size, (3840, 2160))
        editor.x_pos.setValue(3400)
        editor.y_pos.setValue(2030)
        values = self.dialog.get_ui_values()
        self.assertEqual(values["TOAST_OFFSET_X"], 3400)
        self.assertEqual(values["TOAST_OFFSET_Y"], 2030)
        self.assertEqual(values["ALERT_LAYOUT"]["positions"]["map"]["anchor"], "bottom_right")
        self.assertEqual(len(values["ALERT_LAYOUT"]["positions"]), 1)
        self.assertTrue(self.dialog.data_handler.save_all(values)[0])
        again = self.make_dialog()
        again.layout_editor.resolution.setCurrentIndex(2)
        self.assertEqual(again.layout_editor.canvas.groups["map"][:2], (3400, 2030))

    def test_future_layout_preserved(self):
        future = {"version": 23, "future": [1]}
        self.path.write_text(json.dumps({"ALERT_LAYOUT": future}), encoding="utf8")
        again = self.make_dialog()
        self.assertFalse(again.layout_editor.isEnabled())
        self.assertEqual(again.get_ui_values()["ALERT_LAYOUT"], future)

    def test_failed_save_keeps_previous_layout_and_cleans_temporary_file(self):
        old = self.path.read_bytes()
        handler = self.dialog.data_handler
        self.editor.x_pos.setValue(234)
        with patch("src.settings_window.setting_data_handler.os.replace", side_effect=OSError("busy")):
            self.assertFalse(handler.save_all(self.editor.values())[0])
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_keyword_failure_does_not_apply_draft_on_close(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE map_keywords(keyword TEXT PRIMARY KEY, map_name TEXT NOT NULL)")
        db.execute("INSERT INTO map_keywords VALUES ('a','A')")
        db.commit()
        handler = SettingsHandler(str(self.path), maps_db=db)
        old = self.path.read_bytes()
        self.assertFalse(handler.save_all(self.editor.values(), {"b": None})[0])
        self.assertEqual(db.execute("SELECT * FROM map_keywords").fetchall(), [("a", "A")])
        self.assertEqual(self.path.read_bytes(), old)

    def test_handles_and_pointer_offset(self):
        self.dialog.show()
        self.app.processEvents()
        self.canvas.grab()
        start = self.canvas.handles["map"].center().toPoint()
        end = start + QPoint(42, 20)
        x1, y1 = self.canvas.point(start)
        x2, y2 = self.canvas.point(end)
        QTest.mousePress(self.canvas, Qt.LeftButton, pos=start)
        QTest.mouseRelease(self.canvas, Qt.LeftButton, pos=end)
        self.assertEqual(self.canvas.groups["map"][:2], (120+x2-x1, 360+y2-y1))

    def test_first_launch_and_old_override(self):
        fake = SimpleNamespace(ALERT_LAYOUT={})
        controller = SettingsController(None, project_root_getter=lambda: str(self.path.parent),
                                        config_module=fake)
        self.path.unlink()
        controller.apply_user_settings()
        self.assertIn("supply", fake.ALERT_LAYOUT["positions"])
        self.path.write_text("{}", encoding="utf8")
        controller.apply_user_settings()
        self.assertEqual(fake.ALERT_LAYOUT, {})

    def test_follow_manual_anchor_and_cancel(self):
        original = deepcopy(config.ALERT_LAYOUT)
        self.editor.open_group("enemy_composition")
        self.assertEqual(self.canvas.group, "common")
        self.editor.follow.click()
        self.assertEqual(self.canvas.group, "enemy_composition")
        before = self.canvas.groups[self.canvas.group]
        self.editor.buttons[8].click()
        self.assertEqual(self.canvas.groups[self.canvas.group], before)
        self.assertFalse(self.editor.automatic.isChecked())
        QTest.keyClick(self.canvas, Qt.Key_Right, Qt.ShiftModifier)
        self.assertEqual(self.editor.x_pos.value(), before[0]+10)
        self.assertEqual(self.canvas.rule["anchor"], "bottom_right")
        self.editor.follow.click()
        self.assertEqual(self.canvas.group, "common")
        self.dialog.reject()
        self.assertEqual(config.ALERT_LAYOUT, original)
        self.assertNotIn("ALERT_LAYOUT", json.loads(self.path.read_text()))

    @patch("src.settings_window.alert_layout_editor.get_sc2_window_geometry", return_value=None)
    def test_native_reference_and_letterbox(self, geometry):
        with patch.multiple(state, is_in_game=True, current_game_id=2, screenshot_game_id=2,
                            latest_screenshot_native_shape=(2160, 3840, 3),
                            latest_screenshot=np.zeros((108, 192, 3), dtype=np.uint8)):
            pix, size = preview_frame()
            self.assertEqual(size, (3840, 2160))
            self.assertEqual(pix.width(), 192)
            geometry.return_value = (0, 0, 1280, 720)
            self.assertIsNone(preview_frame())
            geometry.return_value = None
            state.screenshot_game_id = 1
            self.assertIsNone(preview_frame())
        self.canvas.screen_size = size
        self.canvas.resize(960, 700)
        self.assertEqual(self.canvas.point(QPoint(480, 350)), (1920, 1080))

    @patch("src.settings_window.alert_layout_overlay.client_rect", return_value=(0, 0, 1920, 1080))
    def test_live_cancel_accept_and_window_loss(self, geometry):
        editor = self.editor
        editor.x_pos.setValue(300)
        before = deepcopy(self.canvas.draft)

        def finish(key):
            overlay = editor.overlay
            overlay.canvas.place(600, 450)
            if key:
                QTest.keyClick(overlay.canvas, key)
            else:
                geometry.return_value = None
                overlay.check_client()

        for key in (Qt.Key_Escape, Qt.Key_Return, None):
            QTimer.singleShot(0, lambda k=key: finish(k))
            if key is None:
                editor.x_pos.setValue(300)
            editor.start_overlay()
            self.assertIsNone(editor.overlay)
            if key == Qt.Key_Escape:
                self.assertEqual(self.canvas.draft, before)
            self.assertEqual(editor.x_pos.value(), 600 if key == Qt.Key_Return else 300)
        self.assertNotIn("ALERT_LAYOUT", json.loads(self.path.read_text()))
