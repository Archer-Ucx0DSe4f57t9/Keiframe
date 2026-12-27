"""Qt-thread map selection, timeline and alert integration without a game."""

import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QLabel, QTableWidget

from src import config
from src.app_runtime import AppRuntime
from src.db.map_daos import load_map_by_name
from src.game_state_service import state
from src.game_time_handler import update_game_time
from src.map_handlers import map_loader
from src.map_handlers.vermillion import PingKind, PingObservation, SpawnFilter
from src.map_handlers.vermillion.timeline import MAP_NAME, Schedule, clock
from src.presentation_modules.toast_manager import ToastManager
from src.ui.main_window_layout import apply_table_row_height
from src.utils.fileutil import get_resources_dir


def event(second, text, army="", sound="", hero=""):
    return dict(time=dict(value=second, label=clock(second)), event=text, army=army,
                sound=sound, hero=hero)


def timeline():
    return [
        event(60, "红点时间波动很大，仅供提示"),
        event(210, "左侧地面", "T1", "one.mp3", "雷"),
        event(360, "左侧空投点", "T2"),
        event(540, "左侧", "T3"),
        event(720, "左侧", "T3"),
        event(900, "左侧 & 右侧T5", "T5", "Default.mp3"),
        event(1080, "左侧", "T5"),
        event(1260, "左侧", "T5"),
        event(1440, "左侧", "T6"),
        event(1620, "左侧", "T5"),
        event(1800, "左侧", "T5", "ten.mp3"),
    ]


