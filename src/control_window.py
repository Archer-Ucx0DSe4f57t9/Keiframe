import os

from PyQt5.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter
from PyQt5.QtWidgets import QPushButton, QWidget

from src import app_window_manager, config
from src.utils.fileutil import get_resources_dir


class ControlWindow(QWidget):
    """由主窗口拥有、独立接收鼠标事件的底栏锁开关。"""

    state_changed = pyqtSignal(bool)  # True 表示主窗口可点击

    def __init__(self, window):
        # Qt.Tool 保留独立 HWND，传入主窗口使 Windows 将其置于所有者上方。
        super().__init__(window, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(window.lock_anchor.size())
        self.is_locked = config.START_LOCKED is True

        self.button = QPushButton(self)
        self.button.setGeometry(self.rect())
        self.button.setFocusPolicy(Qt.NoFocus)
        self.button.setIconSize(QSize(18, 18))
        self.lock_icon = self._colored_icon("lock.svg", "#FFD54F")
        self.unlock_icon = self._colored_icon("unlock.svg", "#69F0AE")
        self.button.clicked.connect(self.toggle_lock)
        self.update_icon()

        for widget in (window.main_container, window.bottom_button_area, window.lock_anchor):
            widget.installEventFilter(self)

    def _colored_icon(self, filename, color):
        icon = QIcon(os.path.join(get_resources_dir("icons"), filename))
        pixmap = icon.pixmap(self.button.iconSize())
        if pixmap.isNull():
            return icon
        painter = QPainter(pixmap)
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(pixmap.rect(), QColor(color))
        painter.end()
        return QIcon(pixmap)

    @property
    def is_unlocked(self):
        return not self.is_locked

    def toggle_lock(self):
        self.is_locked = not self.is_locked
        self.update_icon()
        self.state_changed.emit(self.is_unlocked)

    def update_icon(self):
        if self.is_locked:
            border, background, hover, pressed = "#FFD54F", "#412E0D", "#604513", "#291C07"
        else:
            border, background, hover, pressed = "#69F0AE", "#103B2B", "#16563E", "#08271C"
        self.button.setStyleSheet(f"""
            QPushButton {{
                background-color: {background};
                border: 1px solid {border};
                border-radius: 3px;
                padding: 0;
            }}
            QPushButton:hover {{ background-color: {hover}; }}
            QPushButton:pressed {{ background-color: {pressed}; }}
        """)
        self.button.setIcon(self.lock_icon if self.is_locked else self.unlock_icon)
        self.button.setToolTip(
            "解锁窗口，允许鼠标操作" if self.is_locked else "锁定窗口，启用鼠标穿透"
        )

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show):
            app_window_manager.update_control_window_position(self.parentWidget())
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        # Windows 分层窗口的全透明像素会穿透，圆角外也要保留命中区域。
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        painter.end()
