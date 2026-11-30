# -*- coding: utf-8 -*-

import unittest

from importlib import import_module

CradleOfDeathPhaseDetector = import_module("src.map_handlers.Cradle of Death.phase_detector").CradleOfDeathPhaseDetector


class CradleOfDeathPhaseDetectorTest(unittest.TestCase):
    def test_first_reading_around_six_fifty_only_builds_baseline(self):
        detector = CradleOfDeathPhaseDetector()

        detector.update(412, 35)

        self.assertEqual([], detector.consume_events())
        self.assertEqual(412, detector.get_state()["last_valid_countdown_seconds"])
        self.assertEqual(35, detector.get_state()["last_valid_game_seconds"])
        self.assertIsNone(detector.get_state()["candidate"])
        self.assertEqual(0, detector.get_state()["current_phase"])

    def test_normal_decrement_does_not_trigger(self):
        detector = CradleOfDeathPhaseDetector()

        for offset in range(8):
            detector.update(900 - offset, 100 + offset)

        self.assertEqual([], detector.consume_events())
        self.assertIsNone(detector.get_state()["candidate"])
        self.assertEqual(0, detector.get_state()["current_phase"])

    def test_missing_readings_during_red_flash_do_not_trigger(self):
        detector = CradleOfDeathPhaseDetector()

        detector.update(95, 200)
        # No update calls for unreadable flashing frames.

        self.assertEqual([], detector.consume_events())
        self.assertEqual(95, detector.get_state()["last_valid_countdown_seconds"])
        self.assertEqual(200, detector.get_state()["last_valid_game_seconds"])
        self.assertIsNone(detector.get_state()["candidate"])

    def test_same_countdown_after_missing_readings_does_not_trigger(self):
        detector = CradleOfDeathPhaseDetector()

        detector.update(88, 200)
        detector.update(88, 205)

        self.assertEqual([], detector.consume_events())
        self.assertIsNone(detector.get_state()["candidate"])

    def test_large_increase_after_missing_readings_triggers_candidate(self):
        detector = CradleOfDeathPhaseDetector()

        detector.update(88, 200)
        detector.update(547, 205)

        candidate = detector.get_state()["candidate"]
        self.assertIsNotNone(candidate)
        self.assertEqual(205, candidate["candidate_first_game_second"])
        self.assertEqual(547, candidate["candidate_countdown_seconds"])
        self.assertEqual(464, candidate["candidate_increase_amount"])
        self.assertEqual([], detector.consume_events())

    def test_single_low_reading_followed_by_recovery(self):
        detector = CradleOfDeathPhaseDetector()
        for t, value in enumerate((700, 219, 698, 697, 696), 100):
            detector.update(value, t)
        self.assertEqual([], detector.consume_events())

    def test_last_second_bonus_after_red_flash_anchors_first_recovered_reading(self):
        # At game second 600 the display reads 1:30. At 689, 0:01 becomes 7:31.
        # Red frames have no digits and the handler skips them completely.
        for delay in (0, 4, 35):
            with self.subTest(delay=delay):
                detector = CradleOfDeathPhaseDetector()
                detector.update(90, 600)
                first_seen = 689 + delay
                remaining = 451 - delay
                detector.update(remaining, first_seen)
                detector.update(remaining - 1, first_seen + 1)
                self.assertEqual([], detector.consume_events())
                detector.update(remaining - 2, first_seen + 2)
                self.assertEqual([{
                    "phase": 1,
                    "phase_start_game_second": first_seen,
                    "detected_countdown_seconds": remaining,
                    "increase_amount": 450,
                }], detector.consume_events())

    def test_stale_baseline_cannot_turn_a_7_31_reading_into_a_single_bonus(self):
        detector = CradleOfDeathPhaseDetector()
        detector.update(90, 600)
        # The deadline has moved from 690 to 1351, outside one phase increase.
        for elapsed in range(3):
            detector.update(451 - elapsed, 900 + elapsed)
        self.assertEqual([], detector.consume_events())
        self.assertEqual(0, detector.get_state()["current_phase"])

    def test_first_high_frame_in_same_game_second_anchors_phase(self):
        detector = CradleOfDeathPhaseDetector()
        for t, value in ((100, 300), (100, 780), (100, 780), (101, 779), (102, 778)):
            detector.update(value, t)
        self.assertEqual(100, detector.consume_events()[0]["phase_start_game_second"])

    def test_single_frame_ocr_error_large_increase_then_recovery_does_not_confirm(self):
        detector = CradleOfDeathPhaseDetector()

        detector.update(500, 100)
        detector.update(950, 101)
        self.assertIsNotNone(detector.get_state()["candidate"])
        detector.update(498, 102)
        detector.update(497, 103)

        self.assertEqual([], detector.consume_events())
        self.assertIsNone(detector.get_state()["candidate"])
        self.assertEqual(0, detector.get_state()["current_phase"])

    def test_increase_boundaries(self):
        for increase, expected in ((419, False), (420, True), (540, True), (541, False)):
            with self.subTest(increase=increase):
                detector = CradleOfDeathPhaseDetector()
                detector.update(600, 100)
                for elapsed in (10, 11, 12):
                    detector.update(600 - elapsed + increase, 100 + elapsed)
                self.assertEqual(bool(detector.consume_events()), expected)

    def test_increase_450_confirms_phase(self):
        detector = CradleOfDeathPhaseDetector()

        event = self._trigger_next_phase(detector, 100, 600, increase_amount=450)

        self.assertEqual(
            {
                "phase": 1,
                "phase_start_game_second": 110,
                "detected_countdown_seconds": 1040,
                "increase_amount": 450,
            },
            event,
        )
        self.assertEqual(1, detector.get_state()["current_phase"])

    def test_three_changes_produce_phases_one_two_three(self):
        detector = CradleOfDeathPhaseDetector()

        events = [
            self._trigger_next_phase(detector, 100, 600),
            self._trigger_next_phase_from_state(detector),
            self._trigger_next_phase_from_state(detector),
        ]

        self.assertEqual([1, 2, 3], [event["phase"] for event in events])
        self.assertEqual(3, detector.get_state()["current_phase"])

    def test_fourth_change_does_not_produce_phase_four(self):
        detector = CradleOfDeathPhaseDetector()

        self._trigger_next_phase(detector, 100, 600)
        self._trigger_next_phase_from_state(detector)
        self._trigger_next_phase_from_state(detector)

        state = detector.get_state()
        countdown = state["last_valid_countdown_seconds"]
        game_time = state["last_valid_game_seconds"]
        detector.update(countdown - 10 + 450, game_time + 10)
        detector.update(countdown - 11 + 450, game_time + 11)
        detector.update(countdown - 12 + 450, game_time + 12)

        self.assertEqual([], detector.consume_events())
        self.assertIsNone(detector.get_state()["candidate"])
        self.assertEqual(3, detector.get_state()["current_phase"])

    def test_reset_clears_state(self):
        detector = CradleOfDeathPhaseDetector()

        self._trigger_next_phase(detector, 100, 600, consume=False)
        detector.reset()

        self.assertEqual([], detector.consume_events())
        self.assertEqual(
            {
                "last_valid_countdown_seconds": None,
                "last_valid_game_seconds": None,
                "current_phase": 0,
                "candidate": None,
                "cooldown_until_game_second": None,
                "pending_event_count": 0,
            },
            detector.get_state(),
        )

    @staticmethod
    def _trigger_next_phase(
        detector,
        start_game_time,
        start_countdown,
        increase_amount=450,
        consume=True,
    ):
        detector.update(start_countdown, start_game_time)
        first_countdown = start_countdown - 10 + increase_amount
        detector.update(first_countdown, start_game_time + 10)
        detector.update(first_countdown - 1, start_game_time + 11)
        detector.update(first_countdown - 2, start_game_time + 12)
        events = detector.consume_events()
        if consume:
            return events[0]
        return events

    @classmethod
    def _trigger_next_phase_from_state(cls, detector):
        state = detector.get_state()
        return cls._trigger_next_phase(
            detector,
            state["last_valid_game_seconds"] + 10,
            state["last_valid_countdown_seconds"] - 10,
        )


if __name__ == "__main__":
    unittest.main()
