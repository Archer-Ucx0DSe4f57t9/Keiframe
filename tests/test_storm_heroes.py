import unittest
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.map_handlers.storm_heroes import (
    StormTimeline, Wave, forecast, granted_at, storm_active,
)


def rows(*entries):
    return [{"time": {"value": t}, "event": event} for t, event in entries]


class StormHeroesTests(unittest.TestCase):
    def test_mission_clock_and_random_groups(self):
        for second, count in [(0, 1), (294, 1), (295, 3), (384, 3), (385, 4),
                              (834, 8), (835, 9), (894, 9), (895, 10),
                              (1194, 14), (1195, 15), (1224, 15), (1225, 16),
                              (3600, 95)]:
            self.assertEqual(granted_at(second), count)
        self.assertEqual(forecast([Wave(1600, "b"), Wave(1500, "a"), Wave(1700, "c")]),
                         {"a": "雷泰德技诺炸", "b": "泽主烤123", "c": "123123"})

    def test_empty_wave_starts_timer_but_rejected_call_does_not(self):
        point = (0, 0)
        result = forecast([Wave(100, "first", origin=point), Wave(290, "empty", origin=point),
                           Wave(298, "near", origin=(3, 0)), Wave(300, "ok", 1, point),
                           Wave(301, "far", origin=(0, 5))])
        self.assertEqual(result, {"first": "雷", "empty": "", "ok": "泰", "far": "德"})

    def test_same_second_and_zero_balance(self):
        timeline = StormTimeline("死亡摇篮", rows((60, "说明"), (240, "T1"), (360, "T2")))
        thefts = (Wave(360, "tie", 1), Wave(370, "empty", 1), Wave(385, "next", 1))
        expected = {"map_event_1": "雷", "map_event_2": "泰德", "tie": "",
                    "empty": "", "next": "技"}
        self.assertEqual(timeline.predictions(thefts), expected)
        self.assertEqual(timeline.predictions(thefts), expected)

    def test_theft_spends_one_and_old_stage_does_not_spend_again(self):
        manager = import_module("src.map_handlers.Cradle of Death.wave_manager")
        waves = manager.CradleOfDeathWaveManager(Mock())
        timeline = StormTimeline("死亡摇篮", rows((240, "T1"), (360, "T2"), (540, "T3")))
        waves.on_phase_started(1, 240)
        result = timeline.predictions(waves.storm_waves())
        self.assertEqual(result["cradle_of_death_phase_1_wave_1"], "技")
        self.assertEqual(result["map_event_2"], "诺")
        # A skipped update must not cancel the first steal, which preceded the jump.
        waves.on_phase_started(2, 500)
        remaining = waves.storm_waves()
        self.assertEqual([w.second for w in remaining], [428, 625, 685, 805])
        self.assertEqual(timeline.predictions(remaining)["map_event_2"], "诺")
        waves.reset()
        self.assertEqual(timeline.predictions(waves.storm_waves())["map_event_2"], "技诺")

    def test_map_categories_and_multi_lane_caps(self):
        def codes(name, *entries):
            return StormTimeline(name, rows(*entries)).predictions()

        self.assertEqual(codes("往日神庙-A", (900, "后"), (930, "空投-背"), (970, "撕裂-左"),
                               (1080, "左+右"), (1200, "中")),
                         {"map_event_3": "雷泰", "map_event_4": "德技诺炸泽主"})
        self.assertEqual(codes("机会渺茫-神", (300, "上"), (330, "【红】")),
                         {"map_event_0": "雷", "map_event_1": "泰德"})
        self.assertEqual(codes("湮灭快车", (300, "上车"), (360, "下红"), (720, "奖励车")),
                         {"map_event_1": "雷泰德"})
        self.assertEqual(codes("虚空撕裂-左", (240, "撕裂1"), (300, "右")),
                         {"map_event_1": "雷泰德"})
        self.assertEqual(codes("聚铁成兵", (60, "说明"), (225, "上"), (390, "下")),
                         {"map_event_1": "雷", "map_event_2": "泰德技"})
        for name in ("营救矿工", "黑暗杀星"):
            self.assertEqual(codes(name, (300, "左")), {})

    def test_independent_scenarios(self):
        launch = StormTimeline("虚空降临", rows((180, "右"), (300, "奖励"), (310, "左")))
        self.assertEqual(launch.predictions(),
                         {"map_event_0": "雷", "map_event_1": "泰德/无", "map_event_2": "无/泰德"})
        temple = StormTimeline("往日神庙-B", rows((1080, "？左/中")))
        self.assertEqual(temple.predictions()["map_event_0"], "雷/雷泰德技诺炸")

    def test_non_spawning_temple_rows_and_split_lanes(self):
        temple = StormTimeline("往日神庙-B", rows(
            (815, "右"), (825, "撕裂-右"), (1220, "后"), (1350, "双侧")
        ))
        self.assertEqual(temple.predictions(), {"map_event_0": "雷", "map_event_3": "泰德"})
        split = StormTimeline("虚空撕裂-右", rows(
            (240, "左"), (480, "右"), (600, "左"), (840, "左"), (960, "右"),
            (1200, "左"), (1320, "右"), (1560, "左"), (1740, "左+右"),
        ))
        self.assertEqual(split.predictions()["map_event_8"], "23123123")

    def test_mutator_identifiers(self):
        for key in ("HeroesFromtheStorm", "HeroesFromTheStorm"):
            self.assertTrue(storm_active([key]))
        self.assertFalse(storm_active(None))
        self.assertFalse(storm_active(["Blizzard"]))


