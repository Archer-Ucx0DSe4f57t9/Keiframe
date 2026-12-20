"""指挥官底栏入口与弹窗的离屏回归测试。"""
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QWidget

from src import config, game_state_service as service, ui_setup
from src.game_readers.commander_catalog import COMMANDERS, get_commander_icon_filename
from src.game_time_handler import update_game_time
from src.ui.commander_picker import _load_icons, _popup_position
from src.ui.main_window_menu import MainWindowMenuController
from src.utils.fileutil import get_resources_dir


class CommanderPickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        state = patch.object(service, "state", service.GlobalState())
        state.start()
        self.addCleanup(state.stop)
        window = self.window = QWidget()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.logger = Mock()
        window.game_state = service.state
        window.is_map_Malwarfare = False
        window.current_time = "00:00"
        with patch.multiple(config, MAIN_WINDOW_WIDTH=250, MUTATOR_WIDTH=27):
            ui_setup.setup_main_container(window)
            ui_setup.setup_time_labels(window)
            window.table_area = QWidget(window.main_container)
            window.table_area.setGeometry(0, 65, 223, 70)
            ui_setup.setup_bottom_buttons(window)
        window.show()
        self.app.processEvents()
        self.button = window.commander_btn
        self.picker = window.commander_picker
        self.popup = self.picker.popup
        self.addCleanup(self.popup.close)

    def test_assets(self):
        directory = Path(get_resources_dir("icons", "commander"))
        names = {entry.icon_filename for entry in COMMANDERS}
        self.assertEqual(len(names), 18)
        self.assertEqual(names | {"unknown.png"}, {p.name for p in directory.glob("*.png")})
        self.assertEqual(get_commander_icon_filename("Han and Horner"), "horner.png")
        for name in (None, "invalid"):
            self.assertEqual(get_commander_icon_filename(name), "unknown.png")
        self.assertTrue(all(not icon.isNull() for icon in self.picker.icons.values()))

    def test_missing_directory(self):
        with patch("src.ui.commander_picker.get_resources_dir", return_value=None), \
                patch("src.ui.commander_picker.logger.warning") as warning:
            icons = _load_icons()
        warning.assert_called()
        self.assertIs(icons["nova.png"], icons["unknown.png"])

    def test_menu_and_toolbar(self):
        controller = MainWindowMenuController(self.window, self.window)
        actions = [a for a in controller.menu.actions() if not a.isSeparator()]
        self.assertEqual(actions[0], controller.artifact_menu_action)
        self.assertEqual([a.text() for a in actions[1:]], ["设置", "说明文档", "合作 Wiki", "退出"])
        self.assertFalse(any(a.menu() for a in actions))
        bar = self.window.bottom_button_area
        for x, button in zip((5, 37, 69), (self.window.memo_btn, self.window.countdown_btn, self.button)):
            self.assertEqual(button.geometry().getRect(), (x, 4, 27, 27))
        logo = bar.findChild(QLabel, "keiframeLogo")
        self.assertTrue(logo.isVisible())
        self.assertGreater(logo.x(), self.button.geometry().right())
        self.assertEqual(logo.geometry().right(), bar.width() - 6)

    def assert_avatar(self, filename, display):
        self.assertEqual(self.button.icon().cacheKey(), self.picker.icons[filename].cacheKey())
        self.assertEqual(self.button.toolTip(), "当前指挥官：" + display)

    def test_sync_without_game_time(self):
        self.assert_avatar("unknown.png", "未选择")
        service.state.game_time = None
        service.set_player_commander("Nova")
        update_game_time(self.window)
        self.assert_avatar("nova.png", "诺娃")
        with patch.object(self.button, "setIcon") as setter:
            update_game_time(self.window)
            setter.assert_not_called()
        service.clear_player_commander()
        update_game_time(self.window)
        self.assert_avatar("unknown.png", "未选择")
        self.window.logger.error.assert_not_called()

    def test_popup_background(self):
        self.button.click()
        image = self.popup.grab().toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        # 在两排头像之间取样，避免读到图标或按钮边框。
        color = image.pixelColor(image.width() // 2, image.height() // 2)
        self.assertEqual(color.getRgb()[:3], (0, 0, 0))
        self.assertTrue(0 < color.alpha() < 255)

    def test_grid_and_dismissal(self):
        QTest.mouseClick(self.button, Qt.LeftButton)
        self.assertTrue(self.popup.isVisible())
        grid = self.popup.layout()
        self.assertEqual(grid.count(), 18)
        for row, labels in enumerate((
            "雷诺 凯瑞甘 阿塔尼斯 斯旺 扎加拉 沃拉尊 凯拉克斯 阿巴瑟 阿拉纳克 诺娃",
            "斯托科夫 菲尼克斯 德哈卡 霍纳与汉 泰凯斯 泽拉图 斯台特曼 蒙斯克",
        )):
            for column, label in enumerate(labels.split()):
                btn = grid.itemAtPosition(row, column).widget()
                self.assertEqual(btn.toolTip(), label)
                self.assertFalse(btn.isChecked())
        QTest.keyClick(self.popup, Qt.Key_Escape)
        self.assertFalse(self.popup.isVisible())
        self.button.click()
        QTest.mouseClick(self.popup, Qt.LeftButton, pos=QPoint(-5, -5))
        self.assertFalse(self.popup.isVisible())
        self.assertTrue(self.window.isVisible())
        self.assertFalse(service.state.commander_manual)

    def test_highlight_switch_and_cancel(self):
        service.set_player_commander("Nova")
        for previous, name, race in (("Nova", "Kerrigan", "Zerg"),
                                     ("Kerrigan", "Zeratul", "Protoss"),
                                     ("Zeratul", "Han and Horner", "Terran")):
            self.button.click()
            checked = [n for n, btn in self.popup.buttons.items() if btn.isChecked()]
            self.assertEqual(checked, [previous])
            QTest.mouseClick(self.popup.buttons[name], Qt.LeftButton)
            self.assertFalse(self.popup.isVisible())
            self.assertEqual(service.get_player_commander(), name)
            self.assertEqual(service.get_player_race(), race)
            self.assertTrue(service.state.commander_manual)
            self.assertFalse(service.set_player_commander("Nova"))
        self.assert_avatar("horner.png", "霍纳与汉")
        self.button.click()
        self.popup.buttons["Han and Horner"].click()
        self.assertIsNone(service.get_player_commander())
        self.assertIsNone(service.get_player_race())
        self.assertTrue(service.state.commander_manual)
        self.assertFalse(service.set_player_commander("Nova"))
        self.assert_avatar("unknown.png", "未选择")

    def test_secondary_screen_edges(self):
        available = QRect(-1920, 30, 1920, 1050)
        size = QSize(390, 86)
        for x, y, expected in ((-30, 1050, QPoint(-390, 964)), (-900, 40, QPoint(-900, 67)),
                               (-1930, 300, QPoint(-1920, 214))):
            self.assertEqual(_popup_position(QRect(x, y, 27, 27), size, available), expected)
