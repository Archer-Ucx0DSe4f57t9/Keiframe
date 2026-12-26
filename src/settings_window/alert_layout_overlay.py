"""Temporary interactive preview over the SC2 client, owned by the modal settings dialog."""
from copy import deepcopy

import win32gui
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton

from src.settings_window.alert_layout_editor import LayoutCanvas, NAMES
from src.utils.window_utils import get_sc2_window_geometry, manager


def client_rect():
    hwnd = manager.get_hwnd()
    try:
        if hwnd and win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
            rect = get_sc2_window_geometry()
            if rect and min(rect[2:]) > 0:
                return rect
    except win32gui.error:
        return None
    return None


class AlertLayoutOverlay(QDialog):
    def __init__(self, owner, preview, rect):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowModality(Qt.WindowModal)
        self.canvas = LayoutCanvas(deepcopy(preview.draft), preview.legacy, preview.samples, live=True)
        self.canvas.setParent(self)
        self.canvas.source = preview.source
        self.canvas.multiple = preview.multiple
        self.bar = QFrame(self)
        self.bar.setObjectName("layoutToolbar")
        self.bar.setStyleSheet("QFrame#layoutToolbar {background:#172537; border-radius:8px;}")
        row = QHBoxLayout(self.bar)
        self.info = QLabel()
        row.addWidget(self.info)
        for title, callback in (("移动工具栏", self.flip), ("取消  Esc", self.reject),
                                ("确认  Enter", self.accept)):
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            row.addWidget(button)
        self.top = False
        self.canvas.changed.connect(self.update_bar)
        self.set_client(rect)
        self.canvas.setFocus()
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.check_client)
        self.finished.connect(self.timer.stop)
        self.timer.start()

    def set_client(self, rect):
        self.client = rect
        self.canvas.drag = None
        self.canvas.setCursor(Qt.OpenHandCursor)
        self.setGeometry(*rect)
        self.canvas.setGeometry(self.rect())
        self.canvas.screen_size = rect[2:]
        self.canvas.reflow()

    def check_client(self):
        rect = client_rect()
        if not rect:
            self.reject()
        elif rect != self.client:
            self.set_client(rect)

    def flip(self):
        self.top = not self.top
        self.update_bar()
        self.canvas.setFocus()

    def update_bar(self):
        group = self.canvas.group
        x, y = self.canvas.groups[group][:2]
        self.info.setText(f"{NAMES[group]}   X {x}   Y {y}")
        self.bar.adjustSize()
        self.bar.move(max(0, (self.width()-self.bar.width())//2),
                      12 if self.top else max(0, self.height()-self.bar.height()-12))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.accept()
        else:
            super().keyPressEvent(event)
