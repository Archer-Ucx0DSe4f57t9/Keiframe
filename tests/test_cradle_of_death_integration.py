import logging
import threading
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PyQt5.QtWidgets import QApplication, QTableWidget, QWidget

from src import config, game_state_service
from src.app_runtime import AppRuntime
from src.game_time_handler import update_game_time
from src.map_handlers import map_loader
from src.presentation_modules import toast_manager
from src.ui_setup import setup_time_labels

package = "src.map_handlers.Cradle of Death"
handler_type = import_module(package).CradleOfDeathMapHandler
reader_type = import_module(package + ".reader").CountdownReader
geometry = import_module(package + ".geometry")


class CradleIntegrationTest(unittest.TestCase):
    def test_native_crop_matches_full_frame(self):
        with np.load(Path(__file__).resolve().parents[1] / "tools/cod_countdown/test_panels.npz") as samples:
            for (width, height), nominal in geometry.SIZES.items():
                reader = reader_type()
                frame = np.zeros((height, width, 3), np.uint8)
                x, y, w, h = geometry.panel_box(width, height)
                frame[y:y+h, x:x+w] = samples[f"normal_{nominal}"]
                item = geometry.native_panel(frame)
                self.assertIsNone(reader.update_panel(item, 100))
                self.assertEqual(reader.update_panel(item, 112), reader.read_frame(frame))
                self.assertEqual(reader.read_frame(frame), 1799)

    def test_map_language_game_time_and_game_generation(self):
        state = SimpleNamespace(current_selected_map="死亡摇篮", is_in_game=True, app_closing=False,
                                current_game_id=1, game_time=60, screenshot_lock=threading.Lock(),
                                cradle_capture=None, enemy_race="Terran")
        window = SimpleNamespace(game_state=state, logger=logging.getLogger(__name__),
                                 toast_manager=Mock(), cradle_handler=None)
        self.addCleanup(map_loader.stop_cradle_of_death, window)
        with patch.object(config, "current_game_language", "fr"):
            state.game_time = 61
            map_loader.update_cradle_of_death(window)
            self.assertIsNone(state.cradle_capture)
        with patch.object(config, "current_game_language", "zh"):
            state.game_time = 60
            map_loader.update_cradle_of_death(window)
            self.assertIsNone(state.cradle_capture)
            state.game_time = 61
            map_loader.update_cradle_of_death(window)
            first = window.cradle_handler
            map_loader.update_cradle_of_death(window)
            self.assertIs(first, state.cradle_capture)
            state.current_game_id = 2
            map_loader.update_cradle_of_death(window)
            self.assertIsNot(first, window.cradle_handler)
            previous = window.cradle_handler
            config.current_game_language = "en"
            map_loader.update_cradle_of_death(window)
            self.assertEqual(state.cradle_capture.language, "en")
            self.assertIsNot(previous, state.cradle_capture)
            self.assertFalse(previous._thread.is_alive())
            state.current_selected_map = "净网行动"
            map_loader.update_cradle_of_death(window)
            self.assertIsNone(state.cradle_capture)

    def test_worker_delivers_confirmed_phase_to_main_thread(self):
        from queue import Queue
        ack = Queue()
        readings = iter([300, 779, 778, 777, None])

        class Reader:
            def update_panel(self, item, timestamp):
                ack.put(timestamp)
                return next(readings)

        toast = Mock()
        handler = handler_type(1, toast, logging.getLogger(__name__), Reader)
        self.addCleanup(handler.shutdown)
        handler.start()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        for second in range(100, 105):
            handler.capture(frame, second, second)
            self.assertEqual(ack.get(timeout=3), second)
        self.assertEqual(handler.update(259, "Zerg"), 30)
        self.assertEqual(toast.show_map_countdown_alert.call_args.args[1:],
                         (30, "30秒后  04:49\t偷车波次\tt1", True, "Default.mp3"))

    def test_english_recorded_panels_trigger_wave(self):
        from queue import Queue
        results = Queue()

        class Reader(reader_type):
            def update_panel(self, item, timestamp):
                remaining = super().update_panel(item, timestamp)
                results.put(remaining)
                return remaining

        toast = Mock()
        handler = handler_type(1, toast, logging.getLogger(__name__),
                               lambda: Reader(language="en"), language="en")
        self.addCleanup(handler.shutdown)
        handler.start()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        x, y, w, h = geometry.panel_box(1920, 1080, "en")
        samples_path = Path(__file__).resolve().parents[1] / "tools/cod_countdown/test_panels_en.npz"
        with np.load(samples_path, allow_pickle=False) as samples:
            for second, key, expected in [
                (100, "baseline", None), (112, "baseline", 98), (113, "normal", 599),
                (114, "normal", 599), (115, "normal", 599), (116, "red", None),
            ]:
                frame[y:y+h, x:x+w] = samples[key + "_1920"]
                handler.capture(frame, second, second)
                self.assertEqual(results.get(timeout=3), expected)
        self.assertEqual(handler.update(271, "Zerg"), 30)
        self.assertIn("偷车波次", toast.show_map_countdown_alert.call_args.args[2])


