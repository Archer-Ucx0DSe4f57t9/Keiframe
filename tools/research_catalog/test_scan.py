import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
from PyQt5 import QtCore, QtWidgets as qt
from PyQt5.QtTest import QTest

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.game_readers.research_queue_reader import ResearchQueueReader
from tools.research_catalog.batch import BatchDialog, run_scan
from tools.research_catalog.scan import QueueScanner, scan_recordings
from tools.research_catalog.test_importer import example_frame


def queue_frame():
    frame = example_frame()
    frame[894:909, 915:940] = 190
    frame[954:968, 890:944] = 160
    return frame


def known_entry():
    png = cv2.imencode(".png", queue_frame()[994:1042, 833:881])[1].tobytes()
    return ResearchEntry("锻炉", "已知", 20, png)


def scan_pair(scanner, frame):
    for number in range(2):
        scanner.observe(frame, Path("片段.mp4"), number)


class ScanTests(unittest.TestCase):
    def test_lower_queue_with_grey_background(self):
        frame = queue_frame()
        frame[880:1061] = frame[875:1056].copy()
        frame[889:931, 824:1060] = cv2.max(frame[889:931, 824:1060], (22, 22, 22, 0))
        frame[[934, 993], 836:875] = 60
        ocr = Mock()
        ocr.recognize.side_effect = [["Researching"], ["Tech Lab"]]
        scanner = QueueScanner([], ocr)
        scan_pair(scanner, frame)
        group, = scanner.groups
        self.assertEqual(group.name, "Tech Lab")
        self.assertFalse(group.review)
        self.assertEqual([icon.slot for icon in group.icons], [0, 1])
        for icon in group.icons:
            self.assertTrue((icon.image == icon.image[0, 0]).all())
        entries = [ResearchEntry(group.name, str(icon.slot), 60,
                                 cv2.imencode(".png", icon.image)[1].tobytes())
                   for icon in group.icons]
        self.assertEqual(ResearchQueueReader(entries).read(frame).slots, tuple(entries))

    def test_nova_recordings(self):
        root = os.environ.get("SC2_RECORDINGS_DIR")
        if not root:
            self.skipTest("未指定外部录像目录")
        paths = [Path(root) / "research" / f"SC2_20270101_{tag}.mp4"
                 for tag in ("202318", "202226")]
        if not all(path.is_file() for path in paths):
            self.skipTest("缺少诺娃英文录像")
        with tempfile.TemporaryDirectory() as folder:
            catalog = ResearchCatalog(Path(folder) / "nova.sc2icons")
            result = scan_recordings(paths, catalog.path, Mock(), lambda: False)
            self.assertFalse(result.warnings)
            self.assertEqual({g.name: len(g.icons) for g in result.groups},
                             {"Ghost Academy": 4, "Armory": 6, "Engineering Bay": 7, "Tech Lab": 18})
            self.assertFalse(catalog.entries())

    def test_stability_slot_moves_and_building_scope(self):
        ocr = Mock()
        ocr.recognize.side_effect = [["正在研发"], ["锻炉"], ["另一建筑"]]
        scanner = QueueScanner([known_entry()], ocr)
        frame = queue_frame()
        scanner.observe(frame, Path("片段.mp4"), 0)
        self.assertFalse(scanner.groups)
        scan_pair(scanner, frame)
        head, waiting = scanner.groups[0].icons
        self.assertIsNone(head.known)
        self.assertEqual(waiting.known.name, "已知")
        frame[935:983, 833:881] = frame[994:1042, 833:881] + 3
        frame[994:1042, 833:881] = 0
        scan_pair(scanner, frame)
        self.assertEqual(len(scanner.groups[0].icons), 2)
        frame[894:909, 915:940] = 0
        frame[894:909, 965:985] = 180
        scan_pair(scanner, frame)
        self.assertEqual(len(scanner.groups), 2)
        self.assertIsNone(scanner.groups[1].icons[0].known)

    def test_production_tooltip_and_missing_ocr(self):
        ocr = Mock()
        ocr.recognize.return_value = ["正在折跃"]
        scanner = QueueScanner([], ocr)
        scan_pair(scanner, queue_frame())
        self.assertFalse(scanner.groups)
        scanner = QueueScanner([], None)
        covered = queue_frame()
        covered[885:922, 920:1055] = 60
        scan_pair(scanner, covered)
        self.assertFalse(scanner.groups)
        scan_pair(scanner, queue_frame())
        self.assertTrue(scanner.groups[0].review)
        self.assertEqual(scanner.groups[0].name, "")

    def test_video_boundary_release_and_bad_input(self):
        scanner = QueueScanner([], None)
        capture = Mock()
        capture.get.return_value = 1
        capture.grab.side_effect = [True, False, True, False, False]
        capture.retrieve.return_value = True, queue_frame()
        with patch.object(cv2, "VideoCapture", return_value=capture):
            for path in ("a.mp4", "b.mp4"):
                scanner.scan_video(Path(path), Mock(), lambda: False)
            self.assertFalse(scanner.groups)
            with self.assertRaises(ValueError):
                scanner.scan_video(Path("bad.mp4"), Mock(), lambda: False)
            scanner.scan_video(Path("cancel.mp4"), Mock(), lambda: True)
        self.assertEqual(capture.release.call_count, 4)

    @unittest.skipUnless(os.environ.get("SC2_RECORDINGS_DIR"), "未指定外部录像目录")
    def test_real_scan_and_rescan(self):
        root = Path(os.environ["SC2_RECORDINGS_DIR"])
        paths = [next(root.glob(f"*_{tag}.mp4")) for tag in
                 ("233616", "235546", "000905", "002040", "002239", "002503")]
        with tempfile.TemporaryDirectory() as folder:
            catalog = ResearchCatalog(Path(folder) / "测试.sc2icons")
            scanner = scan_recordings(paths, catalog.path, Mock(), lambda: False)
            self.assertFalse(scanner.warnings)
            self.assertEqual({group.name: len(group.icons) for group in scanner.groups},
                             {"科技实验室": 5, "军械库": 1, "被感染的工程站": 4,
                              "机械研究所": 4, "锻炉": 3, "舰队航标": 4})
            self.assertTrue(all(not group.review for group in scanner.groups))
            self.assertFalse(catalog.entries())
            group = scanner.groups[0]
            catalog.save([ResearchEntry(group.name, str(i), 60,
                                        cv2.imencode(".png", icon.image)[1].tobytes())
                          for i, icon in enumerate(group.icons)])
            again = scan_recordings([paths[0], paths[0]], catalog.path, Mock(), lambda: False)
            icons = [icon for group in again.groups for icon in group.icons]
            self.assertEqual(len(icons), 6)
            self.assertEqual(sum(icon.known is not None for icon in icons), 5)


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def test_filter_preset_correction_and_save(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = ResearchCatalog(Path(folder) / "测试.sc2icons")
            catalog.save([known_entry()])
            ocr = Mock()
            ocr.recognize.side_effect = [["正在研发"], ["锻炉"]]
            scanner = QueueScanner(catalog.entries(), ocr)
            scan_pair(scanner, queue_frame())
            dialog = BatchDialog(None, scanner, catalog, "测试", {"新科技": 90})
            self.assertTrue(dialog.table.isRowHidden(2))
            dialog.show_known.setChecked(True)
            self.assertFalse(dialog.table.isRowHidden(2))
            dialog.show_known.setChecked(False)
            first = dialog.rows[1]
            first.building.setText("另一建筑")
            first.building.editingFinished.emit()
            self.assertFalse(dialog.table.isRowHidden(2))
            first.building.setText("锻炉")
            first.building.editingFinished.emit()
            dialog.table.cellWidget(1, 2).activated.emit(1)
            self.assertEqual(len(dialog.collect_entries()), 1)
            dialog.show()
            QTest.keyClick(first.name, QtCore.Qt.Key_Return)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(len(catalog.entries()), 1)
            dialog.save()
            result = {e.name: e.seconds for e in catalog.entries()}
            self.assertEqual(result, {"已知": 20, "新科技": 90})

    def test_checked_choices_and_repeatable_levels(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = ResearchCatalog(Path(folder) / "test.sc2icons")
            scanner = QueueScanner([], None)
            scan_pair(scanner, queue_frame())
            scanner.groups[0].name = "锻炉"
            scanner.groups[0].icons[0].suggestion = "科技"
            dialog = BatchDialog(None, scanner, catalog, "测试", {"科技": 90, "攻击 1 级": 160})
            first, second = dialog.rows[1], dialog.rows[2]
            self.assertEqual(first.seconds.value(), 90)
            self.assertEqual(second.picker.count(), 2)
            first.check.setCheckState(QtCore.Qt.Unchecked)
            self.assertEqual(second.picker.count(), 3)
            first.check.setCheckState(QtCore.Qt.Checked)
            first.name.setText("改名")
            self.assertEqual(second.picker.count(), 3)
            for row in (first, second):
                row.picker.activated.emit(row.picker.findText("攻击 1 级　160 秒"))
            dialog.save()
            self.assertEqual([e.name for e in catalog.entries()], ["攻击 1 级"] * 2)

    def test_cancel_worker(self):
        def wait_for_cancel(paths, catalog, progress, cancelled):
            for _ in range(200):
                if cancelled():
                    return
                QtCore.QThread.msleep(5)
            return "not cancelled"

        with patch("tools.research_catalog.batch.scan_recordings", wait_for_cancel):
            QtCore.QTimer.singleShot(30, lambda: self.app.activeModalWidget()
                                     .findChild(qt.QPushButton).click())
            self.assertIsNone(run_scan(None, [Path("测试.mp4")], "unused"))
