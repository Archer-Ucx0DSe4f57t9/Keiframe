import os
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QBuffer, QIODevice, QRect, Qt
from PyQt5.QtGui import QColor, QPixmap
from PyQt5.QtWidgets import QApplication

from src.presentation_modules import research_overlay
from src.presentation_modules.research_overlay import ActiveResearch, ResearchOverlay


class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.overlay = ResearchOverlay()
        self.addCleanup(self.overlay.shutdown)
        self.items = []
        for color, end in (("red", 60), ("blue", 10)):
            icon = QPixmap(48, 48)
            icon.fill(QColor(color))
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            icon.save(buffer, "PNG")
            self.items.append(ActiveResearch(bytes(buffer.data()), end))

    def test_physical_geometry_and_cached_paint(self):
        with patch.object(research_overlay, "_make_tile", wraps=research_overlay._make_tile) as render:
            self.overlay.set_snapshot((0, 0, 1920, 1080), 0, self.items)
            self.assertEqual(self.overlay.geometry(), QRect(1774, 48, 76, 36))
            image = self.overlay.grab().toImage()
            self.assertEqual(image.pixelColor(4, 4), QColor("red"))
            self.assertEqual(image.pixelColor(44, 4), QColor("blue"))
            self.assertEqual(image.pixelColor(38, 12).alpha(), 0)
            self.assertTrue(any(image.pixelColor(column, row).lightness() > 220
                                for column in range(36) for row in range(18, 36)))
            self.overlay.set_snapshot((-1920, 30, 1920, 1080), 0.5, self.items)
            self.assertEqual(self.overlay.geometry(), QRect(-146, 78, 76, 36))
            self.assertEqual(render.call_count, 2)
            self.overlay.set_snapshot((-2560, 0, 2560, 1440), 1, self.items)
            self.assertEqual(self.overlay.geometry(), QRect(-194, 64, 101, 48))
            self.assertEqual(render.call_count, 4)
            self.overlay.set_snapshot((0, 0, 3840, 2160), 1, self.items)
            self.assertEqual(self.overlay.height(), 72)
            self.assertTrue(self.overlay.windowFlags() & Qt.WindowTransparentForInput)

    def test_game_seconds_removal_and_cleanup(self):
        rect = (30, 40, 1920, 1080)
        with patch.object(research_overlay, "_make_tile", wraps=research_overlay._make_tile) as render:
            self.overlay.set_snapshot(rect, 9.9, self.items)
            self.assertEqual([call.args[2] for call in render.call_args_list], [51, 1])
            self.overlay.set_snapshot(rect, 10, self.items)
            self.assertEqual(self.overlay.width(), 36)
            self.assertEqual(render.call_args.args[2], 50)
            self.overlay.set_snapshot(rect, 60, self.items)
            self.assertTrue(self.overlay.isHidden())
            self.overlay.set_snapshot(rect, 0, self.items)
            self.overlay.set_snapshot(rect, 0, [])
            self.assertTrue(self.overlay.isHidden())
            self.overlay.set_snapshot(rect, 0, self.items)
            self.overlay.set_snapshot(None, 1, self.items)
            self.assertTrue(self.overlay.isHidden())
            self.overlay.reset()
            self.overlay.set_snapshot(rect, 0, self.items)
            self.assertTrue(self.overlay.isVisible())
            self.overlay.shutdown()
            self.overlay.set_snapshot(rect, 0, self.items)
            self.assertTrue(self.overlay.isHidden())
