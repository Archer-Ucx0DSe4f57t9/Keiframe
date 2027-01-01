"""Run from the repository root: python -m tools.research_catalog"""

import json
import math
import sqlite3
import sys
from pathlib import Path

import cv2
import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets as qt

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.game_readers.commander_catalog import COMMANDERS
from src.game_readers.research_queue_icons import extract_queue_icons
from src.utils.fileutil import get_project_root
from tools.research_catalog.batch import BatchDialog, run_scan
from tools.research_catalog.scan import VIDEO_EXTENSIONS
from tools.research_catalog.suggest import suggestions
from tools.research_catalog.widgets import fill_presets, filter_presets, pixmap, seconds_box


def research_presets(commander, times):
    if commander is None:
        return {}
    name = commander.canonical_en
    presets = times[name].copy()
    levels = (120, 140, 160, 180, 200) if name == "Tychus" else (160, 190, 220)
    kinds = ("攻击", "防御", "护盾") if commander.race == "Protoss" else ("攻击", "防御")
    for kind in kinds:
        for level, seconds in enumerate(levels, 1):
            presets[f"{kind} {level} 级"] = seconds
    return presets


def button(text, action, layout):
    widget = qt.QPushButton(text)
    widget.clicked.connect(action)
    layout.addWidget(widget)
    return widget


