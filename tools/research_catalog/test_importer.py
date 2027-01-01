import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.game_readers.research_queue_icons import extract_queue_icons
from tools.research_catalog.__main__ import COMMANDERS, ImportWindow, qt, research_presets


def example_frame():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[[931, 985, 990], 836:875] = 200
    frame[935:983, 833:881] = (150, 140, 10)
    frame[994:1042, 833:881] = (30, 110, 210)
    frame[1010:1021, 908:928] = 180
    return frame


class ImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def test_research_times(self):
        times = ImportWindow().times
        self.assertEqual(set(times), {c.canonical_en for c in COMMANDERS})
        for commander in COMMANDERS:
            presets = research_presets(commander, times)
            self.assertTrue(all(name.strip() and type(s) is int and 1 <= s <= 86400
                                for name, s in presets.items()))
            expected = [120, 140, 160, 180, 200] if commander.canonical_en == "Tychus" else [160, 190, 220]
            for kind in ("攻击", "防御"):
                self.assertEqual([v for k, v in presets.items() if k.startswith(kind)], expected)
        self.assertEqual([times["Karax"][f"太阳能效率 {i} 级"] for i in (1, 2, 3)], [90, 120, 180])
        self.assertEqual(times["Vorazun"]["Blink (Stalker)"], 60)
        self.assertEqual(times["Vorazun"]["Blink (Dark Templar)"], 90)

    def test_preset_only_updates_selected_row_and_keeps_manual_edits(self):
        window = ImportWindow()
        window.load_frame(example_frame())
        picker = window.table.cellWidget(1, 4)
        self.assertFalse(picker.isEnabled())
        window.commander.setCurrentText("凯拉克斯 · Karax")
        self.assertFalse(window.dirty)
        window.building.setText("暮光议会")
        window.table.item(0, 2).setText("手填")
        picker.activated.emit(picker.findText("Reconstruction　90 秒"))
        self.assertTrue(window.dirty)
        self.assertEqual([(e.name, e.seconds) for e in window.collect_entries()],
                         [("手填", 60), ("Reconstruction", 90)])
        window.table.cellWidget(1, 3).setValue(75)
        window.commander.setCurrentText("泰凯斯 · Tychus")
        self.assertEqual(window.collect_entries()[1].seconds, 75)
        self.assertEqual(picker.findText("Reconstruction　90 秒"), -1)
        window.load_frame(example_frame())
        picker = window.table.cellWidget(0, 4)
        picker.activated.emit(picker.findText("攻击 5 级　200 秒"))
        self.assertEqual(window.table.cellWidget(0, 3).value(), 200)
        self.assertEqual(window.table.item(1, 2).text(), "")

    def test_offline_suggestion_and_commander_change(self):
        window = ImportWindow()
        frame = example_frame()
        with np.load(Path(__file__).with_name("research_features.npz")) as data:
            feature = data["Nova|Ghost Visor"][0]
            self.assertTrue(all(name in window.times[c] for c, name in
                                (key.split("|", 1) for key in data.files)))
        frame[939:979, 837:877] = cv2.resize(feature, (40, 40))[:, :, None]
        window.load_frame(frame)
        window.commander.setCurrentIndex(next(i for i in range(1, window.commander.count())
                                              if window.commander.itemData(i).canonical_en == "Nova"))
        self.assertEqual(window.table.item(0, 2).text(), "Ghost Visor")
        self.assertEqual(window.table.cellWidget(0, 3).value(), 45)
        self.assertEqual(window.table.item(1, 2).text(), "")
        self.assertEqual(window.table.cellWidget(1, 4).findText("Ghost Visor　45 秒"), -1)
        window.commander.setCurrentIndex(0)
        self.assertEqual(window.table.item(0, 2).text(), "")
        self.assertFalse(window.dirty)

    def test_slots_and_geometry(self):
        frame = example_frame()
        for width, height in [(1920, 1080), (2560, 1440)]:
            _, icons = extract_queue_icons(cv2.resize(frame, (width, height)))
            self.assertEqual([icon.suggested for icon in icons], [True, True, False, False, False])
            self.assertEqual(icons[0].image.shape, (48, 48, 3))
        with self.assertRaises(ValueError):
            extract_queue_icons(frame[:, :1440])

    def test_catalog_picker_initial_location(self):
        with tempfile.TemporaryDirectory() as folder:
            window = ImportWindow()
            default = Path(folder) / "resources" / "templates" / "icons_topRight"
            chosen = str(Path(folder) / "fenix.sc2icons")
            with patch("tools.research_catalog.__main__.get_project_root", return_value=folder), \
                    patch.object(qt.QFileDialog, "getSaveFileName",
                                 side_effect=[("", ""), (chosen, ""), ("", "")]) as picker:
                self.assertFalse(window.choose_catalog())
                self.assertEqual(Path(picker.call_args.args[2]), default)
                self.assertEqual(list(default.iterdir()), [])
                self.assertTrue(window.choose_catalog())
                self.assertFalse(window.choose_catalog())
                self.assertEqual(picker.call_args.args[2], chosen)
                self.assertEqual(window.catalog.path, chosen)
            window.close()

    def test_video_seconds_and_frame_selection(self):
        window = ImportWindow()
        capture = Mock()
        capture.read.return_value = (True, example_frame())
        for fps in (8.0, 29.97, float("nan")):
            capture.get.side_effect = {cv2.CAP_PROP_FRAME_COUNT: 101, cv2.CAP_PROP_FPS: fps}.get
            with patch.object(qt.QFileDialog, "getOpenFileName", return_value=("clip.mp4", "")), \
                    patch.object(cv2, "VideoCapture", return_value=capture):
                window.open_source()
            self.assertEqual(window.frame_number.value(), 0)
            self.assertEqual(window.video_seconds.value(), 0)
            if np.isnan(fps):
                self.assertFalse(window.video_seconds.isEnabled())
                self.assertTrue(window.frame_number.isEnabled())
                continue
            self.assertTrue(window.video_seconds.isEnabled())
            window.video_seconds.setValue(2)
            self.assertEqual(window.frame_number.value(), round(2 * fps))
            self.assertTrue(window.source_label.text().endswith("帧 0"))
            window.frame_number.stepUp()
            number = round(2 * fps) + 1
            self.assertAlmostEqual(window.video_seconds.value(), number / fps, places=3)
            window.read_frame()
            capture.set.assert_called_with(cv2.CAP_PROP_POS_FRAMES, number)
            self.assertTrue(window.source_label.text().endswith(f"帧 {number}"))
            window.video_seconds.setValue(1000)
            self.assertEqual(window.frame_number.value(), 100)
        window.close()

    def test_screenshot_to_reopened_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "锻炉.png"
            cv2.imencode(".png", example_frame())[1].tofile(source)
            path = Path(folder) / "独立图库.sc2icons"
            window = ImportWindow()
            with patch.object(qt.QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                window.open_source()
            self.assertEqual(window.checked_rows(), [0, 1])
            window.building.setText("锻炉")
            window.table.item(0, 2).setText("甲")
            window.table.item(1, 2).setText("乙")
            window.bulk.setValue(75)
            window.apply_duration()
            self.assertEqual(window.table.cellWidget(1, 3).value(), 75)
            self.assertEqual(window.table.cellWidget(2, 3).value(), 60)
            window.table.cellWidget(0, 3).setValue(60)
            window.table.cellWidget(1, 3).setValue(10)
            with patch.object(qt.QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                window.save()
            window.close()
            catalog = ResearchCatalog(path)
            entries = {entry.name: entry for entry in catalog.entries()}
            self.assertEqual({name: entry.seconds for name, entry in entries.items()}, {"甲": 60, "乙": 10})
            _, icons = extract_queue_icons(example_frame())
            for name, slot in (("甲", 0), ("乙", 1)):
                image = cv2.imdecode(np.frombuffer(entries[name].png, np.uint8), cv2.IMREAD_COLOR)
                np.testing.assert_array_equal(image, icons[slot].image)
            catalog.save(list(entries.values()))
            self.assertEqual(len(catalog.entries()), 2)
            with self.assertRaises(ValueError):
                catalog.save([ResearchEntry("锻炉", "新项", 5, entries["甲"].png),
                              ResearchEntry("锻炉", "甲", 5, entries["甲"].png)])
            self.assertEqual(len(catalog.entries()), 2)
            catalog.change_seconds("锻炉", "乙", 12)
            self.assertEqual({entry.name: entry.seconds for entry in catalog.entries()}["乙"], 12)

    @unittest.skipUnless(os.environ.get("SC2_RECORDINGS_DIR"), "未指定外部录像目录")
    def test_recorded_slots(self):
        clips = {
            "20261211_233616": [(0, 0), (12, 5), (24, 1)],
            "20261212_000905": [(32, 4), (72, 3), (112, 2)],
            "20261212_002040": [(16, 2), (352, 1), (401, 0)],
            "20261212_002239": [(12, 0)],
            "20261212_002503": [(64, 0)],
        }
        for clip, cases in clips.items():
            path = Path(os.environ["SC2_RECORDINGS_DIR"]) / f"SC2_{clip}.mp4"
            capture = cv2.VideoCapture(str(path))
            try:
                for number, count in cases:
                    with self.subTest(clip=clip, frame=number):
                        capture.set(cv2.CAP_PROP_POS_FRAMES, number)
                        success, frame = capture.read()
                        self.assertTrue(success)
                        _, icons = extract_queue_icons(frame)
                        self.assertEqual([icon.suggested for icon in icons],
                                         [True] * count + [False] * (5 - count))
            finally:
                capture.release()
