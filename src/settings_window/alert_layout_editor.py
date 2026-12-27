"""Shared draft for the preview and the temporary SC2 editing surface."""
from copy import deepcopy

from PyQt5 import sip
from PyQt5.QtCore import Qt, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

from src import config
from src.presentation_modules import alert_layout as layout
from src.presentation_modules.message_presenter import OutlinedLabel, render_alert
from src.settings_window.widgets import ThemedComboBox, ThemedSpinBox
from src.utils.fileutil import get_resources_dir
from src.utils.window_utils import get_sc2_window_geometry

NAMES = {
    "map": "地图事件", "countdown": "自定义倒计时", "mutator": "突变因子",
    "supply": "补给提醒", "common": "公共消息栏", "artifact": "神器提醒",
    "enemy_composition": "敌方组成", "map_variant": "地图分支",
}
ANCHOR_NAMES = ("左上", "上中", "右上", "左中", "居中", "右中", "左下", "下中", "右下")


def preview_frame():
    from src.game_state_service import state
    with state.screenshot_lock:
        frame = state.latest_screenshot
        shape = state.latest_screenshot_native_shape
        if (not state.is_in_game or frame is None or not shape or min(shape[:2]) <= 0
                or state.screenshot_game_id != state.current_game_id):
            return None
        copy = frame.copy()
    client = get_sc2_window_geometry()
    if client and client[2:] != (shape[1], shape[0]):
        return None
    h, w = copy.shape[:2]
    image = QImage(copy.data, w, h, copy.strides[0], QImage.Format_RGB888).rgbSwapped()
    return QPixmap.fromImage(image), (shape[1], shape[0])


