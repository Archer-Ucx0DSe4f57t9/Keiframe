import unittest

import numpy as np

from .geometry import LAYOUTS, panel_box
from .reader import MODEL, CountdownReader, WARMUP_SECONDS, bright_ink, region


class CountdownReaderTests(unittest.TestCase):
    language = "zh"
    sample_file = "test_panels.npz"
    normal_seconds = 1799

    @classmethod
    def setUpClass(cls):
        with np.load(MODEL.with_name(cls.sample_file), allow_pickle=False) as data:
            cls.panels = {key: data[key] for key in data.files}

    def setUp(self):
        self.reader = CountdownReader(language=self.language)

    def frame(self, width, panel):
        height = width * 9 // 16
        x, y, w, h = panel_box(width, height, self.language)
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[y:y+h, x:x+w] = panel
        return frame

    def test_native_frames(self):
        for width in (1920, 2560, 3840):
            with self.subTest(width=width):
                frame = self.frame(width, self.panels[f"normal_{width}"])
                self.assertEqual(self.reader.read_frame(frame), self.normal_seconds)
                other_language = "en" if self.language == "zh" else "zh"
                self.assertIsNone(CountdownReader(language=other_language).read_frame(frame))

    def test_missing_leading_digit(self):
        for width in (1920, 2560, 3840):
            with self.subTest(width=width):
                panel = self.panels[f"normal_{width}"].copy()
                line = region(panel, width / 1920, *LAYOUTS[self.language].digits)
                columns = (bright_ink(line) >= 65).any(axis=0)
                left, right = np.flatnonzero(np.diff(np.r_[False, columns, False]))[:2]
                line[:, left:right] = line[:, :1]
                self.assertIsNone(self.reader.read_frame(self.frame(width, panel)))

    def test_stream_starts_when_panel_appears_and_clears_invalid_results(self):
        normal = self.frame(1920, self.panels["normal_1920"])
        red = self.frame(1920, self.panels["red_1920"])
        blank = np.zeros_like(normal)
        self.assertIsNone(self.reader.update(blank, 0))
        self.assertIsNone(self.reader.update(normal, 60))
        self.assertIsNone(self.reader.update(normal, 60 + WARMUP_SECONDS - 0.1))
        self.assertEqual(self.reader.update(normal, 60 + WARMUP_SECONDS), self.normal_seconds)
        self.assertIsNone(self.reader.update(red, 80))
        self.assertIsNone(self.reader.update(blank, 81))
        self.assertEqual(self.reader.update(normal, 82), self.normal_seconds)
        self.assertIsNone(self.reader.update(normal, 3))
        self.reader.reset()
        self.assertIsNone(self.reader.update(normal, 100))

    def test_unsupported_frame(self):
        for frame in (None, np.zeros((1080, 1920), np.uint8),
                      np.zeros((720, 1280, 3), np.uint8), np.zeros((2, 3, 3), float)):
            self.assertIsNone(self.reader.read_frame(frame))


class EnglishCountdownReaderTests(CountdownReaderTests):
    language = "en"
    sample_file = "test_panels_en.npz"
    normal_seconds = 599

    def test_red_panel_at_each_width(self):
        for width in (1920, 2560, 3840):
            with self.subTest(width=width):
                self.assertIsNone(self.reader.read_frame(self.frame(width, self.panels[f"red_{width}"])))


if __name__ == "__main__":
    unittest.main()
