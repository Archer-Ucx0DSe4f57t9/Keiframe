from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QWidget


class DragGrip(QWidget):
    """只绘制拖动提示，按键和移动事件继续传给主窗口。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(36, 24)
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip("按住拖动窗口")
        self.setStyleSheet("background: transparent;")

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        dragging = getattr(self.window(), "is_dragging", False)
        hovered = self.underMouse()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if hovered or dragging:
            painter.setBrush(QColor(255, 255, 255, 32 if dragging else 20))
            painter.drawRoundedRect(self.rect(), 5, 5)
        painter.setBrush(QColor(255, 255, 255, 255 if dragging else 217 if hovered else 90))
        for y in (9, 15):
            for x in range(6, 31, 6):
                painter.drawEllipse(QPointF(x, y), 1.3, 1.3)