class LayoutCanvas(QWidget):
    """Draw model rectangles in a letterboxed viewport or at actual size."""
    changed = pyqtSignal()

    def __init__(self, draft, legacy, samples, live=False):
        super().__init__()
        self.draft, self.legacy, self.samples = draft, legacy, samples
        self.live = live
        self.source = "map"
        self.screen_size = (1920, 1080)
        self.background = None
        self.multiple = True
        self.drag = None
        self.handles = {}
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.reflow()

    @property
    def group(self):
        return layout.group_for(self.draft, self.source)

    @property
    def rule(self):
        return layout.rule_for(self.draft, self.legacy, self.group)

    def release_images(self):
        # The live canvas borrows the preview's sample mapping.
        self.samples = {}
        self.background = None
        self.drag = None
        self.handles.clear()

    def reflow(self):
        if not self.samples:
            return
        self.handles.clear()
        rows = []
        seen = set()
        for source, image in self.samples.items():
            group = layout.group_for(self.draft, source)
            if not self.multiple and group in seen:
                continue
            seen.add(group)
            rows.append(layout.Row(source, "map_event" if source == "map" else source,
                                   image.width(), image.height()))
        self.groups, self.rects = layout.arrange(rows, self.draft, self.legacy, self.screen_size)
        if self.group not in self.groups:
            self.source = next(iter(self.groups))
        self.update()
        self.changed.emit()

    def place(self, x, y, mode=None):
        _, _, w, h = self.groups[self.group]
        anchor = self.rule["anchor"] if self.rule["anchor_mode"] == "manual" else None
        if mode is not None:
            anchor = None if mode == "auto" else mode
        screen = self.screen_size
        margin = 8 if self.group == "supply" else 0
        x = max(margin, min(x, screen[0] - w - margin))
        y = max(margin, min(y, screen[1] - h - margin))
        self.draft["positions"][self.group] = layout.capture(
            (x, y, w, h), screen, anchor, self.rule["anchor"])
        self.reflow()

    def set_follow(self, enabled):
        source = self.source
        if not self.samples or source not in layout.FOLLOW:
            return
        positions = self.draft["positions"]
        if not enabled and source not in positions:
            rect = self.rects.get((source, source))
            if rect is None:
                x, y = self.groups[self.group][:2]
                sample = self.samples[source]
                rect = x, y, sample.width(), sample.height()
            positions[source] = layout.capture(rect, self.screen_size)
        self.draft["follow"][source] = layout.FOLLOW[source] if enabled else None
        self.reflow()

    def transform(self):
        w, h = self.screen_size
        scale = max(.001, min(self.width()/w, self.height()/h))
        return scale, (self.width()-w*scale)/2, (self.height()-h*scale)/2

    def point(self, pos):
        scale, left, top = self.transform()
        return round((pos.x()-left)/scale), round((pos.y()-top)/scale)

    def paintEvent(self, event):
        if not self.samples:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(0, 0, 0, 32) if self.live else QColor("#0c1017"))
        scale, left, top = self.transform()
        p.translate(left, top)
        p.scale(scale, scale)
        w, h = self.screen_size
        bounds = QRectF(0, 0, w, h)
        p.setClipRect(bounds)
        if not self.live:
            if self.background:
                p.drawPixmap(bounds, self.background, QRectF(self.background.rect()))
            else:
                p.fillRect(bounds, QColor("#152330"))
                p.setPen(QColor("#294359"))
                for i in range(1, 12):
                    p.drawLine(w*i//12, 0, w*i//12, h)
                    p.drawLine(0, h*i//12, w, h*i//12)
                font = p.font()
                font.setPixelSize(round(13 / scale))
                p.setFont(font)
                for x, y, bw, bh, title in (
                        (0, .70, .18, .30, "小地图"), (.19, .81, .58, .19, "单位信息"),
                        (.78, .74, .22, .26, "指令栏"), (.75, 0, .25, .09, "资源栏")):
                    area = QRectF(x*w, y*h, bw*w, bh*h)
                    p.fillRect(area, QColor("#263e50"))
                    p.setPen(QColor("#a7bfd3"))
                    p.drawText(area, Qt.AlignCenter, title)
        for group in self.draw_order():
            for key, rect in self.rects.items():
                if layout.group_for(self.draft, key[0]) == group:
                    p.drawPixmap(rect[0], rect[1], self.samples[key[0]])
            selected = group == self.group
            p.setPen(QPen(QColor("#78daff" if selected else "#87a4b8"),
                          (2 if selected else 1)/scale, Qt.SolidLine if selected else Qt.DashLine))
            p.drawRoundedRect(QRectF(*self.groups[group]).adjusted(
                -2/scale, -2/scale, 2/scale, 2/scale), 4/scale, 4/scale)
        # The text of a native 4K reminder can be only a few pixels in a small
        # preview. Keep draggable captions in UI pixels, outside the measured row.
        if not self.live:
            font = self.font()
            metrics = QFontMetrics(font)
            p.setFont(font)
            p.scale(1/scale, 1/scale)
            for group in self.draw_order():
                x, y, width, height = [v*scale for v in self.groups[group]]
                title = NAMES[group]
                tw, th = metrics.horizontalAdvance(title)+25, metrics.height()+6
                tx = max(0, min(x, w*scale-tw))
                ty = y-th-5 if y >= th+5 else y+height+5
                rect = QRectF(tx, ty, tw, th)
                if any(rect.intersects(QRectF(*(n*scale for n in area)))
                       for area in self.groups.values()):
                    continue
                self.handles[group] = rect.translated(left, top)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#186486" if group == self.group else "#324d65"))
                p.drawRoundedRect(rect, 4, 4)
                p.setPen(QColor("#f2f8ff"))
                p.drawText(rect.adjusted(16, 0, 0, 0), Qt.AlignVCenter, title)
                for dx in (6, 10):
                    for dy in (-4, 0, 4):
                        p.drawPoint(round(tx + dx), round(ty + th/2 + dy))
        p.end()

    def draw_order(self):
        return sorted(self.groups, key=lambda key: key == self.group)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        x, y = self.point(event.pos())
        pad = 5 / self.transform()[0]
        for key in reversed(self.draw_order()):
            box = QRectF(*self.groups[key]).adjusted(-pad, -pad, pad, pad)
            if box.contains(x, y) or self.handles.get(key, QRectF()).contains(event.localPos()):
                if self.group != key:
                    self.source = key
                left, top = self.groups[key][:2]
                self.drag = x-left, y-top
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
                self.changed.emit()
                break

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.LeftButton:
            x, y = self.point(event.pos())
            self.place(x-self.drag[0], y-self.drag[1])

    def mouseReleaseEvent(self, event):
        if self.drag is not None and event.button() == Qt.LeftButton:
            x, y = self.point(event.pos())
            target = x-self.drag[0], y-self.drag[1]
            if target != self.groups[self.group][:2]:
                self.place(*target)
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)

    def keyPressEvent(self, event):
        delta = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                 Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(event.key())
        if not delta:
            return super().keyPressEvent(event)
        step = 10 if event.modifiers() & Qt.ShiftModifier else 1
        x, y = self.groups[self.group][:2]
        self.place(x + delta[0]*step, y + delta[1]*step)

class AlertLayoutEditor(QWidget):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.overlay = None
        self.closing = False
        self.original = deepcopy(settings.current_config.get("ALERT_LAYOUT", {}))
        self.legacy = layout.legacy_positions(settings.current_config)
        self.initial = layout.normalize(self.original)
        self._label = OutlinedLabel(parent=self)
        self._label.hide()
        self._label.setOutlineWidth(2)
        self.canvas = LayoutCanvas(deepcopy(self.initial), self.legacy, self.samples())
        self.canvas.setMinimumHeight(200)
        self.frame = None
        self._opened = False
        self._build()
        self.canvas.changed.connect(self.sync)
        self.sync()
        if not layout.supported(self.original):
            self.setEnabled(False)
            self.hint.setText("当前布局版本无法编辑，保存其他设置将保留原布局。")

    def samples(self):
        def value(key):
            entry = self.settings.widgets.get(key)
            if entry:
                widget = entry["widget"]
                if entry["type"] == "spin":
                    return widget.value()
                if entry["type"] in ("line", "color"):
                    return widget.text()
            return self.settings.current_config.get(key, getattr(config, key))

        def sample(text, color, prefix, icon=None):
            line = prefix in ("TOAST", "MUTATOR_ALERT")
            offset = "MUTATOR" if prefix == "MUTATOR_ALERT" else prefix
            return render_alert(self._label, text, color, value(prefix + "_FONT_SIZE"),
                                value(prefix + ("_LINE_HEIGHT" if line else "_HEIGHT")),
                                value(offset + "_VERTICAL_OFFSET"), icon)

        return {
            "map": sample("15 秒后 · 敌方进攻", value("MAP_ALERT_NORMAL_COLOR"), "TOAST"),
            "countdown": sample("自定义倒计时  01:20", value("COUNTDOWN_DISPLAY_COLOR"), "TOAST"),
            "mutator": sample("突变因子  00:28", value("MUTATOR_NORMAL_COLOR"),
                              "MUTATOR_ALERT", "AggressiveDeployment.png"),
            "supply": sample(value("SUPPLY_ALERT_TEXT") or "建造补给",
                             value("SUPPLY_ALERT_COLOR_ONE"), "SUPPLY_ALERT"),
            "artifact": sample(value("ARTIFACT_ALERT_TEXT") or "神器已经就绪",
                               value("ARTIFACT_ALERT_COLOR"), "ARTIFACT_ALERT",
                               get_resources_dir("icons", "Artifact.jpg")),
            "enemy_composition": sample("帝国战斗群", "white", "ARTIFACT_ALERT"),
            "map_variant": render_alert(self._label, "往日神庙 · 分支 B", "white", 20, 40, -7),
        }

    def _build(self):
        outer = QVBoxLayout(self)
        top = QHBoxLayout()
        outer.addLayout(top)
        top.addWidget(QLabel("预览背景"))
        self.resolution = ThemedComboBox()
        for w, h in ((1920, 1080), (2560, 1440), (3840, 2160)):
            self.resolution.addItem(f"模拟  {w} × {h}", (w, h))
        self.resolution.currentIndexChanged.connect(self.change_size)
        top.addWidget(self.resolution)
        self.multi = QCheckBox("多条示例")
        self.multi.setChecked(True)
        self.multi.toggled.connect(self.set_multiple)
        top.addWidget(self.multi)
        top.addStretch()
        self.live = QPushButton("实景调整")
        self.live.setObjectName("accentButton")
        self.live.clicked.connect(self.start_overlay)
        top.addWidget(self.live)
        outer.addWidget(self.canvas, 1)
        self.hint = QLabel()
        self.hint.setProperty("uiRole", "hint")
        self.hint.setWordWrap(True)
        outer.addWidget(self.hint)

        controls = QHBoxLayout()
        outer.addLayout(controls)
        left = QGridLayout()
        controls.addLayout(left, 1)
        self.selection = ThemedComboBox()
        for key, title in NAMES.items():
            self.selection.addItem(title, key)
        self.selection.currentIndexChanged.connect(self.select_item)
        left.addWidget(QLabel("调整对象"), 0, 0)
        left.addWidget(self.selection, 0, 1, 1, 2)
        self.follow = QCheckBox()
        self.follow.toggled.connect(self.canvas.set_follow)
        left.addWidget(self.follow, 0, 3, 1, 2)
        self.x_pos, self.y_pos = ThemedSpinBox(), ThemedSpinBox()
        for col, name, spin in ((0, "左侧 X", self.x_pos), (2, "顶部 Y", self.y_pos)):
            left.addWidget(QLabel(name), 1, col)
            left.addWidget(spin, 1, col+1)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(self.edit_position)
        self.reset = QPushButton("重置当前组")
        self.reset.clicked.connect(self.reset_group)
        left.addWidget(self.reset, 1, 4)
        self.automatic = QCheckBox("自动锚点")
        self.automatic.toggled.connect(self.toggle_auto)
        left.addWidget(self.automatic, 2, 0, 1, 2)
        self.distance = QLabel()
        left.addWidget(self.distance, 2, 2, 1, 3)
        anchors = QGridLayout()
        controls.addLayout(anchors)
        self.buttons = []
        for i, name in enumerate(ANCHOR_NAMES):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setToolTip("以" + name + "为固定参照，保持当前位置")
            button.clicked.connect(lambda _, index=i: self.set_anchor(layout.ANCHORS[index]))
            anchors.addWidget(button, i//3, i%3)
            self.buttons.append(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def showEvent(self, event):
        super().showEvent(event)
        if self.closing:
            return
        self.canvas.samples = self.samples()
        was_frame = self.resolution.currentData() == "frame"
        first = not self._opened
        self._opened = True
        self.frame = preview_frame()
        self.resolution.blockSignals(True)
        if self.resolution.itemData(0) == "frame":
            self.resolution.removeItem(0)
        if self.frame:
            w, h = self.frame[1]
            self.resolution.insertItem(0, f"最近截图  {w} × {h}", "frame")
            if first or was_frame:
                self.resolution.setCurrentIndex(0)
        self.resolution.blockSignals(False)
        self.change_size()

    def change_size(self):
        if self.closing:
            return
        choice = self.resolution.currentData()
        if choice == "frame" and self.frame:
            self.canvas.background, self.canvas.screen_size = self.frame
        else:
            self.canvas.background = None
            self.canvas.screen_size = choice or (1920, 1080)
        self.canvas.reflow()

    def open_group(self, source):
        if self.closing:
            return
        self.settings.tabs.setCurrentWidget(self)
        self.canvas.source = source
        self.canvas.reflow()
        self.canvas.setFocus()

    def set_multiple(self, checked):
        self.canvas.multiple = checked
        self.canvas.reflow()

    def select_item(self):
        self.canvas.source = self.selection.currentData()
        self.canvas.reflow()

    def sync(self):
        if self.closing:
            return
        canvas = self.canvas
        source, group = canvas.source, canvas.group
        rule = canvas.rule
        controls = (self.selection, self.follow, self.automatic, self.x_pos, self.y_pos)
        for control in controls:
            control.blockSignals(True)
        self.selection.setCurrentIndex(self.selection.findData(source))
        parent = layout.FOLLOW.get(source)
        self.follow.setVisible(parent is not None)
        if parent:
            self.follow.setText("跟随" + NAMES[parent])
            self.follow.setChecked(source != group)
        self.automatic.setChecked(rule["anchor_mode"] == "auto")
        i = layout.ANCHORS.index(rule["anchor"])
        for index, button in enumerate(self.buttons):
            button.setChecked(index == i)
            button.setStyleSheet("background:#276690; color:white;" if index == i else "")
        self.distance.setText(f"{ANCHOR_NAMES[i]}   ΔX {rule['dx']:+d}   ΔY {rule['dy']:+d}")
        x, y, w, h = canvas.groups[group]
        sw, sh = canvas.screen_size
        for spin, coord, span in ((self.x_pos, x, sw), (self.y_pos, y, sh)):
            spin.setRange(0, span-1)
            spin.setValue(coord)
        for control in controls:
            control.blockSignals(False)
        if not self.isEnabled():
            return
        info = "示例超出画面，请调整字号或行高。" if w > sw or h > sh else (
            "拖动示例或用方向键微调，按住 Shift 每次移动 10 像素。")
        self.hint.setText(f"正在调整「{NAMES[group]}」  {info}  点击九宫格可固定锚点。")

    def edit_position(self):
        self.canvas.place(self.x_pos.value(), self.y_pos.value())

    def toggle_auto(self, checked):
        self.set_anchor("auto" if checked else self.canvas.rule["anchor"])

    def set_anchor(self, mode):
        self.canvas.place(*self.canvas.groups[self.canvas.group][:2], mode=mode)

    def reset_group(self):
        group = self.canvas.group
        if group in layout.FOLLOW:
            self.canvas.draft["positions"].pop(group, None)
            self.canvas.set_follow(True)
        else:
            self.canvas.draft["positions"][group] = layout.defaults()["positions"][group]
            self.canvas.reflow()

    def values(self):
        draft = self.canvas.draft
        values = self.legacy.copy()
        values["ALERT_LAYOUT"] = deepcopy(self.original if draft == self.initial else draft)
        for group, prefix in layout.OFFSETS.items():
            if (group in self.canvas.groups and
                    draft["positions"].get(group) != self.initial["positions"].get(group)):
                x, y = self.canvas.groups[group][:2]
                values[prefix + "_OFFSET_X"] = x
                values[prefix + "_OFFSET_Y"] = y
        return values

    def change_summary(self):
        return "、".join(NAMES[key] for key in NAMES if any(
            self.canvas.draft[section].get(key) != self.initial[section].get(key)
            for section in ("follow", "positions")))

    def start_overlay(self):
        if self.closing or self.overlay is not None:
            return
        from src.settings_window.alert_layout_overlay import AlertLayoutOverlay, client_rect
        rect = client_rect()
        if not rect:
            self.hint.setText("未找到可见的 SC2 窗口。请启动或还原游戏，也可以继续使用模拟画面。")
            return
        canvas = self.canvas
        settings = self.settings
        overlay = AlertLayoutOverlay(settings, canvas, rect)
        self.overlay = overlay
        opacity = settings.windowOpacity()
        try:
            settings.setWindowOpacity(0)
            result = overlay.exec_()
            if (result == QDialog.Accepted and not self.closing
                    and not sip.isdeleted(overlay) and not sip.isdeleted(canvas)):
                canvas.draft = overlay.canvas.draft
                canvas.source = overlay.canvas.source
                canvas.reflow()
        finally:
            self.overlay = None
            if not sip.isdeleted(overlay):
                overlay.timer.stop()
                overlay.canvas.release_images()
                overlay.deleteLater()
            if not self.closing and not sip.isdeleted(settings) and not sip.isdeleted(canvas):
                settings.setWindowOpacity(opacity)
                settings.raise_()
                settings.activateWindow()
                canvas.setFocus()

    def shutdown(self):
        """End this settings session once, even inside the live dialog's event loop."""
        if self.closing:
            return
        self.closing = True
        if self.overlay is not None and not sip.isdeleted(self.overlay):
            self.overlay.reject()
        self.frame = None
        self.canvas.release_images()
        self._label.setText("")  # OutlinedLabel invalidates its cached pixmap.
        self.settings = None

    def stop_overlay(self, closing=False):
        if self.closing:
            return
        if closing:
            settings = self.settings
            self.shutdown()
            if not sip.isdeleted(settings):
                settings.reject()
            return
        # Game reset keeps the editor and its draft usable.
        if self.overlay is not None and not sip.isdeleted(self.overlay):
            self.overlay.reject()
        if self.frame is not None:
            self.frame = None
            blocked = self.resolution.blockSignals(True)
            self.resolution.removeItem(0)
            self.resolution.blockSignals(blocked)
            self.change_size()
