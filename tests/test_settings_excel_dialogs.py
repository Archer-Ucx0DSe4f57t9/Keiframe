import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QFileDialog, QLineEdit, QPushButton

from src.settings_window.excel_dialogs import choose_excel, excel_message
from src.settings_window.theme import build_settings_qss


class ExcelDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])

    def setUp(self):
        self.parent = QDialog()
        self.parent._dpi_scale = 1.0
        self.parent.setStyleSheet(build_settings_qss())
        self.addCleanup(self.parent.deleteLater)

    def test_four_file_dialogs(self):
        for kind, label in (("map", "地图配置"), ("mutator", "突变因子")):
            for save in (False, True):
                with self.subTest(kind=kind, save=save):
                    seen = {}

                    def inspect():
                        dialog = self.app.activeModalWidget()
                        seen.update(
                            title=dialog.windowTitle(),
                            buttons=[b.text() for b in dialog.findChildren(QPushButton)],
                            mode=dialog.fileMode(),
                            name=dialog.findChild(QLineEdit, "fileNameEdit").text(),
                            theme=dialog.objectName(),
                        )
                        dialog.reject()

                    QTimer.singleShot(0, inspect)
                    self.assertEqual(choose_excel(self.parent, kind, save=save), "")
                    self.assertEqual(seen["theme"], "excelDialog")
                    self.assertEqual(seen["title"], ("导出" if save else "导入") + label)
                    self.assertIn("保存" if save else "打开", seen["buttons"])
                    self.assertIn("取消", seen["buttons"])
                    self.assertEqual(seen["mode"], QFileDialog.AnyFile if save else QFileDialog.ExistingFile)
                    if save:
                        self.assertEqual(seen["name"], label + ".xlsx")

    def test_enter_cancels_import(self):
        QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), Qt.Key_Return))
        self.assertFalse(excel_message(self.parent, "确认导入", "是否继续？", confirm=True))

    def test_save_adds_extension(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "备份"

            def save():
                dialog = self.app.activeModalWidget()
                dialog.findChild(QLineEdit, "fileNameEdit").setText(os.fspath(target))
                dialog.accept()

            QTimer.singleShot(0, save)
            path = choose_excel(self.parent, "map", save=True)
            self.assertEqual(Path(path), target.with_suffix(".xlsx"))
