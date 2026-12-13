import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from src import config
from src import game_state_service
from src.event_managers_and_notifiers import supply_notifier
from src.game_readers.supply_centroid import NativeSupplyCrop, NativeSupplyModel
from src.game_readers.white_supply_recognizer import WhiteSupplyRecognizer


class WhiteSupplyRecognizerTest(unittest.TestCase):
    def test_chinese_reads_native_crop_and_keeps_result_fields(self):
        reader = WhiteSupplyRecognizer()
        self.assertIsInstance(reader._chinese_model, NativeSupplyModel)
        frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
        with mock.patch.object(reader._chinese_model, "read", return_value=("19/20", 0.91)) as read:
            result = reader.recognize(frame, lang="zh-cn")

        crop = read.call_args.args[0]
        self.assertEqual(2560, crop.client_width)
        self.assertEqual((49, 163, 3), crop.pixels.shape)
        self.assertEqual((2384, 11, 163, 49), crop.roi)
        self.assertEqual({
            "current": 19, "max": 20, "raw": "19/20", "score": 0.91, "lang": "cn",
            "roi": crop.roi, "candidates": [], "selected": [],
        }, result)

    def test_chinese_rejects_blank_hud_and_unsupported_dimensions(self):
        reader = WhiteSupplyRecognizer()
        blank = np.broadcast_to(np.zeros((1, 1, 3), np.uint8), (1080, 1920, 3))
        self.assertIsNone(reader.recognize(blank, lang="cn"))
        with mock.patch.object(reader._chinese_model, "read") as read:
            self.assertIsNone(reader.recognize(blank[:900], lang="cn"))
            read.assert_not_called()

    def test_english_native_model_reads_three_dark_recording_crops(self):
        reader = WhiteSupplyRecognizer()
        for width in (1920, 2560, 3840):
            with self.subTest(width=width):
                frame = np.zeros((width * 9 // 16, width, 3), np.uint8)
                x, y, w, h = NativeSupplyCrop.from_frame(frame).roi
                path = Path(__file__).with_name("white_supply_fixtures") / f"en_{width}_69_89.png"
                frame[y:y+h, x:x+w] = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
                result = reader.recognize(frame, lang="english")
                self.assertEqual((69, 89, "69/89", "en", (x, y, w, h)),
                                 tuple(result[k] for k in ("current", "max", "raw", "lang", "roi")))
                frame[y:y+h, x:x+w, :2] = 0
                self.assertIsNone(reader.recognize(frame, lang="en"))
        self.assertNotIn("_chinese_model", vars(reader))
        self.assertFalse(reader._templates_cache)

    def test_unsupported_english_size_keeps_legacy_templates(self):
        reader = WhiteSupplyRecognizer()
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with mock.patch("src.game_readers.white_supply_recognizer.NativeSupplyModel") as model:
            self.assertIsNone(reader.recognize(frame, lang="en", scale_factor=1))
            model.assert_not_called()
        self.assertEqual(11, sum(len(group) for group in reader._templates_cache["en"].values()))

    def test_missing_native_english_model_does_not_guess_with_legacy_templates(self):
        reader = WhiteSupplyRecognizer()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        with mock.patch("src.game_readers.white_supply_recognizer.NativeSupplyModel", side_effect=OSError), \
                mock.patch.object(reader, "recognize_legacy") as legacy, mock.patch.object(reader.logger, "error"):
            self.assertIsNone(reader.recognize(frame, lang="en"))
            legacy.assert_not_called()


class SupplyCaptureIntegrationTest(unittest.TestCase):
    def test_capture_shares_native_pixels_and_clears_crop_after_focus_loss(self):
        state = game_state_service.GlobalState()
        native = np.zeros((1440, 2560, 4), dtype=np.uint8)
        native[11, 2384] = (31, 99, 245, 255)
        capture = mock.Mock()
        capture.grab.return_value = native
        with (
            mock.patch.object(game_state_service, "state", state),
            mock.patch.object(game_state_service, "is_game_active", side_effect=(True, False)),
            mock.patch.object(game_state_service, "get_sc2_window_geometry", return_value=(0, 0, 2560, 1440)),
        ):
            game_state_service._capture_game_screen(capture)
            self.assertEqual((1080, 1920, 3), state.latest_screenshot.shape)
            self.assertEqual((31, 99, 245), tuple(state.latest_supply_crop.pixels[0, 0]))
            game_state_service._capture_game_screen(capture)

        self.assertIsNone(state.latest_supply_crop)
        capture.grab.assert_called_once()

    def test_notifier_routes_native_crops_and_only_falls_back_for_unsupported_english_size(self):
        state = game_state_service.GlobalState()
        state.latest_screenshot = np.zeros((1080, 1920, 3), dtype=np.uint8)
        native = np.zeros((1440, 2560, 3), dtype=np.uint8)
        state.latest_screenshot_native_shape = native.shape
        crop = NativeSupplyCrop.from_frame(native)
        state.latest_supply_crop = crop
        reader = mock.Mock(spec=WhiteSupplyRecognizer)
        reader.recognize_native_crop.return_value = None
        reader.recognize_legacy.return_value = None

        with (
            mock.patch.object(supply_notifier, "MessagePresenter"),
            mock.patch.object(supply_notifier, "state", state),
            mock.patch.object(supply_notifier, "is_game_active", return_value=True),
            mock.patch.object(config, "SUPPLY_ALERT_ENABLED", True),
        ):
            notifier = supply_notifier.SupplyNotifier(recognizer=reader)
            with mock.patch.object(config, "current_game_language", "zh"):
                notifier.update_game_time(10)
                reader.recognize_native_crop.assert_called_once_with(crop, "cn", save_debug=False)
                state.latest_supply_crop = None
                notifier.update_game_time(11)
                reader.recognize_native_crop.assert_called_once()
            with mock.patch.object(config, "current_game_language", "en"):
                notifier.update_game_time(12)
                reader.recognize_native_crop.assert_called_once()
                reader.recognize_legacy.assert_not_called()
                state.latest_supply_crop = crop
                notifier.update_game_time(13)
                reader.recognize_native_crop.assert_called_with(crop, "en", save_debug=False)
                state.latest_supply_crop = None
                state.latest_screenshot_native_shape = (720, 1280, 3)
                notifier.update_game_time(14)
                reader.recognize_legacy.assert_called_once_with(
                    state.latest_screenshot, lang="en", scale_factor=1.0, save_debug=False,
                )


if __name__ == "__main__":
    unittest.main()
