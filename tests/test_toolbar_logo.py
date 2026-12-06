import unittest
from unittest.mock import patch

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QLabel, QWidget

from src import config, ui_setup


class ToolbarLogoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_logo_yields_to_buttons(self):
        for width, visible in ((200, False), (248, False), (249, True),
                               (250, True), (360, True)):
            with self.subTest(width=width), patch.multiple(
                config, MAIN_WINDOW_WIDTH=width, MUTATOR_WIDTH=27
            ):
                window = QWidget()
                self.addCleanup(window.deleteLater)
                ui_setup.setup_main_container(window)
                window.table_area = QWidget(window.main_container)
                ui_setup.setup_bottom_buttons(window)
                bar = window.bottom_button_area
                bar.layout().activate()
                logo = bar.findChild(QLabel, "keiframeLogo")
                self.assertEqual(logo is not None, visible)
                self.assertEqual(window.lock_anchor.x(), 5)
                for button, x in ((window.memo_btn, 43), (window.countdown_btn, 75)):
                    self.assertEqual(button.geometry().getRect(), (x, 4, 27, 27))
                    click = QSignalSpy(button.clicked)
                    target = bar.childAt(button.geometry().center())
                    self.assertIs(target, button)
                    QTest.mouseClick(target, Qt.LeftButton)
                    self.assertEqual(len(click), 1)
                if visible:
                    self.assertEqual(logo.x() + logo.width(), bar.width() - 5)
                    self.assertGreaterEqual(logo.x(), window.countdown_btn.x() + 27 + 5)
                    self.assertIsNone(bar.childAt(logo.geometry().center()))
