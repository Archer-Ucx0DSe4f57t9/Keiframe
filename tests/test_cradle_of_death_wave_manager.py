import os
import sys
import unittest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import config
from importlib import import_module

CradleOfDeathWaveManager = import_module("src.map_handlers.Cradle of Death.wave_manager").CradleOfDeathWaveManager


class FakeToastManager:
    def __init__(self):
        self.active_alerts = {}
        self.show_calls = []
        self.remove_calls = []

    def show_map_countdown_alert(self, event_id, time_diff, message, is_in_game, sound_filename=None, default_color=None):
        self.active_alerts[event_id] = {
            "time_diff": time_diff,
            "message": message,
            "is_in_game": is_in_game,
            "sound_filename": sound_filename,
            "default_color": default_color,
        }
        self.show_calls.append((event_id, time_diff, message, is_in_game, sound_filename, default_color))

    def remove_alert(self, event_id):
        self.remove_calls.append(event_id)
        self.active_alerts.pop(event_id, None)

    def has_alert(self, event_id):
        return event_id in self.active_alerts


class CradleOfDeathWaveManagerTest(unittest.TestCase):
    def setUp(self):
        self.original_map_alert_seconds = config.MAP_ALERT_SECONDS
        self.toast_manager = FakeToastManager()
        self.manager = CradleOfDeathWaveManager(self.toast_manager)

    def tearDown(self):
        config.MAP_ALERT_SECONDS = self.original_map_alert_seconds

    def test_next_wave_is_read_only_and_tracks_only_current_phase(self):
        remaining = self.manager.get_next_wave_remaining_seconds
        self.assertIsNone(remaining(180))
        self.manager.on_phase_started(1, 180)
        before = self.manager.get_wave_states()
        self.assertEqual(remaining(320), 48)
        self.assertEqual(remaining(368), 120)
        self.assertIsNone(remaining(488))
        self.assertEqual(self.manager.get_wave_states(), before)
        self.assertFalse(self.toast_manager.show_calls)
        self.manager.update(338, True)
        self.assertEqual(remaining(338), 30)
        self.manager.on_phase_started(2, 338)
        self.assertEqual(remaining(338), 125)
        self.manager.reset()
        self.assertIsNone(remaining(338))

    def test_phase_1_creates_two_waves(self):
        self.manager.on_phase_started(1, 10)

        states = self.manager.get_wave_states()

        self.assertEqual(len(states), 2)
        self.assertEqual([state["phase"] for state in states], [1, 1])
        self.assertEqual([state["wave_index"] for state in states], [1, 2])
        self.assertEqual([state["phase_start_game_second"] for state in states], [10, 10])
        self.assertEqual([state["target_game_second"] for state in states], [198, 318])
        self.assertEqual([state["army_strength"] for state in states], ["t1", "t1"])
        self.assertEqual(
            [state["alert_id"] for state in states],
            ["cradle_of_death_phase_1_wave_1", "cradle_of_death_phase_1_wave_2"],
        )
        self.assertEqual([state["status"] for state in states], ["pending", "pending"])

    def test_phase_2_and_phase_3_create_three_waves_each(self):
        self.manager.on_phase_started(2, 1000)
        phase_2_states = self.manager.get_wave_states()

        self.assertEqual(len(phase_2_states), 3)
        self.assertEqual([state["target_game_second"] for state in phase_2_states], [1125, 1185, 1305])
        self.assertEqual([state["army_strength"] for state in phase_2_states], ["t1", "t2", "t2"])

        self.manager.reset()
        self.manager.on_phase_started(3, 2000)
        phase_3_states = self.manager.get_wave_states()

        self.assertEqual(len(phase_3_states), 3)
        self.assertEqual([state["target_game_second"] for state in phase_3_states], [2155, 2215, 2275])
        self.assertEqual([state["army_strength"] for state in phase_3_states], ["t3", "t3", "t3"])

    def test_alert_starts_fixed_thirty_seconds_before_target(self):
        config.MAP_ALERT_SECONDS = 45
        self.manager.on_phase_started(1, 0)

        self.manager.update(157, True)
        self.assertEqual(self.toast_manager.show_calls, [])
        self.assertEqual(self.manager.get_wave_states()[0]["status"], "pending")

        self.manager.update(158, True)

        self.assertEqual(len(self.toast_manager.show_calls), 1)
        self.assertEqual(
            self.toast_manager.show_calls[0],
            (
                "cradle_of_death_phase_1_wave_1",
                30,
                "30秒后  03:08\t偷车波次\tt1",
                True,
                "Default.mp3",
                None,
            ),
        )
        self.assertEqual(self.manager.get_wave_states()[0]["status"], "alerting")

    def test_every_wave_and_attention_unit(self):
        table = {1: [(188, "t1"), (308, "t1")],
                 2: [(125, "t1"), (185, "t2"), (305, "t2")],
                 3: [(155, "t3"), (215, "t3"), (275, "t3")]}
        for race, units in [(None, {}), ("Protoss", {"t3": "航母"}),
                            ("Terran", {"t2": "凤凰", "t3": "雷神"}),
                            ("Zerg", {"t2": "辊机", "t3": "雷兽"})]:
            for phase, entries in table.items():
                self.manager.reset()
                self.manager.on_phase_started(phase, 500)
                for offset, tier in entries:
                    self.manager.update(500 + offset - 30, True, race)
                    _, remaining, message, _, sound, _ = self.toast_manager.show_calls[-1]
                    self.assertEqual((remaining, sound), (30, "Default.mp3"))
                    self.assertIn("偷车波次", message)
                    self.assertTrue(message.endswith(tier + (" 注意单位: " + units[tier] if tier in units else "")))
                    self.manager.update(500 + offset, True, race)
                    self.assertFalse(self.toast_manager.active_alerts)

    def test_wave_completes_and_removes_toast_at_target_time(self):
        self.manager.on_phase_started(1, 0)
        self.manager.update(158, True)

        self.manager.update(188, True)

        self.assertEqual(self.manager.get_wave_states()[0]["status"], "completed")
        self.assertNotIn("cradle_of_death_phase_1_wave_1", self.toast_manager.active_alerts)
        self.assertEqual(self.toast_manager.remove_calls, ["cradle_of_death_phase_1_wave_1"])

    def test_next_phase_cancels_remaining_old_pending_waves(self):
        self.manager.on_phase_started(1, 0)
        self.manager.update(188, True)

        self.manager.on_phase_started(2, 200)
        states = self.manager.get_wave_states()

        self.assertEqual(states[0]["status"], "completed")
        self.assertEqual(states[1]["status"], "cancelled_by_next_phase")
        self.assertEqual([state["phase"] for state in states[2:]], [2, 2, 2])
        self.assertEqual([state["status"] for state in states[2:]], ["pending", "pending", "pending"])

    def test_next_phase_immediately_removes_alerting_old_toast(self):
        self.manager.on_phase_started(1, 0)
        self.manager.update(158, True)

        self.manager.on_phase_started(2, 160)
        states = self.manager.get_wave_states()

        self.assertEqual(states[0]["status"], "cancelled_by_next_phase")
        self.assertEqual(states[1]["status"], "cancelled_by_next_phase")
        self.assertNotIn("cradle_of_death_phase_1_wave_1", self.toast_manager.active_alerts)
        self.assertEqual(self.toast_manager.remove_calls, ["cradle_of_death_phase_1_wave_1"])

    def test_same_phase_repeated_input_does_not_duplicate_waves(self):
        self.manager.on_phase_started(2, 100)
        self.manager.on_phase_started(2, 120)

        states = self.manager.get_wave_states()

        self.assertEqual(len(states), 3)
        self.assertEqual([state["phase_start_game_second"] for state in states], [100, 100, 100])

    def test_repeated_update_for_same_game_second_does_not_reprocess(self):
        self.manager.on_phase_started(1, 0)

        self.manager.update(158, True)
        self.manager.update(158, True)

        self.assertEqual(len(self.toast_manager.show_calls), 1)
        self.assertEqual(self.toast_manager.show_calls[0][1], config.MAP_ALERT_SECONDS)

    def test_reset_clears_state_and_toasts(self):
        self.manager.on_phase_started(1, 0)
        self.manager.update(158, True)

        self.manager.reset()

        self.assertEqual(self.manager.get_wave_states(), [])
        self.assertEqual(self.toast_manager.active_alerts, {})
        self.assertEqual(self.toast_manager.remove_calls, ["cradle_of_death_phase_1_wave_1"])

    def test_clear_all_alerts_removes_toasts_without_clearing_states(self):
        self.manager.on_phase_started(1, 0)
        self.manager.update(158, True)

        self.manager.clear_all_alerts()

        self.assertEqual(len(self.manager.get_wave_states()), 2)
        self.assertEqual(self.toast_manager.active_alerts, {})
        self.assertEqual(self.toast_manager.remove_calls, ["cradle_of_death_phase_1_wave_1"])


if __name__ == "__main__":
    unittest.main()