class MalwarfareStormTests(unittest.TestCase):
    def test_pause_reload_and_node_transition(self):
        from PyQt5.QtWidgets import QApplication, QTableWidget
        from src import config, game_state_service
        from src.game_time_handler import update_game_time
        from src.map_handlers import map_loader

        app = QApplication.instance() or QApplication(["storm-test", "-platform", "offscreen"])
        self.assertIsNotNone(app)
        state = game_state_service.GlobalState()
        state.is_in_game = True
        state.active_mutators = ["HeroesFromtheStorm"]
        handler = SimpleNamespace(lang="zh", get_latest_data=Mock())
        window = SimpleNamespace(
            game_state=state, logger=Mock(), toast_manager=Mock(), table_area=QTableWidget(),
            combo_box=Mock(), map_version_group=Mock(), maps_db=None, manual_map_selection=True,
            malwarfare_handler=handler, countdown_label=Mock(), time_label=Mock(),
            _last_dispatch_game_second=None,
        )
        window.combo_box.count.return_value = 0
        data = [{"count": node, "time": {"label": label}, "event": event, "army": "",
                 "sound": "", "hero": ""}
                for node, label, event in [(0, "0:01", "3:36红点"), (1, "2:25", "T1"),
                                           (1, "2:20", "压制塔"), (2, "2:30", "T2")]]

        def tick(now, node, countdown, paused=False):
            state.game_time = now
            handler.get_latest_data.return_value = {
                "n": node, "time": countdown, "is_paused": paused,
            }
            update_game_time(window)
            window.logger.error.assert_not_called()

        def tooltip(row):
            return window.table_area.item(row, 2).toolTip()

        with (patch.object(game_state_service, "state", state),
              patch.object(config, "current_game_language", "zh"),
              patch.object(config, "MAP_ALERT_SECONDS", 30),
              patch.object(map_loader, "load_map_by_name", return_value=data)):
            map_loader.handle_map_selection(window, "净网行动")
            tick(260, 1, "2:40")
            self.assertIn("雷诺", tooltip(0))
            self.assertEqual(tooltip(1), "预计无英雄")
            tick(299, 1, "2:40", paused=True)
            tick(300, 1, "2:40")
            self.assertIn("泰凯斯、德哈卡", tooltip(1))
            messages = {call.args[0]: call.args[2]
                        for call in window.toast_manager.show_map_countdown_alert.call_args_list}
            self.assertIn("风暴预计: 泰德", messages["special_event_1"])
            self.assertNotIn("风暴", messages["special_event_2"])
            tick(315, 1, "2:25")
            tick(320, 1, "2:20")
            self.assertEqual(tooltip(2), "")
            tick(400, 2, "2:45")
            self.assertIn("凯拉克斯", tooltip(3))
            self.assertNotIn("泰凯斯", tooltip(3))
            map_loader.handle_map_selection(window, "净网行动")
            tick(400, 2, "2:45")
            self.assertIn("泰凯斯、德哈卡", tooltip(1))
            self.assertNotIn("泰凯斯", tooltip(3))
            window.map_event_manager.reset_storm()
            self.assertEqual(tooltip(1), "")
            tick(400, 2, "2:45")
            self.assertIn("泰凯斯、德哈卡、凯拉克斯", tooltip(3))