class CradleRuntimeTest(unittest.TestCase):
    language = "zh"

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["cradle-test", "-platform", "offscreen"])

    def setUp(self):
        state = game_state_service.GlobalState()
        state.is_in_game = True
        state.current_game_id = 1
        state.game_time = 180
        state.enemy_race = "Terran"
        self.window = SimpleNamespace(
            game_state=state, logger=Mock(), current_time="00:00", main_container=QWidget(),
            table_area=QTableWidget(), combo_box=Mock(), map_version_group=Mock(),
            maps_db=None, malwarfare_handler=None, manual_map_selection=True,
            _last_dispatch_game_second=None,
        )
        setup_time_labels(self.window)
        self.window.toast_manager = toast_manager.ToastManager(self.window)
        db_rows = [{"time": {"label": "06:00"}, "event": "固定波次", "army": "t1",
                    "sound": "", "hero": ""}]
        for setting in (
            patch.object(game_state_service, "state", state),
            patch.object(config, "current_game_language", self.language),
            patch.object(config, "MAP_ALERT_SECONDS", 30),
            patch.object(config, "MAP_ALERT_WARNING_THRESHOLD_SECONDS", 10),
            patch.object(map_loader, "load_map_by_name", return_value=db_rows),
            patch.object(toast_manager, "get_sc2_window_geometry", return_value=(0, 0, 1920, 1080)),
            patch.object(toast_manager, "MessagePresenter", side_effect=lambda **kw: Mock()),
        ):
            setting.start()
            self.addCleanup(setting.stop)
        self.addCleanup(self.window.toast_manager.shutdown)
        self.addCleanup(map_loader.stop_cradle_of_death, self.window)
        map_loader.handle_map_selection(self.window, "死亡摇篮")
        update_game_time(self.window)
        self.window.cradle_handler.waves.on_phase_started(1, 180)

    def test_storm_pool_repredicts_same_tick_and_keeps_warning_state(self):
        window = self.window
        state = window.game_state
        data = [{"time": {"label": label}, "event": tier, "army": tier,
                 "sound": "", "hero": "旧值"}
                for label, tier in [("04:00", "T1"), ("06:00", "T2"), ("09:00", "T3")]]
        with patch.object(map_loader, "load_map_by_name", return_value=data):
            map_loader.handle_map_selection(window, "死亡摇篮")
        handler = window.cradle_handler
        handler.waves.reset()
        handler._events.put({"phase": 1, "phase_start_game_second": 342})
        state.game_time = 515
        update_game_time(window)
        normal = window.toast_manager.map_alerts["map_event_2"]
        theft = window.toast_manager.map_alerts["cradle_of_death_phase_1_wave_1"]
        self.assertNotIn("风暴", normal.update_message.call_args.args[0])
        self.assertNotIn("风暴", theft.update_message.call_args.args[0])

        state.active_mutators = ["HeroesFromtheStorm"]
        update_game_time(window)
        self.assertIn("风暴预计: 技", theft.update_message.call_args.args[0])
        self.assertIn("风暴预计: 诺", normal.update_message.call_args.args[0])
        self.assertEqual(window.table_area.item(2, 1).text(), "T3 [诺]")
        self.assertEqual(window.table_area.item(2, 4).text(), "诺")
        self.assertIn("诺娃", window.table_area.item(2, 1).toolTip())
        self.assertNotIn("旧值", normal.update_message.call_args.args[0])

        state.game_time = 531
        update_game_time(window)
        self.assertEqual(window.table_area.item(2, 4).text(), "诺")
        # Confirmation at 531 backdates the jump to 529, before the 530 steal.
        handler._events.put({"phase": 2, "phase_start_game_second": 529})
        update_game_time(window)
        self.assertIs(normal, window.toast_manager.map_alerts["map_event_2"])
        self.assertEqual(window.table_area.item(2, 4).text(), "技诺")
        self.assertIn("风暴预计: 技诺", normal.update_message.call_args.args[0])
        self.assertIsNone(normal.update_message.call_args.kwargs["sound_filename"])
        self.assertEqual(handler.waves.get_wave_states()[0]["status"], "cancelled_by_next_phase")
        AppRuntime(window).reset_game_info()
        self.assertEqual(window.table_area.item(2, 1).text(), "T3")
        self.assertEqual(window.table_area.item(2, 4).text(), "旧值")
        self.assertEqual(window.table_area.item(2, 1).toolTip(), "")
        window.logger.error.assert_not_called()

    def test_wave_label_from_confirmation_through_last_wave(self):
        window = self.window
        label = window.countdown_label
        self.assertTrue(label.isHidden())
        for second, expected in [(180, "(3:08)"), (320, "(0:48)"), (320, "(0:48)"),
                                 (338, "(0:30)"), (367, "(0:01)"), (368, "(2:00)"), (488, "")]:
            window.game_state.game_time = second
            update_game_time(window)
            self.assertEqual(label.text(), expected)
            self.assertEqual(label.isHidden(), not expected)
        window.logger.error.assert_not_called()

    def test_phase_change_in_same_second_and_map_switch(self):
        window = self.window
        window.game_state.game_time = 338
        update_game_time(window)
        self.assertEqual(window.countdown_label.text(), "(0:30)")
        window.cradle_handler._events.put({"phase": 2, "phase_start_game_second": 336})
        update_game_time(window)
        self.assertEqual(window.countdown_label.text(), "(2:03)")
        map_loader.handle_map_selection(window, "升格之链")
        self.assertTrue(window.countdown_label.isHidden())
        self.assertEqual(window.countdown_label.text(), "")

    def test_simultaneous_db_and_wave_toasts_then_map_reload(self):
        window = self.window
        manager = window.toast_manager
        window.game_state.game_time = 338
        update_game_time(window)
        wave_id = "cradle_of_death_phase_1_wave_1"
        db_toast = manager.map_alerts["map_event_0"]
        wave_toast = manager.map_alerts[wave_id]
        self.assertIn("固定波次", db_toast.update_message.call_args.args[0])
        self.assertIn("偷车波次", wave_toast.update_message.call_args.args[0])
        self.assertEqual(wave_toast.update_message.call_args.kwargs["y"],
                         db_toast.update_message.call_args.kwargs["y"] + config.TOAST_LINE_HEIGHT)
        window.game_state.game_time = 358
        update_game_time(window)
        handler = window.cradle_handler
        map_loader.handle_map_selection(window, "死亡摇篮")
        self.assertEqual(window.countdown_label.text(), "(0:10)")
        self.assertFalse(window.countdown_label.isHidden())
        window.game_state.game_time = 359
        update_game_time(window)
        self.assertIs(window.cradle_handler, handler)
        self.assertIs(manager.map_alerts[wave_id], wave_toast)
        sounds = [call.kwargs["sound_filename"] for call in wave_toast.update_message.call_args_list]
        self.assertEqual(sounds, [None, "Default.mp3", None])
        window.logger.error.assert_not_called()

    def test_missing_model_still_dispatches_db_events(self):
        window = self.window
        map_loader.stop_cradle_of_death(window)
        window.game_state.game_time = 330
        with patch.object(import_module(package + ".reader"), "get_resources_dir", return_value=None):
            update_game_time(window)
            handler = window.cradle_handler
            handler._thread.join(timeout=3)
        self.assertFalse(handler._thread.is_alive())
        window.logger.exception.assert_called_once()
        self.assertEqual(set(window.toast_manager.map_alerts), {"map_event_0"})
        window.game_state.game_time += 1
        update_game_time(window)
        self.assertIs(handler, window.cradle_handler)
        self.assertIn("29秒后", window.toast_manager.map_alerts["map_event_0"].update_message.call_args.args[0])

    def test_capture_delivers_native_pixels_only_for_active_language(self):
        state = self.window.game_state
        frame = np.zeros((1440, 2558, 4), np.uint8)
        sct = Mock()
        sct.grab.return_value = frame
        with patch.object(game_state_service, "is_game_active", return_value=True), \
                patch.object(game_state_service, "get_sc2_window_geometry", return_value=(0, 0, 2558, 1440)), \
                patch.object(state.cradle_capture, "capture") as capture:
            game_state_service._capture_game_screen(sct)
            image, _, second = capture.call_args.args
            self.assertEqual(image.shape, (1440, 2558, 3))
            self.assertEqual(second, state.game_time)
            self.assertEqual(state.latest_screenshot.shape[1], 1920)
            other_language = "en" if self.language == "zh" else "zh"
            with patch.object(config, "current_game_language", other_language):
                game_state_service._capture_game_screen(sct)
            state.is_in_game = False
            update_game_time(self.window)
            self.assertIsNone(state.cradle_capture)
            capture.assert_called_once()

    def check_cleanup(self, method):
        window = self.window
        window.game_state.game_time = 350
        window.game_state.active_mutators = ["HeroesFromtheStorm"]
        update_game_time(window)
        self.assertIn("[雷泰德]", window.table_area.item(0, 1).text())
        handler = window.cradle_handler
        self.assertTrue(handler._thread.is_alive())
        runtime = AppRuntime(window)
        with patch("src.app_runtime.config_hotkeys.unhook_global_hotkeys"), patch("src.app_runtime.QApplication"):
            getattr(runtime, method)()
            getattr(runtime, method)()
        self.assertFalse(handler._thread.is_alive())
        self.assertIsNone(window.cradle_handler)
        self.assertIsNone(window.game_state.cradle_capture)
        self.assertTrue(window.countdown_label.isHidden())
        self.assertEqual(window.countdown_label.text(), "")
        self.assertFalse(window.toast_manager.map_alerts)
        window.logger.error.assert_not_called()
        if method != "reset_game_info":
            update_game_time(window)
            self.assertIsNone(window.cradle_handler)
            self.assertFalse(window.toast_manager.map_alerts)
        self.assertEqual(window.table_area.item(0, 1).text(), "固定波次")

    def test_reset_game_info(self):
        self.check_cleanup("reset_game_info")

    def test_safe_exit(self):
        self.check_cleanup("safe_exit")

    def test_window_close(self):
        self.check_cleanup("cleanup_on_close")


class EnglishCradleRuntimeTest(CradleRuntimeTest):
    language = "en"
