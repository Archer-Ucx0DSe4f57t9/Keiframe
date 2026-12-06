"""Windows 主窗口控件回归测试，不启动游戏服务、数据库或全局键盘监听。"""
import ctypes
import os
import runpy
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from src.utils.windows_dpi import configure_process_dpi, configure_qt_fixed_pixel_environment

if "PyQt5.QtWidgets" not in sys.modules:
    configure_qt_fixed_pixel_environment()
    configure_process_dpi()

import win32con
import win32gui
from PyQt5.QtCore import QEvent, QPoint, QSize, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMainWindow, QTabWidget, QWidget

from src import app_window_manager, config, ui_setup
from src.app_runtime import AppRuntime
from src.qt_gui import TimerWindow
from src.settings_window.settings_controller import SettingsController
from src.settings_window.settings_window import SettingsWindow
from src.settings_window.tabs import SettingsTabsBuilder


class ToolbarWindow(TimerWindow):
    def __init__(self):
        QMainWindow.__init__(self)
        self.logger = Mock()
        self.control_window = None
        self.lock_signal.connect(self.process_lock_logic)
        ui_setup.setup_window_style(self)
        ui_setup.setup_main_container(self)
        self.current_time = "03:25"
        ui_setup.setup_time_labels(self)
        ui_setup.setup_map_version_group(self)
        self.maps_db = Mock()
        with patch.object(ui_setup, "get_all_map_names", return_value=[]):
            ui_setup.setup_search_and_combo_box_and_drag_icon(self)
        self.table_area = QWidget(self.main_container)
        self.table_area.setGeometry(0, 65, 200, 70)
        ui_setup.setup_bottom_buttons(self)
        self.move(120, 120)
        self.show()
        runtime = AppRuntime(self)
        runtime._initialize_control_window_and_connections()
        runtime._show_initial_window_state()

    def closeEvent(self, event):
        QMainWindow.closeEvent(self, event)


class ControlWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not QApplication.instance():
            QApplication.setAttribute(Qt.AA_DisableHighDpiScaling)
            QApplication.setAttribute(Qt.AA_Use96Dpi)
            QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings)
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        preference = patch.object(config, "START_LOCKED", True)
        preference.start()
        self.addCleanup(preference.stop)
        self.create_window()

    def create_window(self):
        self.window = ToolbarWindow()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.control = self.window.control_window
        self.app.processEvents()

    def assert_locked(self, locked):
        self.assertEqual(self.control.is_locked, locked)
        self.assertTrue(self.control.button.toolTip().startswith("解锁" if locked else "锁定"))
        for widget, transparent in ((self.window, locked), (self.control, False)):
            style = win32gui.GetWindowLong(int(widget.winId()), win32con.GWL_EXSTYLE)
            self.assertEqual(bool(style & win32con.WS_EX_TRANSPARENT), transparent)

    def test_startup_click_and_shortcut(self):
        self.assert_locked(True)
        self.assertFalse(self.control.button.icon().isNull())
        self.assert_button_colors("#ffd54f", "#412e0d")
        QTest.mouseClick(self.control.button, Qt.LeftButton, pos=QPoint(1, 1))
        QTest.qWait(130)
        self.assert_locked(False)
        self.assert_button_colors("#69f0ae", "#103b2b")
        self.assertIs(config.START_LOCKED, True)
        self.window.handle_lock_shortcut()
        self.assert_locked(True)

    def assert_button_colors(self, foreground, background):
        image = self.control.button.grab().toImage()
        colors = {image.pixelColor(x, y).name() for x in range(5, 22) for y in range(5, 22)}
        self.assertIn(foreground, colors)
        self.assertIn(background, colors)
        self.assertEqual(image.pixelColor(0, 13).name(), foreground)

    def test_startup_preference_round_trip(self):
        def general_tab_only(dialog):
            dialog.tabs = QTabWidget(dialog)
            SettingsTabsBuilder.create_general_tab(dialog)

        with TemporaryDirectory() as root, patch(
            "src.settings_window.settings_window.get_project_root", return_value=root
        ):
            with open(os.path.join(root, "settings.json"), "w", encoding="utf-8") as old:
                old.write('{"current_game_language": "zh"}')
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", os.path.join(root, "KeiFrame.exe")
            ):
                config.START_LOCKED = runpy.run_path(config.__file__)["START_LOCKED"]
            self.assertIs(config.START_LOCKED, False)
            with patch.object(SettingsWindow, "init_ui", general_tab_only):
                settings = SettingsWindow()
            self.addCleanup(settings.deleteLater)
            handler = settings.data_handler
            combo = settings.widgets["START_LOCKED"]["widget"]
            self.assertEqual(combo.currentText(), "解锁")
            for locked in (False, True):
                combo.setCurrentIndex(combo.findData(locked))
                self.assertEqual(combo.currentText(), "锁定" if locked else "解锁")
                value = settings.get_ui_values()["START_LOCKED"]
                self.assertIs(value, locked)
                ok, message = handler.save_all({"START_LOCKED": value})
                self.assertTrue(ok, message)
                self.assertIs(handler.load_config()["START_LOCKED"], locked)
                SettingsController(self.window, project_root_getter=lambda: root).apply_user_settings()
                self.assertIs(config.START_LOCKED, locked)
                self.assert_locked(not locked)
                self.window.close()
                self.create_window()
                self.assert_locked(locked)

    def test_owner_layout_and_visibility(self):
        w, c = self.window, self.control
        self.assertTrue(c.isWindow())
        self.assertEqual(win32gui.GetWindow(int(c.winId()), win32con.GW_OWNER), int(w.winId()))
        self.assertEqual(c.size(), QSize(27, 30))
        self.assertEqual(c.button.iconSize(), QSize(18, 18))
        self.assertGreater(w.lock_anchor.x(), w.main_menu_controller.menu_button.geometry().right())
        self.assertEqual(w.lock_anchor.y(), w.combo_box.y())
        for widget in (w, w.main_container):
            widget.move(widget.pos() + QPoint(7, 2))
            self.app.processEvents()
            self.assertEqual(c.pos(), w.lock_anchor.mapToGlobal(QPoint()))
        w.hide()
        self.assertFalse(c.isVisible())
        w.show()
        self.app.processEvents()
        self.assertTrue(c.isVisible())
        self.assert_locked(True)
        w.showMinimized()
        QTest.qWait(50)
        self.assertFalse(c.isVisible())
        w.showNormal()
        QTest.qWait(50)
        self.assertTrue(c.isVisible())
        self.assertEqual(c.pos(), w.lock_anchor.mapToGlobal(QPoint()))
        self.assert_locked(True)
        w.close()
        self.assertFalse(c.isVisible())

    def test_grip_drag_and_lock(self):
        w = self.window
        grip = w.drag_grip
        self.assertFalse(grip.isVisible())
        self.control.toggle_lock()
        self.assertTrue(grip.isVisible())
        self.assertEqual(grip.cursor().shape(), Qt.SizeAllCursor)
        self.assertFalse(grip.geometry().intersects(w.map_version_group.geometry()))
        self.assertFalse(grip.geometry().intersects(w.countdown_label.geometry()))
        QTest.mousePress(grip, Qt.LeftButton, pos=QPoint(2, 2))
        self.assertTrue(w.is_dragging)
        before = w.pos()
        target = QPoint(12, 8)
        move = QMouseEvent(QEvent.MouseMove, target, grip.mapToGlobal(target),
                           Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(grip, move)
        self.assertEqual(w.pos(), before + QPoint(10, 6))
        QTest.mouseRelease(grip, Qt.LeftButton)
        self.assertFalse(w.is_dragging)
        QTest.mousePress(w, Qt.LeftButton, pos=w.countdown_label.geometry().center())
        self.assertFalse(w.is_dragging)
        QTest.mouseRelease(w, Qt.LeftButton)
        self.control.toggle_lock()
        self.assertFalse(grip.isVisible())

    def test_drag_release_keeps_lock_visible(self):
        area = self.app.primaryScreen().availableGeometry()
        w = self.window
        w.move(area.left() + 100, area.bottom() - 10)
        self.app.processEvents()
        app_window_manager.keep_lock_on_screen(w, area.bottomLeft())
        self.app.processEvents()
        self.assertTrue(area.contains(self.control.geometry()))
        self.assertEqual(self.control.pos(), w.lock_anchor.mapToGlobal(QPoint()))

    @unittest.skipUnless(os.getenv("KEIFRAME_TEST_DESKTOP"), "需要可交互 Windows 桌面")
    def test_native_hit_targets_on_each_screen(self):
        w, c = self.window, self.control
        hwnd = int(c.winId())
        for screen in self.app.screens():
            w.move(screen.availableGeometry().topLeft() + QPoint(120, 120))
            QTest.qWait(100)
            anchor = w.lock_anchor.mapToGlobal(QPoint())
            self.assertEqual(c.pos(), anchor)
            dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
            with self.subTest(screen=screen.name(), dpi=dpi):
                for i, (x, y) in enumerate(((0, 0), (26, 26), (13, 13), (1, 25)) * 3):
                    point = (anchor.x() + x, anchor.y() + y)
                    self.assertEqual(win32gui.WindowFromPoint(point), hwnd)
                    memo = w.memo_btn.mapToGlobal(w.memo_btn.rect().center())
                    self.assertEqual(win32gui.WindowFromPoint((memo.x(), memo.y())) == int(w.winId()), bool(i % 2))
                    # 只向测试窗口发送消息，不移动系统鼠标或点击其他应用。
                    pos = (y << 16) | x
                    win32gui.SendMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, pos)
                    win32gui.SendMessage(hwnd, win32con.WM_LBUTTONUP, 0, pos)
                    self.app.processEvents()
                    self.assert_locked(bool(i % 2))


if __name__ == "__main__":
    unittest.main()