class Tracker:
    geometry = SpawnFilter()

    def __init__(self):
        self.queue = []
        self.starts = 0
        self.session = None

    def start_continuous_monitor(self, game_id):
        self.starts += 1
        self.session = f"{game_id}:{self.starts}"
        return self.session

    def drain_observations(self, monitor):
        assert self.session == monitor
        batch, self.queue = self.queue, []
        return batch

    def diagnostics(self, start, end):
        return "frames=42"

    def reset(self):
        self.session = None
        self.queue.clear()


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tracker = Tracker()
        self.rows = timeline()
        self.advisor = Mock()
        self.advisor.get_attention_units.return_value = "单位"
        for stub in (
            patch.multiple(state, game_time=0, current_game_id="A", is_in_game=True,
                           current_selected_map=None, app_closing=False, active_mutators=[],
                           enemy_race=None, enemy_composition=None),
            patch.multiple(config, MAIN_WINDOW_WIDTH=250, MUTATOR_WIDTH=27, TABLE_FONT_SIZE=12,
                           MAP_ALERT_SECONDS=30, MAP_ALERT_WARNING_THRESHOLD_SECONDS=10,
                           VERMILLION_WAIT_PERSISTENT=True, VERMILLION_WAIT_SECONDS=5,
                           MAP_ALERT_WARNING_FLASH_ENABLED=False, current_game_language="en"),
            patch("src.map_handlers.vermillion.handler.MinimapPingTracker", return_value=self.tracker),
            patch("src.map_handlers.map_loader.load_map_by_name", return_value=self.rows),
            patch("src.map_handlers.map_event_manager.get_enemy_composition_unit_advisor",
                  return_value=self.advisor),
            patch("src.presentation_modules.toast_manager.get_sc2_window_geometry",
                  return_value=(0, 0, 1920, 1080)),
            patch("src.presentation_modules.toast_manager.MessagePresenter", side_effect=lambda **kw: Mock()),
            patch("src.app_runtime.shared_sound_manager"),
            patch("src.app_runtime.config_hotkeys.unhook_global_hotkeys"),
            patch("src.app_runtime.QApplication"),
        ):
            stub.start()
            self.addCleanup(stub.stop)
        table = self.table = QTableWidget()
        table.resize(223, 175)
        table.horizontalHeader().hide()
        table.verticalHeader().hide()
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setStyleSheet("QTableWidget {font-size:12px; border:none; padding-left:5px;}"
                            "QTableWidget::item {padding-left:5px;}")
        apply_table_row_height(table)
        table.show()
        self.app.processEvents()
        self.addCleanup(table.close)
        self.w = SimpleNamespace(
            game_state=state, logger=Mock(), manual_map_selection=True,
            map_version_group=Mock(), combo_box=Mock(), maps_db=None, is_map_Malwarfare=False,
            malwarfare_handler=None, table_area=table, time_label=QLabel(),
            countdown_label=QLabel(), _last_dispatch_game_second=None,
        )
        self.addCleanup(self.w.countdown_label.close)
        self.toast = self.w.toast_manager = ToastManager(self.w)
        self.addCleanup(self.toast.clear_all_alerts)
        self.sequence = 0

    def select(self, name=MAP_NAME):
        map_loader.handle_map_selection(self.w, name)
        self.w.logger.error.assert_not_called()
        return getattr(self.w, "vermillion_handler", None)

    def tick(self, now):
        state.game_time = now
        update_game_time(self.w)
        self.w.logger.error.assert_not_called()

    def hit(self, t, center=(22, 138), confirmed=None, session=None):
        self.sequence += 1
        self.tracker.queue.append(PingObservation(
            session or self.tracker.session, self.sequence, PingKind.APPEARED, self.sequence,
            first_game_second=t, confirmed_game_second=t if confirmed is None else confirmed,
            first_center_px=center, center_px=center,
        ))

    def row(self, wave):
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).data(Qt.UserRole) == ("wave", wave):
                return [self.table.item(i, j).text() for j in range(5)]
        self.fail(f"Wave {wave} missing")

    def test_manual_wave_hotkey_and_late_marker(self):
        from src import config_hotkeys
        from src.qt_gui import TimerWindow

        handler = self.select()
        self.w.vermillion_wave_signal = Mock()
        self.w.vermillion_wave_signal.emit.side_effect = lambda: TimerWindow.process_vermillion_wave(self.w)
        with patch.object(config, "VERMILLION_WAVE_SHORTCUT", "ctrl + shift + v"), \
                patch.object(config_hotkeys.keyboard, "on_release_key") as release, \
                patch.object(config_hotkeys.keyboard, "add_hotkey") as register:
            config_hotkeys.init_global_hotkeys(self.w)
        binding, = [call for call in register.call_args_list if call.args[0] == "ctrl+shift+v"]
        self.assertEqual(release.call_args.args[0], "v")
        key_up = release.call_args.args[1]
        press = binding.args[1]
        self.tick(209)
        press()
        self.assertEqual(handler.snapshot.next_wave, 1)
        self.tick(214)
        press()
        self.assertEqual(handler.snapshot.next_wave, 1)
        key_up(None)
        press()
        key_up(None)
        press()
        key_up(None)
        self.assertEqual(self.row(1)[:2], ["03:34", "玩家1 陆 ✓"])
        presenter = self.toast.map_alerts["map_event_tvp_1"]
        self.assertIn("已发现第1波", presenter.update_message.call_args.args[0])
        self.hit(213, confirmed=216)
        self.tick(216)
        self.assertEqual(handler.snapshot.next_wave, 2)
        self.assertEqual(self.row(1)[0], "03:34")
        self.tick(219)
        self.assertNotIn("map_event_tvp_1", self.toast.map_alerts)
        self.tick(367)
        self.hit(366, confirmed=367)
        press()
        self.assertEqual(self.row(2)[0], "06:06")
        self.select("往日神庙")
        key_up(None)
        press()
        self.assertIsNone(self.w.vermillion_handler)

    def test_manual_spawn_before_marker_and_overlap(self):
        handler = self.select()
        self.tick(630)
        handler.tick(manual=True)
        self.assertEqual(handler.snapshot.next_wave, 4)
        self.hit(630, confirmed=632)
        self.tick(632)
        handler.tick(manual=True)
        self.assertEqual(handler.snapshot.next_wave, 4)
        self.assertGreater(handler.snapshot.possible_sums[0][0], 0)
        self.tick(700)
        handler.tick(manual=True)
        self.assertEqual(handler.snapshot.next_wave, 5)

    def test_shipped_and_legacy_rows_share_labels_without_rewriting_custom_events(self):
        path = Path(get_resources_dir(), "db", "maps.db")
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        shipped = load_map_by_name(db, MAP_NAME)
        labels = ["玩家1 陆", "交晶点 空", "随机建筑 陆/空", "分兵两路 陆/空",
                  "主矿间 陆/空", "主矿间 陆"] + ["最近基地 陆"] * 8
        self.assertEqual([row["event"] for row in shipped[1:]], labels)
        self.assertEqual(set(Schedule.parse(shipped).waves), set(range(1, 15)))
        state.is_in_game = False
        legacy = timeline() + [event(t, "左侧", "T5") for t in range(1980, 2521, 180)]
        for rows in (shipped, legacy):
            with self.subTest(first=rows[1]["event"]):
                self.rows[:] = rows + [event(720, "自定义左侧")]
                handler = self.select()
                self.assertEqual(set(handler.schedule.waves), set(range(1, 15)))
                for wave, label in enumerate(labels, 1):
                    item = self.table.item(wave, 1)
                    self.assertEqual(" ".join(item.text().split()), label)
                    self.assertNotIn("左侧", item.toolTip())
                self.assertEqual(self.table.item(2, 1).toolTip(), "水晶投放处 · 空")
                self.assertEqual(self.table.item(15, 1).text(), "自定义左侧")
                self.assertEqual(len(handler.schedule.static), 2)
        self.assertEqual(legacy[1]["event"], "左侧地面")
        state.is_in_game = True
        self.rows[:] = shipped
        self.select()
        self.tick(650)
        self.assertTrue(self.row(4)[1].startswith("分兵两路 陆/空\n第4波"))
        self.assertNotIn("波", self.row(5)[1])
        self.assertEqual(self.row(5)[2:4], ["T5", "Default.mp3"])
        self.assertIn("双方各一座随机建筑", self.table.item(4, 1).toolTip())
        self.assertEqual(set(self.toast.map_alerts), {"map_event_tvp_4"})
        message = self.toast.map_alerts["map_event_tvp_4"].update_message.call_args.args[0]
        self.assertTrue(message.startswith("分兵两路，双方各一座随机建筑 · 陆/空｜第4波"))

    def test_mixed_duplicate_fallback_uses_full_description_and_no_wave_number(self):
        self.rows.append(event(210, "玩家1 陆"))
        self.assertIsNone(self.select())
        self.tick(690)
        self.assertEqual(set(self.toast.map_alerts), {"map_event_4"})
        message = self.toast.map_alerts["map_event_4"].update_message.call_args.args[0]
        self.assertTrue(message.startswith("分兵两路，双方各一座随机建筑 · 陆/空｜30秒后 12:00"))
        self.assertNotIn("第4波", message)
        self.assertIn("T3", message)

    def test_narrow_table_preserves_routes_and_reset_restores_standard_tooltips(self):
        self.table.resize(165, 175)
        self.app.processEvents()
        handler = self.select()
        self.tick(650)
        for wave, route in ((5, "陆/空"), (6, "陆")):
            self.assertEqual(self.row(wave)[1].split(), ["主矿间", route])
        self.assertIn("第4波", self.row(4)[1])
        self.assertIn("双方各一座随机建筑", self.table.item(4, 1).toolTip())
        handler.reset()
        self.assertEqual(self.table.item(2, 1).text().split(), ["交晶点", "空"])
        self.assertEqual(self.table.item(2, 1).toolTip(), "水晶投放处 · 空")

    def test_overtime_beyond_database_has_target_without_invented_metadata(self):
        state.game_time = 2350
        handler = self.select()
        self.assertEqual(handler.snapshot.next_wave, 15)
        self.assertTrue(self.row(15)[1].startswith("最近基地 陆\n第15波"))
        self.assertEqual(self.row(15)[2:], ["", "", ""])
        message = self.toast.map_alerts["map_event_tvp_15"].update_message.call_args.args[0]
        self.assertTrue(message.startswith("最近的基地类建筑 · 陆｜第15波"))

    def test_countdown_reload_warning_wait_and_same_second_confirmation(self):
        state.active_mutators = ["HeroesFromtheStorm"]
        handler = self.select()
        self.tick(30)
        self.assertIn("map_event_tvp_static_0", self.toast.map_alerts)
        self.tick(183)
        self.assertEqual(self.w.countdown_label.text(), "(0:30)")
        key = "map_event_tvp_1"
        self.assertEqual(set(self.toast.map_alerts), {key})
        presenter = self.toast.map_alerts[key]
        text = presenter.update_message.call_args.args[0]
        self.assertTrue(text.startswith("玩家1 · 陆｜30秒后进入第1波窗口"))
        self.assertIn("30秒后", text)
        self.assertIn("风暴: 雷", text)
        self.assertIn("注意单位: 单位", text)
        self.tick(204)
        self.assertIs(handler, self.select())
        self.tick(205)
        sounds = [call.kwargs["sound_filename"] for call in presenter.update_message.call_args_list]
        self.assertEqual(sounds.count("one.mp3"), 1)
        self.assertEqual(self.tracker.starts, 1)
        self.tick(213)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        waiting = presenter.update_message.call_args
        self.assertIn("第1波随时可能出现", waiting.args[0])
        self.assertIn("T1", waiting.args[0])
        self.assertIn("风暴: 雷", waiting.args[0])
        self.assertIn("注意单位: 单位", waiting.args[0])
        self.assertEqual(waiting.args[1], config.MAP_ALERT_NORMAL_COLOR)
        self.assertIsNone(waiting.kwargs["sound_filename"])
        self.assertNotIn(key, self.toast.warning_flash_states)
        count = presenter.update_message.call_count
        self.tick(213)
        self.tick(214)
        self.assertEqual(presenter.update_message.call_count, count)
        self.hit(213, confirmed=214)
        self.tick(214)
        self.assertIs(self.toast.map_alerts[key], presenter)
        confirmed = presenter.update_message.call_args
        self.assertIn("玩家1 · 陆｜已发现第1波", confirmed.args[0])
        self.assertNotIn("随时可能出现", confirmed.args[0])
        self.assertIn("注意单位: 单位", confirmed.args[0])
        self.assertIsNone(confirmed.kwargs["sound_filename"])
        self.assertNotIn(key, self.toast.warning_flash_states)
        self.assertEqual(self.row(1)[:3], ["03:33", "玩家1 陆 ✓", "T1"])
        self.assertEqual(handler.snapshot.next_wave, 2)
        self.assertEqual(self.w.countdown_label.text(), "(2:32)")
        self.tick(None)
        self.tick(218)
        self.select()
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.assertEqual(presenter.update_message.call_count, count + 1)
        self.tick(219)
        self.assertNotIn(key, self.toast.map_alerts)

    def test_zero_seconds_keeps_waiting_but_skips_confirmation(self):
        config.VERMILLION_WAIT_SECONDS = 0
        self.select()
        self.tick(213)
        self.assertIn("map_event_tvp_1", self.toast.map_alerts)
        self.hit(213, confirmed=214)
        self.tick(214)
        self.assertNotIn("map_event_tvp_1", self.toast.map_alerts)

    def test_confirmation_without_prior_wait_and_reset(self):
        config.VERMILLION_WAIT_SECONDS = 2
        handler = self.select()
        self.tick(212)
        self.hit(213)
        self.tick(213)
        key = "map_event_tvp_1"
        presenter = self.toast.map_alerts[key]
        self.assertIn("已发现第1波", presenter.update_message.call_args.args[0])
        self.assertNotIn(key, self.toast.warning_flash_states)
        self.tick(214)
        handler.reset()
        self.assertNotIn(key, self.toast.map_alerts)
        self.tick(1)
        self.assertNotIn(key, self.toast.map_alerts)

    def test_waiting_toast_stays_through_pause_and_ends_at_timeout(self):
        h = self.select()
        self.tick(212)
        self.tick(214)
        key = "map_event_tvp_1"
        presenter = self.toast.map_alerts[key]
        count = presenter.update_message.call_count
        self.tick(216)
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.tick(224)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        self.tick(None)
        self.assertEqual(h.snapshot.next_wave, 1)
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.assertEqual(presenter.update_message.call_count, count)
        with self.assertLogs("src.map_handlers.vermillion.handler", "WARNING") as log:
            self.tick(225)
            self.tick(226)
        self.assertEqual(len(log.output), 1)
        self.assertIn("TVP wave=1 unconfirmed", log.output[0])
        self.assertIn("frames=42", log.output[0])
        self.assertEqual(self.row(1)[0], "--:--")
        self.assertEqual(self.row(1)[1].split(), ["玩家1", "陆", "未确认"])
        self.assertFalse(self.toast.map_alerts)
        self.tick(500)
        self.assertEqual(h.snapshot.next_wave, 3)
        self.assertEqual(set(self.toast.map_alerts), {"map_event_tvp_3"})

    def test_timed_wait_expires_once_without_ending_prediction(self):
        config.VERMILLION_WAIT_PERSISTENT = False
        config.VERMILLION_WAIT_SECONDS = 3
        handler = self.select()
        key = "map_event_tvp_1"
        self.tick(212)
        presenter = self.toast.map_alerts[key]
        self.assertIn("01秒后进入", presenter.update_message.call_args.args[0])
        self.tick(213)
        self.assertIn("随时可能出现", presenter.update_message.call_args.args[0])
        self.assertIsNone(presenter.update_message.call_args.kwargs["sound_filename"])
        self.tick(None)
        self.tick(215)
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.tick(216)
        self.assertNotIn(key, self.toast.map_alerts)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        self.select()
        self.tick(217)
        self.assertNotIn(key, self.toast.map_alerts)
        self.hit(213, confirmed=217)
        self.tick(217)
        self.assertEqual(handler.snapshot.next_wave, 2)
        self.tick(366)
        self.assertIn("map_event_tvp_2", self.toast.map_alerts)
        self.hit(366, confirmed=367)
        self.tick(367)
        self.assertNotIn("map_event_tvp_2", self.toast.map_alerts)

    def test_timed_wait_starts_on_mid_window_selection_and_resets_with_game(self):
        config.VERMILLION_WAIT_PERSISTENT = False
        config.VERMILLION_WAIT_SECONDS = 1
        state.game_time = 500
        handler = self.select()
        key = "map_event_tvp_3"
        self.assertIn(key, self.toast.map_alerts)
        self.tick(501)
        self.assertNotIn(key, self.toast.map_alerts)
        handler.reset()
        self.tick(502)
        self.assertIn(key, self.toast.map_alerts)

    def test_mid_window_start_and_hidden_toast_recovery_are_silent(self):
        state.game_time = 500
        self.select()
        key = "map_event_tvp_3"
        presenter = self.toast.map_alerts[key]
        self.assertIn("第3波随时可能出现", presenter.update_message.call_args.args[0])
        presenter.isVisible.return_value = False
        self.tick(501)
        presenter.isVisible.return_value = True
        self.tick(502)
        self.select()
        self.tick(510)
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.assertEqual(presenter.update_message.call_count, 2)
        for call in presenter.update_message.call_args_list:
            self.assertIsNone(call.kwargs["sound_filename"])
        self.assertNotIn(key, self.toast.warning_flash_states)

    def test_missing_window_does_not_consume_warning_sound(self):
        self.select()
        with patch("src.presentation_modules.toast_manager.get_sc2_window_geometry",
                   return_value=None):
            self.tick(204)
        self.tick(205)
        presenter = self.toast.map_alerts["map_event_tvp_1"]
        self.assertEqual(presenter.update_message.call_args.kwargs["sound_filename"], "one.mp3")
        self.tick(206)
        self.assertIsNone(presenter.update_message.call_args.kwargs["sound_filename"])

    def reach_fifth_wave(self):
        handler = self.select()
        for t in (213, 366, 588, 703):
            self.hit(t)
            self.tick(t)
        self.tick(783)  # 13:03
        key = "map_event_tvp_5"
        self.assertEqual(set(self.toast.map_alerts), {key})
        self.assertEqual(self.w.countdown_label.text(), "(0:30)")
        self.assertEqual(self.row(5)[0], "14:18")
        self.assertIn("13:33～15:03", self.row(5)[1].replace("\n", ""))
        self.tick(803)
        presenter = self.toast.map_alerts[key]
        self.assertEqual(presenter.update_message.call_args.kwargs["sound_filename"], "Default.mp3")
        self.select()
        self.tick(813)  # 13:33
        self.assertIn("第5波随时可能出现", presenter.update_message.call_args.args[0])
        self.assertIsNone(presenter.update_message.call_args.kwargs["sound_filename"])
        self.assertNotIn(key, self.toast.warning_flash_states)
        count = presenter.update_message.call_count
        self.tick(816)
        self.tick(858)  # 14:18
        self.assertEqual(handler.snapshot.next_wave, 5)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        self.assertIs(self.toast.map_alerts[key], presenter)
        self.assertEqual(presenter.update_message.call_count, count)
        return handler

    def test_fifth_wave_uses_first_sighting_instead_of_late_confirmation(self):
        config.VERMILLION_WAIT_SECONDS = 3
        h = self.reach_fifth_wave()
        self.hit(872, confirmed=873)
        self.tick(873)
        self.assertEqual(self.row(5)[0], "14:32")
        self.assertEqual(h.snapshot.next_wave, 6)
        presenter = self.toast.map_alerts["map_event_tvp_5"]
        self.assertIn("已发现第5波", presenter.update_message.call_args.args[0])
        self.tick(875)
        self.assertIs(self.toast.map_alerts["map_event_tvp_5"], presenter)
        self.tick(876)
        self.assertNotIn("map_event_tvp_5", self.toast.map_alerts)

    def test_missed_fifth_wave_waits_for_deadline_then_advances(self):
        h = self.reach_fifth_wave()
        self.tick(905)
        self.assertEqual(h.snapshot.next_wave, 5)
        self.assertEqual(set(self.toast.map_alerts), {"map_event_tvp_5"})
        self.tick(h.snapshot.confirm_deadline + 1)
        self.assertEqual(self.row(5)[0], "--:--")
        self.assertIn("未确认", self.row(5)[1])
        self.assertEqual(h.snapshot.next_wave, 6)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        self.assertEqual(set(self.toast.map_alerts), {"map_event_tvp_6"})

    def test_split_and_later_evidence_from_225926(self):
        h = self.select()
        for t, center in [(365, (26, 133)), (485, (239, 41)), (810, (232, 40)), (813, (141, 225))]:
            self.hit(t, center)
            self.tick(t)
        self.assertEqual(h.snapshot.next_wave, 5)
        self.assertEqual(self.w.countdown_label.text(), "(待出现)")
        self.assertIn("13:33～15:04", self.row(5)[1].replace("\n", ""))
        self.assertEqual(self.row(5)[3], "Default.mp3")
        self.hit(892, (237, 41))
        self.tick(892)
        self.assertEqual(len(h.snapshot.rows[3].observation_ids), 2)
        self.assertEqual(self.row(4)[0], "13:30")
        self.assertEqual(self.row(5)[0], "14:52")
        self.assertEqual(h.snapshot.next_wave, 6)
        for t in (997, 1333, 1407):
            self.hit(t, (249, 222))
            self.tick(t)
        self.assertEqual(h.snapshot.next_wave, 9)
        self.assertEqual(self.row(9)[0], "27:03")
        self.assertEqual(set(self.toast.map_alerts), {"map_event_tvp_8"})
        self.tick(1412)
        self.assertFalse(self.toast.map_alerts)

    def test_old_overtime_replaced_and_user_event_preserved(self):
        self.rows.append(event(210, "自定义事件"))
        self.select()
        self.tick(190)
        self.assertEqual(len(self.toast.map_alerts), 2)
        self.tick(1600)
        self.assertFalse(any(self.table.item(i, 0).text() == "30:00"
                             for i in range(self.table.rowCount())))
        self.hit(1624)
        self.tick(1624)
        self.assertEqual(self.row(10)[0], "29:04")
        self.assertEqual(self.row(10)[3], "ten.mp3")
        self.tick(1790)
        self.assertFalse(self.toast.map_alerts)
        self.assertEqual(self.row(11)[2:], ["", "", ""])

    def test_unrecognized_or_duplicate_schedule_keeps_static_manager(self):
        self.select()
        self.tick(183)
        self.rows.append(dict(self.rows[1]))
        self.assertIsNone(self.select())
        self.assertIsNone(self.tracker.session)
        self.assertEqual(self.table.rowCount(), len(self.rows))
        self.assertTrue(self.w.countdown_label.isHidden())
        self.tick(184)
        self.assertIn("map_event_1", self.toast.map_alerts)
        self.assertNotIn("map_event_tvp_1", self.toast.map_alerts)
        self.rows.clear()
        self.assertIsNone(self.select())
        self.assertEqual(self.table.rowCount(), 0)

    def test_session_pause_and_future_frame(self):
        state.is_in_game = False
        h = self.select()
        self.assertFalse(self.tracker.starts)
        state.is_in_game = True
        self.tick(212)
        first = self.tracker.session
        self.hit(212, confirmed=214)
        self.tick(213)
        self.assertEqual(h.snapshot.next_wave, 1)
        self.tick(214)
        self.assertEqual(h.snapshot.next_wave, 2)
        state.current_game_id = "B"
        self.tick(210)
        self.hit(212, session=first)
        self.tick(213)
        self.assertEqual(h.snapshot.next_wave, 1)
        self.assertNotEqual(first, self.tracker.session)
        state.is_in_game = False
        self.tick(None)
        self.assertIsNone(self.tracker.session)
        self.assertFalse(self.toast.map_alerts)

    def test_map_switch_restores_columns_and_height(self):
        self.table.resize(165, 175)
        self.select()
        self.tick(480)
        self.assertIn("map_event_tvp_3", self.toast.map_alerts)
        self.assertIn("\n", self.row(3)[1])
        self.assertGreater(self.table.rowHeight(3), self.table.verticalHeader().defaultSectionSize())
        self.select("死亡摇篮")
        self.assertNotIn("map_event_tvp_3", self.toast.map_alerts)
        self.assertIsNone(self.tracker.session)
        self.assertIsNone(self.w.vermillion_handler)
        self.assertTrue(self.w.countdown_label.isHidden())
        self.assertEqual(self.table.rowHeight(3), self.table.verticalHeader().defaultSectionSize())
        self.assertTrue(self.table.isColumnHidden(3))
        self.assertTrue(self.table.isColumnHidden(4))

    def test_new_game_reset_and_exit(self):
        h = self.select()
        self.tick(204)
        runtime = AppRuntime(self.w)
        runtime.reset_game_info()
        self.assertIsNone(self.tracker.session)
        self.assertFalse(self.toast.map_alerts)
        self.tick(205)
        self.assertIsNotNone(self.tracker.session)
        runtime.safe_exit()
        self.w.logger.error.assert_not_called()
        self.assertIsNone(self.tracker.session)
        h.tick()
        self.assertIsNone(self.tracker.session)

    def test_close_cannot_restart_on_queued_tick(self):
        self.select()
        self.tick(204)
        AppRuntime(self.w).cleanup_on_close()
        self.tick(205)
        self.assertIsNone(self.tracker.session)
        self.assertFalse(self.toast.map_alerts)