class ImportWindow(qt.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("科技图标库 · 离线批量录入")
        self.catalog = None
        self.source = None
        self.samples = []
        self.auto_rows = {}
        self.video = None
        self.video_fps = 0.0
        self.dirty = False
        layout = qt.QVBoxLayout(self)
        files = qt.QHBoxLayout()
        layout.addLayout(files)
        button("打开截图 / 录像", self.open_source, files)
        files.addWidget(qt.QLabel("录像秒"))
        self.video_seconds = qt.QDoubleSpinBox()
        self.video_seconds.setDecimals(3)
        self.video_seconds.setEnabled(False)
        self.video_seconds.setToolTip("按录像帧率换算到最近帧，不是游戏内时间")
        files.addWidget(self.video_seconds)
        files.addWidget(qt.QLabel("录像帧（从 0 起）"))
        self.frame_number = qt.QSpinBox()
        files.addWidget(self.frame_number)
        self.video_seconds.valueChanged.connect(self.seconds_to_frame)
        self.frame_number.valueChanged.connect(self.frame_to_seconds)
        self.take = button("读取此帧", self.read_frame, files)
        self.take.setEnabled(False)
        self.frame_number.setEnabled(False)
        self.source_label = qt.QLabel("请打开完整 16:9 游戏画面，选择单选建筑、队列无遮挡的帧。")
        layout.addWidget(self.source_label)
        self.preview = qt.QLabel()
        layout.addWidget(self.preview)
        metadata = qt.QHBoxLayout()
        layout.addLayout(metadata)
        self.times = json.loads(Path(__file__).with_name("research_times.json").read_text(encoding="utf-8"))
        self.commander = qt.QComboBox()
        self.commander.addItem("选择指挥官")
        for commander in COMMANDERS:
            self.commander.addItem(f"{commander.display_zh} · {commander.canonical_en}", commander)
        self.commander.setToolTip("按指挥官预识别新裁片并筛选预设，切换指挥官时请另选对应图库")
        self.commander.currentIndexChanged.connect(self.refresh_presets)
        metadata.addWidget(self.commander)
        metadata.addWidget(qt.QLabel("本批所属建筑"))
        self.building = qt.QLineEdit()
        self.building.textEdited.connect(self.mark_dirty)
        metadata.addWidget(self.building)
        self.bulk = seconds_box(60)
        metadata.addWidget(self.bulk)
        button("游戏秒 → 勾选项", self.apply_duration, metadata)
        self.table = qt.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["录入 / 槽位", "裁片", "科技名称（含等级）", "研发时间（游戏秒）", "科技预设"])
        self.table.horizontalHeader().moveSection(4, 2)
        self.table.setColumnWidth(4, 170)
        self.table.setColumnWidth(3, 150)
        self.table.horizontalHeader().setSectionResizeMode(2, qt.QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.itemChanged.connect(self.mark_dirty)
        self.table.itemChanged.connect(self.filter_choices)
        layout.addWidget(self.table)
        storage = qt.QHBoxLayout()
        layout.addLayout(storage)
        button("选择 / 新建图库", self.choose_catalog, storage)
        scan = qt.QPushButton("批量扫描录像")
        menu = qt.QMenu(scan)
        menu.addAction("选择录像（可多选）", lambda: self.scan_videos(False))
        menu.addAction("选择录像文件夹", lambda: self.scan_videos(True))
        scan.setMenu(menu)
        scan.setToolTip("请先选择指挥官和对应图库，每批只扫描同一指挥官的录像")
        storage.addWidget(scan)
        button("查看图库 / 改时长", self.show_catalog, storage)
        button("保存勾选项", self.save, storage)
        self.status = qt.QLabel("尚未选择图库。未勾选的槽位不会保存。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.resize(920, 680)

    def refresh_presets(self):
        commander = self.commander.currentData()
        presets = research_presets(commander, self.times)
        for row in range(self.table.rowCount()):
            picker = self.table.cellWidget(row, 4)
            fill_presets(picker, presets, "先选指挥官" if not presets else
                         "通用攻防预设" if not self.times[commander.canonical_en] else "选择科技…")

        dirty = self.dirty
        for r, (name, seconds, original) in self.auto_rows.items():
            item = self.table.item(r, 2)
            duration = self.table.cellWidget(r, 3)
            if item.text() == name and duration.value() == seconds:
                item.setText("")
                duration.setValue(original)
        self.auto_rows.clear()
        if commander:
            images = ((r, cv2.imdecode(np.frombuffer(self.samples[r], np.uint8), cv2.IMREAD_COLOR))
                      for r in self.checked_rows() if not self.table.item(r, 2).text())
            manual = {self.table.item(r, 2).text().strip() for r in self.checked_rows()}
            for r, name in suggestions(commander.canonical_en, images).items():
                if name in presets and name not in manual:
                    duration = self.table.cellWidget(r, 3)
                    self.auto_rows[r] = name, presets[name], duration.value()
                    self.table.item(r, 2).setText(name)
                    duration.setValue(presets[name])
        self.dirty = dirty
        self.filter_choices()

    def filter_choices(self):
        filter_presets([(self.table.cellWidget(r, 4), self.table.item(r, 2).text().strip(),
                         bool(self.table.item(r, 0).checkState())) for r in range(len(self.samples))])

    def scan_videos(self, folder):
        commander = self.commander.currentData()
        if commander is None:
            qt.QMessageBox.information(self, "批量扫描", "请先选择指挥官，并确认使用该指挥官的图库。")
            return
        if self.catalog is None and not self.choose_catalog():
            return
        initial = str(self.source.parent) if self.source else get_project_root()
        title = f"选择{commander.display_zh}的录像 · {Path(self.catalog.path).name}"
        if folder:
            directory = qt.QFileDialog.getExistingDirectory(self, title, initial)
            if not directory:
                return
            try:
                paths = sorted(p for p in Path(directory).iterdir()
                               if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
            except OSError as error:
                qt.QMessageBox.warning(self, "无法读取目录", str(error))
                return
            if not paths:
                qt.QMessageBox.information(self, "没有录像", "所选文件夹中没有支持的录像。")
                return
        else:
            formats = " ".join("*" + ext for ext in VIDEO_EXTENSIONS)
            files, _ = qt.QFileDialog.getOpenFileNames(self, title, initial, f"录像 ({formats})")
            if not files:
                return
            paths = list(map(Path, files))
        result = run_scan(self, paths, self.catalog.path, commander.canonical_en)
        if result is None:
            return
        if result.warnings:
            qt.QMessageBox.warning(self, "扫描提示", "\n".join(result.warnings))
        if not result.groups:
            qt.QMessageBox.information(self, "扫描完成", "未发现连续两帧稳定的单选研发图标。")
            return
        dialog = BatchDialog(self, result, self.catalog, commander.display_zh,
                             research_presets(commander, self.times))
        if dialog.exec_():
            self.status.setText(f"批量保存 {dialog.saved} 项 · {self.catalog.path}")
        dialog.deleteLater()

    def apply_preset(self, row, index):
        if index <= 0:
            return
        picker = self.table.cellWidget(row, 4)
        name, seconds = picker.itemData(index)
        self.table.item(row, 2).setText(name)
        self.table.cellWidget(row, 3).setValue(seconds)
        picker.setCurrentIndex(0)

    def mark_dirty(self, *_):
        self.dirty = bool(self.samples)

    def may_discard(self):
        return not self.dirty or qt.QMessageBox.question(
            self, "未保存的录入", "放弃当前帧未保存的编辑？", defaultButton=qt.QMessageBox.No
        ) == qt.QMessageBox.Yes

    def open_source(self):
        path, _ = qt.QFileDialog.getOpenFileName(
            self, "选择截图或录像", str(self.source.parent) if self.source else get_project_root(),
            "截图或录像 (*.png *.jpg *.jpeg *.bmp *.webp *.mp4 *.mkv *.avi *.mov)"
        )
        if not path or not self.may_discard():
            return
        source = Path(path)
        capture = None
        try:
            if source.suffix.lower() in VIDEO_EXTENSIONS:
                capture = cv2.VideoCapture(path)
                success, frame = capture.read()
                if not success:
                    raise ValueError("无法读取录像首帧")
            else:
                frame = cv2.imdecode(np.fromfile(source, np.uint8), cv2.IMREAD_COLOR)
            self.load_frame(frame)
        except (ValueError, OSError, cv2.error) as error:
            if capture is not None:
                capture.release()
            qt.QMessageBox.warning(self, "读取失败", str(error))
            return
        if self.video is not None:
            self.video.release()
        self.source, self.video = source, capture
        count = capture.get(cv2.CAP_PROP_FRAME_COUNT) if capture is not None else 0
        fps = capture.get(cv2.CAP_PROP_FPS) if capture is not None else 0
        self.video_fps = fps if math.isfinite(fps) and fps > 0 and count > 0 else 0.0
        last_frame = max(0, int(count) - 1) if math.isfinite(count) else 0
        self.frame_number.setRange(0, last_frame)
        self.frame_number.setValue(0)
        self.video_seconds.setRange(0, last_frame / self.video_fps if self.video_fps else 0)
        self.video_seconds.setValue(0)
        self.video_seconds.setEnabled(bool(self.video_fps))
        self.frame_number.setEnabled(capture is not None)
        self.take.setEnabled(capture is not None)
        self.source_label.setText(source.name + (" · 帧 0" if capture is not None else ""))

    def seconds_to_frame(self, seconds):
        if self.video_fps:
            with QtCore.QSignalBlocker(self.frame_number):
                self.frame_number.setValue(math.floor(seconds * self.video_fps + 0.5))

    def frame_to_seconds(self, number):
        if self.video_fps:
            with QtCore.QSignalBlocker(self.video_seconds):
                self.video_seconds.setValue(number / self.video_fps)

    def read_frame(self):
        if self.video is None or not self.may_discard():
            return
        number = self.frame_number.value()
        if self.video.set(cv2.CAP_PROP_POS_FRAMES, number):
            success, frame = self.video.read()
            if success:
                self.load_frame(frame)
                self.source_label.setText(f"{self.source.name} · 帧 {number}")
                return
        qt.QMessageBox.warning(self, "读取失败", "无法解码此帧，仍显示上一张裁片。")

    def load_frame(self, frame):
        panel, icons = extract_queue_icons(frame)
        self.preview.setPixmap(pixmap(panel))
        blocker = QtCore.QSignalBlocker(self.table)
        self.samples = []
        self.auto_rows.clear()
        self.table.setRowCount(0)
        for row, icon in enumerate(icons):
            self.table.insertRow(row)
            slot = qt.QTableWidgetItem("队首" if not row else f"等待 {row}")
            slot.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            slot.setCheckState(QtCore.Qt.Checked if icon.suggested else QtCore.Qt.Unchecked)
            self.table.setItem(row, 0, slot)
            thumb = qt.QLabel()
            thumb.setPixmap(pixmap(icon.image))
            self.table.setCellWidget(row, 1, thumb)
            self.table.setItem(row, 2, qt.QTableWidgetItem(""))
            duration = seconds_box(self.bulk.value())
            duration.valueChanged.connect(self.mark_dirty)
            self.table.setCellWidget(row, 3, duration)
            picker = qt.QComboBox()
            picker.activated.connect(lambda index, r=row: self.apply_preset(r, index))
            self.table.setCellWidget(row, 4, picker)
            self.table.setRowHeight(row, 50)
            self.samples.append(cv2.imencode(".png", icon.image)[1].tobytes())
        blocker.unblock()
        self.refresh_presets()
        self.dirty = False

    def checked_rows(self):
        return [row for row in range(len(self.samples))
                if self.table.item(row, 0).checkState() == QtCore.Qt.Checked]

    def apply_duration(self):
        for row in self.checked_rows():
            self.table.cellWidget(row, 3).setValue(self.bulk.value())

    def choose_catalog(self):
        if self.catalog is None:
            initial_path = Path(get_project_root()) / "resources" / "templates" / "icons_topRight"
            try:
                initial_path.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                qt.QMessageBox.warning(self, "无法打开默认目录", f"{error}\n请另选图库位置。")
                initial_path = Path(get_project_root())
        else:
            initial_path = self.catalog.path
        path, _ = qt.QFileDialog.getSaveFileName(
            self, "选择已有或新建指挥官图库", str(initial_path), "科技图标库 (*.sc2icons)",
            options=qt.QFileDialog.DontConfirmOverwrite
        )
        if not path:
            return False
        try:
            self.catalog = ResearchCatalog(path)
        except (sqlite3.Error, ValueError) as error:
            qt.QMessageBox.warning(self, "无法打开图库", str(error))
            return False
        self.status.setText(f"当前图库：{path}")
        return True

    def collect_entries(self):
        entries = []
        for row in self.checked_rows():
            name = self.table.item(row, 2).text().strip()
            if not name or not self.building.text().strip():
                raise ValueError("请填写所属建筑，并为每个勾选项填写科技名称（含等级）")
            entries.append(ResearchEntry(self.building.text().strip(), name,
                                         self.table.cellWidget(row, 3).value(), self.samples[row]))
        if not entries:
            raise ValueError("请先读取截图并勾选要录入的图标")
        return entries

    def save(self):
        try:
            entries = self.collect_entries()
            if self.catalog is None and not self.choose_catalog():
                return
            known = {(entry.building, entry.name) for entry in self.catalog.entries()}
            reused = sorted({entry.name for entry in entries if (entry.building, entry.name) in known})
            if reused and qt.QMessageBox.question(
                self, "复用已有科技", "以下科技已存在，追加裁片（相同样本跳过），不覆盖时长？\n"
                + "、".join(reused), defaultButton=qt.QMessageBox.No
            ) != qt.QMessageBox.Yes:
                return
            self.catalog.save(entries)
            self.dirty = False
            self.status.setText(f"已保存 {len(entries)} 个勾选项（相同样本不重复写入）：{self.catalog.path}")
        except (ValueError, sqlite3.Error) as error:
            qt.QMessageBox.warning(self, "未保存本批", str(error))

    def show_catalog(self):
        if self.catalog is None and not self.choose_catalog():
            return
        try:
            entries = self.catalog.entries()
        except sqlite3.Error as error:
            qt.QMessageBox.warning(self, "无法读取图库", str(error))
            return
        dialog = qt.QDialog(self)
        dialog.setWindowTitle("图库 · 选择一个样本可修改该科技的时长")
        layout = qt.QVBoxLayout(dialog)
        listing = qt.QListWidget()
        listing.setIconSize(QtCore.QSize(48, 48))
        layout.addWidget(listing)
        for entry in entries:
            thumb = QtGui.QPixmap()
            thumb.loadFromData(entry.png, "PNG")
            listing.addItem(qt.QListWidgetItem(QtGui.QIcon(thumb),
                            f"{entry.building} / {entry.name}　{entry.seconds} 游戏秒"))

        def edit():
            row = listing.currentRow()
            if row < 0:
                return
            entry = entries[row]
            seconds, ok = qt.QInputDialog.getInt(dialog, entry.name, "新的游戏秒（所有样本）",
                                                  entry.seconds, 1, 86400)
            if ok:
                try:
                    self.catalog.change_seconds(entry.building, entry.name, seconds)
                    dialog.accept()
                except sqlite3.Error as error:
                    qt.QMessageBox.warning(dialog, "未保存", str(error))

        button("修改选中科技的时长", edit, layout)
        dialog.resize(480, 400)
        dialog.exec_()

    def closeEvent(self, event):
        if not self.may_discard():
            event.ignore()
            return
        if self.video is not None:
            self.video.release()
        super().closeEvent(event)


if __name__ == "__main__":
    application = qt.QApplication(sys.argv)
    window = ImportWindow()
    window.show()
    sys.exit(application.exec_())
