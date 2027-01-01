"""Cancellable video scan and grouped annotation dialog."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3

import cv2
from PyQt5 import QtCore, QtWidgets as qt

from src.db.research_icon_catalog import ResearchEntry
from tools.research_catalog.scan import Candidate, scan_recordings
from tools.research_catalog.suggest import suggestions
from tools.research_catalog.widgets import fill_presets, filter_presets, pixmap, repeatable, seconds_box


class ScanThread(QtCore.QThread):
    progress = QtCore.pyqtSignal(int, int, int)

    def __init__(self, paths, catalog_path, commander):
        super().__init__()
        self.commander = commander
        self.paths = paths
        self.catalog_path = catalog_path
        self.result = self.error = None

    def run(self):
        try:
            self.result = scan_recordings(self.paths, self.catalog_path, self.progress.emit,
                                          self.isInterruptionRequested)
            if self.commander and not self.isInterruptionRequested():
                pending = [icon for group in self.result.groups for icon in group.icons if not icon.known]
                images = ((i, icon.image) for i, icon in enumerate(pending))
                for i, name in suggestions(self.commander, images).items():
                    pending[i].suggestion = name
        except Exception as error:
            self.error = str(error)


def run_scan(parent, paths, catalog_path, commander=None):
    worker = ScanThread(paths, catalog_path, commander)
    progress = qt.QProgressDialog("正在加载图库和文字识别模型…", "取消扫描", 0, 1000, parent)
    progress.setWindowTitle("批量扫描录像")
    progress.setMinimumWidth(480)
    progress.setAutoClose(False)
    progress.setAutoReset(False)

    def update(index, number, total):
        progress.setLabelText(f"{index + 1} / {len(paths)}　{paths[index].name}\n"
                              f"第 {number} 帧 / {total or '未知'}")
        progress.setValue(min(1000, int(1000 * (index + number / max(1, total)) / len(paths))))

    worker.progress.connect(update)
    worker.finished.connect(progress.accept)
    worker.start()
    try:
        accepted = progress.exec_()
    finally:
        worker.requestInterruption()
        worker.wait()
        progress.deleteLater()
    if not accepted:
        return None
    if worker.error is not None:
        qt.QMessageBox.warning(parent, "扫描失败", worker.error)
        return None
    return worker.result


@dataclass
class AnnotationRow:
    candidate: Candidate
    building: qt.QLineEdit
    check: qt.QTableWidgetItem
    name: qt.QLineEdit
    seconds: qt.QSpinBox
    picker: qt.QComboBox


class BatchDialog(qt.QDialog):
    def __init__(self, parent, scanner, catalog, commander, presets):
        super().__init__(parent)
        self.setWindowTitle(f"集中标注 · {commander} · {Path(catalog.path).name}")
        self.resize(940, 780)
        self.scanner = scanner
        self.catalog = catalog
        self.saved = 0
        self.rows = {}
        self.headers = {}
        layout = qt.QVBoxLayout(self)
        info = qt.QHBoxLayout()
        layout.addLayout(info)
        self.summary = qt.QLabel()
        info.addWidget(self.summary, 1)
        self.show_known = qt.QCheckBox("显示已标注图标")
        info.addWidget(self.show_known)
        layout.addWidget(qt.QLabel("请核对建筑和「预识别」项，可改名或取消勾选。选择预设或输入名称后自动勾选。"))
        self.table = qt.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["录入 / 槽位", "图标", "科技预设", "科技名称（含等级）", "游戏秒"])
        self.table.verticalHeader().hide()
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(1, 66)
        self.table.setColumnWidth(2, 215)
        self.table.horizontalHeader().setSectionResizeMode(3, qt.QHeaderView.Stretch)
        self.table.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(qt.QAbstractItemView.SingleSelection)
        layout.addWidget(self.table, 1)
        self.source = qt.QLabel()
        self.preview = qt.QLabel()
        self.preview.setAlignment(QtCore.Qt.AlignCenter)
        layout.addWidget(self.source)
        layout.addWidget(self.preview)
        footer = qt.QDialogButtonBox(qt.QDialogButtonBox.Close)
        footer.button(qt.QDialogButtonBox.Close).setText("关闭")
        footer.rejected.connect(self.reject)
        # AcceptRole would make Return in any line editor save and close the batch.
        self.submit = footer.addButton("保存勾选并关闭", qt.QDialogButtonBox.ActionRole)
        self.submit.clicked.connect(self.save)
        for button in footer.buttons():
            button.setAutoDefault(False)
        layout.addWidget(footer)
        for group in scanner.groups:
            self.add_group(group, presets)
        self.show_known.toggled.connect(self.refresh)
        self.table.currentCellChanged.connect(self.preview_row)
        self.table.itemChanged.connect(self.update_count)
        self.refresh()

    def add_group(self, group, presets):
        header = self.table.rowCount()
        self.table.insertRow(header)
        self.table.setSpan(header, 0, 1, 5)
        bar = qt.QWidget()
        layout = qt.QHBoxLayout(bar)
        layout.setContentsMargins(6, 2, 6, 2)
        title = qt.QLabel()
        title.setPixmap(pixmap(group.icons[0].panel[14:43, 415:]))
        layout.addWidget(title)
        layout.addWidget(qt.QLabel("所属建筑"))
        building = qt.QLineEdit(group.name)
        building.setPlaceholderText("按左侧标题填写建筑")
        layout.addWidget(building, 1)
        if group.review:
            layout.addWidget(qt.QLabel("请确认是研发队列"))
        self.table.setCellWidget(header, 0, bar)
        self.table.setRowHeight(header, 40)
        self.headers[header] = building
        building.editingFinished.connect(lambda: self.recheck(building))
        for candidate in group.icons:
            index = self.table.rowCount()
            self.table.insertRow(index)
            check = qt.QTableWidgetItem("队首" if not candidate.slot else f"等待 {candidate.slot}")
            check.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable |
                           QtCore.Qt.ItemIsUserCheckable)
            check.setCheckState(QtCore.Qt.Unchecked)
            self.table.setItem(index, 0, check)
            thumb = qt.QLabel()
            thumb.setAlignment(QtCore.Qt.AlignCenter)
            thumb.setPixmap(pixmap(candidate.image))
            self.table.setCellWidget(index, 1, thumb)
            picker = qt.QComboBox()
            fill_presets(picker, presets, "选择科技…")
            self.table.setCellWidget(index, 2, picker)
            name = qt.QLineEdit()
            seconds = seconds_box(60)
            self.table.setCellWidget(index, 3, name)
            self.table.setCellWidget(index, 4, seconds)
            self.table.setRowHeight(index, 54)
            row = AnnotationRow(candidate, building, check, name, seconds, picker)
            self.rows[index] = row
            if candidate.suggestion in presets:
                name.setText(candidate.suggestion)
                seconds.setValue(presets[candidate.suggestion])
                check.setText(check.text() + " · 预识别")
                check.setCheckState(QtCore.Qt.Checked)
                name.textChanged.connect(lambda _, item=check: item.setText(item.text().split(" · ")[0]))
            name.textChanged.connect(lambda text, r=row: r.check.setCheckState(
                QtCore.Qt.Checked if text.strip() else QtCore.Qt.Unchecked))
            name.textChanged.connect(self.update_count)
            picker.activated.connect(lambda i, r=row, p=picker: self.preset(r, p, i))

    def preset(self, row, picker, index):
        if index > 0:
            name, seconds = picker.itemData(index)
            row.name.setText(name)
            row.seconds.setValue(seconds)
            row.check.setCheckState(QtCore.Qt.Checked)
            picker.setCurrentIndex(0)

    def recheck(self, building):
        for row in self.rows.values():
            if row.building is building:
                row.candidate.known = self.scanner.match(row.candidate.image, building.text())
        self.refresh()

    def refresh(self):
        visible = []
        buildings = set()
        for index, row in self.rows.items():
            known = row.candidate.known
            row.name.setPlaceholderText(f"已标注 · {known.name}" if known else "手填或选择预设")
            hide = bool(known and not self.show_known.isChecked() and not row.name.text()
                        and not row.check.checkState())
            self.table.setRowHidden(index, hide)
            if not hide:
                visible.append(index)
                buildings.add(row.building)
        for index, building in self.headers.items():
            self.table.setRowHidden(index, building not in buildings)
        known = sum(row.candidate.known is not None for row in self.rows.values())
        self.summary.setText(f"{len(self.headers)} 个建筑分组　去重后 {len(self.rows)} 项　"
                             f"已标注 {known} 项　待标注 {len(self.rows) - known} 项")
        if not visible:
            self.preview.clear()
            self.source.setText("没有待标注图标，可勾选「显示已标注图标」核对。")
        else:
            if self.table.currentRow() not in visible:
                self.table.setCurrentCell(visible[0], 0)
            self.preview_row(self.table.currentRow())
        self.update_count()

    def preview_row(self, index):
        if index not in self.rows:
            return
        candidate = self.rows[index].candidate
        self.source.setText(f"{candidate.path.name}　·　第 {candidate.frame} 帧　·　"
                            f"{self.rows[index].check.text()}")
        self.preview.setPixmap(pixmap(candidate.panel))

    def update_count(self):
        selections = [(row.picker, row.name.text().strip(), bool(row.check.checkState()))
                      for row in self.rows.values()]
        filter_presets(selections)
        count = sum(checked for _, _, checked in selections)
        self.submit.setText(f"保存勾选并关闭（{count}）")
        self.submit.setEnabled(count > 0)

    def collect_entries(self):
        entries = []
        seen = set()
        for index, row in self.rows.items():
            if not row.check.checkState():
                continue
            key = (row.building.text().strip(), row.name.text().strip())
            if not all(key) or (key in seen and not repeatable(key[1])):
                self.table.setCurrentCell(index, 0)
                if not all(key):
                    raise ValueError("勾选项必须填写建筑和科技名称。")
                raise ValueError(f"{key[0]} / {key[1]} 在本批出现多次，请核对等级或取消重复勾选。")
            seen.add(key)
            png = cv2.imencode(".png", row.candidate.image)[1].tobytes()
            entries.append(ResearchEntry(*key, row.seconds.value(), png))
        return entries

    def save(self):
        try:
            entries = self.collect_entries()
            existing = {(entry.building, entry.name) for entry in self.catalog.entries()}
            reused = [entry.name for entry in entries if (entry.building, entry.name) in existing]
            if reused and qt.QMessageBox.question(
                self, "复用已有科技", "仅追加样本，不覆盖时长？\n" + "、".join(reused),
                defaultButton=qt.QMessageBox.No
            ) != qt.QMessageBox.Yes:
                return
            self.catalog.save(entries)
        except (ValueError, sqlite3.Error, cv2.error) as error:
            qt.QMessageBox.warning(self, "未保存本批", str(error))
            return
        self.saved = len(entries)
        self.accept()

    def reject(self):
        if any(row.name.text() or row.check.checkState() for row in self.rows.values()):
            if qt.QMessageBox.question(self, "未保存的录入", "放弃本次标注并关闭？",
                                       defaultButton=qt.QMessageBox.No) != qt.QMessageBox.Yes:
                return
        super().reject()
