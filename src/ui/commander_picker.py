"""底栏当前指挥官按钮与双排选择面板。"""

import os

from PyQt5.QtCore import QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication, QFrame, QGridLayout, QPushButton

from src import game_state_service
from src.game_readers.commander_catalog import (
    COMMANDERS, UNKNOWN_COMMANDER_ICON, get_commander_display_name,
    get_commander_icon_filename,
)
from src.utils.fileutil import get_resources_dir
from src.utils.logging_util import get_logger


logger = get_logger(__name__)


def _load_icons():
    directory = get_resources_dir("icons", "commander")
    icons = {}
    for filename in (UNKNOWN_COMMANDER_ICON, *(entry.icon_filename for entry in COMMANDERS)):
        pixmap = QPixmap(os.path.join(directory, filename)) if directory else QPixmap()
        if pixmap.isNull():
            logger.warning("无法加载指挥官图标：%s", filename)
            icons[filename] = icons.get(UNKNOWN_COMMANDER_ICON, QIcon())
            continue
        icon = QIcon()
        for size in (23, 30):
            icon.addPixmap(pixmap.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        icons[filename] = icon
    return icons


def _popup_position(anchor, size, available):
    x = min(anchor.left(), available.right() + 1 - size.width())
    y = anchor.top() - size.height()
    if y < available.top():
        y = min(anchor.bottom() + 1, available.bottom() + 1 - size.height())
    return QPoint(max(available.left(), x), max(available.top(), y))


class CommanderPickerPopup(QFrame):
    selected = pyqtSignal(str)

    def __init__(self, parent, icons):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("commanderPopup")
        self.setStyleSheet("""
            QFrame#commanderPopup {
                background-color: transparent;
                border: 1px solid transparent;
            }
            QPushButton {
                background-color: transparent;
                border: 1px solid #606060;
                padding: 0px;
            }
            QPushButton:hover { border: 2px solid #cccccc; }
            QPushButton:checked { border: 2px solid #00bfff; }
        """)
        layout = QGridLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.buttons = {}
        for entry in COMMANDERS:
            row, column = map(int, entry.grid.split("-"))
            button = QPushButton(self)
            button.setFixedSize(34, 34)
            button.setIconSize(QSize(30, 30))
            button.setIcon(icons[entry.icon_filename])
            button.setToolTip(entry.display_zh)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda checked, name=entry.canonical_en: self.selected.emit(name))
            layout.addWidget(button, row - 1, column - 1)
            self.buttons[entry.canonical_en] = button
        self.setFixedSize(self.sizeHint())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 180))
        painter.drawRoundedRect(self.rect(), 10, 10)

    def highlight(self, current):
        for name, button in self.buttons.items():
            button.setChecked(name == current)

    def open_at(self, button):
        self.highlight(game_state_service.get_player_commander())
        anchor = QRect(button.mapToGlobal(QPoint()), button.size())
        screen = QApplication.screenAt(anchor.center()) or button.screen()
        self.move(_popup_position(anchor, self.size(), screen.availableGeometry()))
        self.show()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if not self.rect().contains(event.pos()):
            self.setAttribute(Qt.WA_NoMouseReplay)
            self.close()
            return
        super().mousePressEvent(event)


class CommanderPicker(QObject):
    def __init__(self, button):
        super().__init__(button)
        self.button = button
        self.icons = _load_icons()
        self.popup = CommanderPickerPopup(button, self.icons)
        self.popup.selected.connect(self._select)
        button.setIconSize(QSize(23, 23))
        button.clicked.connect(lambda: self.popup.open_at(button))
        self._current = object()  # 首次同步时 None 也需要显示默认头像。
        self.sync_from_state()

    def sync_from_state(self):
        current = game_state_service.get_player_commander()
        if current == self._current:
            return
        self._current = current
        self.button.setIcon(self.icons[get_commander_icon_filename(current)])
        self.button.setToolTip(f"当前指挥官：{get_commander_display_name(current) or '未选择'}")
        if self.popup.isVisible():
            self.popup.highlight(current)

    def _select(self, name):
        current = game_state_service.get_player_commander()
        game_state_service.set_player_commander(None if current == name else name, manual=True)
        self.sync_from_state()
        self.popup.close()
