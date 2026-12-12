"""科技研发覆盖层。仅在 Qt 主线程调用；不读取游戏、图库或系统时钟。"""

from dataclasses import dataclass
from math import ceil

from PyQt5.QtCore import QPointF, QRect, Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QWidget


@dataclass(frozen=True)
class ActiveResearch:
    icon_png: bytes
    ends_at_game_second: float


def _make_tile(icon, side, seconds, base_font):
    tile = QPixmap(side, side)
    tile.fill(Qt.transparent)
    painter = QPainter(tile)
    try:
        painter.drawPixmap(0, 0, icon)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(base_font)
        font.setBold(True)
        font.setPixelSize(max(1, round(side * 0.46)))
        digits = QPainterPath()
        digits.addText(QPointF(0, 0), font, str(seconds))
        bounds = digits.boundingRect()
        inset = max(1, round(side * 0.07))
        scale = min(1.0, max(1, side - 2 * inset) / max(1, bounds.width()))
        painter.translate(side - inset - scale * bounds.right(),
                          side - inset - scale * bounds.bottom())
        painter.scale(scale, scale)
        pen = QPen(Qt.black)
        pen.setWidthF(max(1.5, side * 0.065))
        pen.setJoinStyle(Qt.RoundJoin)
        painter.strokePath(digits, pen)
        painter.fillPath(digits, Qt.white)
    finally:
        painter.end()
    return tile


class ResearchOverlay(QWidget):
    """set_snapshot 接收物理像素 (x, y, width, height) 和有序的正在研发项。"""

    def __init__(self, parent=None):
        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(parent, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self._closed = False
        self._signature = None
        self._icons = {}
        self._tiles = {}
        self._draw_list = []

    def set_snapshot(self, client_rect, game_second, active_items):
        if self._closed:
            return
        if not client_rect or game_second is None:
            self.reset()
            return
        left, top, width, height = client_rect
        visible = tuple((item.icon_png, ceil(item.ends_at_game_second - game_second))
                        for item in active_items if item.ends_at_game_second > game_second)
        if width <= 0 or height <= 0 or not visible:
            self.reset()
            return
        ratio = min(width / 1920, height / 1080)
        side = max(1, round(36 * ratio))
        gap = max(1, round(4 * ratio))
        right_margin = round(70 * ratio)
        columns = min(len(visible), max(1, (width - right_margin + gap) // (side + gap)))
        rows = (len(visible) + columns - 1) // columns
        strip_width = columns * (side + gap) - gap
        rect = QRect(left + width - right_margin - strip_width, top + round(48 * ratio),
                     strip_width, rows * (side + gap) - gap)
        if rect != self.geometry():
            self.setGeometry(rect)
        font = self.font()
        signature = (visible, side, gap, columns, font.key())
        if signature != self._signature:
            icons, tiles, draw_list = {}, {}, []
            for index, (png, seconds) in enumerate(visible):
                icon_key = (png, side)
                tile_key = (icon_key, seconds, font.key())
                if icon_key not in self._icons:
                    icon = QPixmap()
                    if icon.loadFromData(png, "PNG"):
                        icon = icon.scaled(side, side, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                    else:
                        icon = QPixmap(side, side)
                        icon.fill(QColor("#39414a"))
                    self._icons[icon_key] = icon
                icons[icon_key] = self._icons[icon_key]
                if tile_key not in self._tiles:
                    self._tiles[tile_key] = _make_tile(icons[icon_key], side, seconds, font)
                tiles[tile_key] = self._tiles[tile_key]
                row, column = divmod(index, columns)
                draw_list.append((column * (side + gap), row * (side + gap), tiles[tile_key]))
            self._icons, self._tiles, self._draw_list = icons, tiles, draw_list
            self._signature = signature
            self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        painter = QPainter(self)
        for left, top, tile in self._draw_list:
            painter.drawPixmap(left, top, tile)
        painter.end()

    def reset(self):
        self.hide()
        self._signature = None
        self._draw_list.clear()
        self._tiles.clear()
        self._icons.clear()

    def shutdown(self):
        self._closed = True
        self.reset()
        self.close()
