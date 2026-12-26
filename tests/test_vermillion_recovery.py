import unittest

from src.map_handlers.vermillion import (
    DisplayState, SpawnCandidate, SpawnZone, VermillionWavePredictor, WaveStatus,
)


def ping(t):
    return SpawnCandidate(str(t), t, SpawnZone.WEST_9)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.p = VermillionWavePredictor()

    def test_late_start_wave_three_has_no_missing_random_offset(self):
        s = self.p.advance(600, [ping(600)])
        self.assertEqual(s.next_wave, 4)
        self.assertAlmostEqual(s.estimated_sum, 56.7)
        self.assertEqual((s.window_start, s.window_end), (633, 724))
        self.assertTrue(all(r.first_seen is None for r in s.rows[:2]))

    def test_two_identical_observations_do_not_restore_unknown_ledger(self):
        # Hidden v3 could be +20 or +80. Even the same signs of v4, v5
        # do not imply the same sign of S5.
        s = self.p.advance(883, [ping(213), ping(713), ping(883)])
        self.assertEqual(s.next_wave, 6)
        self.assertIsNone(s.estimated_sum)
        self.assertEqual(s.uncertainty_reason, "incomplete_history")
        for value in (-10, 50):
            self.assertTrue(any(a <= value <= b for a, b in s.possible_sums))
        self.assertEqual((s.window_start, s.expected_at, s.window_end), (993, 1083, 1173))

    def test_certain_sign_can_be_recovered_without_claiming_exact_sum(self):
        s = self.p.advance(853, [ping(213), ping(713), ping(853)])
        self.assertEqual(s.next_wave, 6)
        self.assertIsNone(s.estimated_sum)
        # v3=+90 and -10, -50 still permits positive S5.
        self.assertEqual(s.window_end - s.window_start, 180)
        s = self.p.advance(998, [ping(998)])
        self.assertEqual(s.next_wave, 7)
        self.assertLess(s.possible_sums[-1][1], -3)
        self.assertEqual((s.window_start, s.window_end), (1263, 1353))
        self.assertIsNone(s.estimated_sum)

    def test_deadline_is_separate_from_window_and_inclusive(self):
        s = self.p.advance(588, [ping(213), ping(588)])
        self.assertEqual(s.window_end, 723)
        waiting = self.p.advance(724)
        self.assertEqual(waiting.next_wave, 4)
        self.assertEqual(waiting.display_state, DisplayState.WAITING)
        self.assertEqual(self.p.advance(s.confirm_deadline).next_wave, 4)
        s = self.p.advance(s.confirm_deadline + 1)
        self.assertEqual(s.next_wave, 5)
        self.assertEqual(s.rows[-1].status, WaveStatus.UNCONFIRMED)
        self.assertEqual(s.display_state, DisplayState.WAITING)
        self.assertEqual(s.window_end - s.window_start, 180)

    def test_late_confirmation_consumed_before_timeout(self):
        self.p.advance(224)
        e = SpawnCandidate("t", 222, SpawnZone.WEST_9, confirmed_at=225)
        s = self.p.advance(225, [e])
        self.assertEqual(s.rows[0].first_seen, 222)
        self.assertEqual(s.ground_delay, 12)

    def test_late_after_closed_wave_does_not_reopen_it(self):
        self.p.advance(225)
        s = self.p.advance(226, [ping(213)])
        self.assertIsNone(s.rows[0].first_seen)
        self.assertEqual(s.ground_delay, 3.3)

    def test_early_fifth_waits_during_fourth_timeout(self):
        s = self.p.advance(821, [ping(213), ping(585), ping(821)])
        self.assertEqual(s.next_wave, 4)
        s = self.p.advance(833)
        self.assertEqual(s.rows[3].status, WaveStatus.UNCONFIRMED)
        self.assertEqual(s.rows[4].first_seen, 821)

    def test_eighth_to_ninth_boundary_and_phase(self):
        for plan in (1499, 1500, 1501, 1529):
            with self.subTest(plan=plan):
                self.p.reset()
                s = self.p.advance(plan + 3, [ping(213), ping(plan + 3)])
                self.assertEqual(s.next_wave, 9)
                self.assertEqual(s.expected_at, max(plan, 1500) + 123)
                self.assertLessEqual(s.window_start, s.expected_at)
                self.assertGreaterEqual(s.window_end, s.expected_at)
                if plan == 1500:
                    self.assertEqual(s.window_start, 1623)
                    self.assertGreater(s.window_end, s.window_start)

    def test_late_eighth_sample_keeps_ninth_inside_its_window(self):
        s = self.p.advance(1534, [ping(213), ping(1534)])
        self.assertEqual(s.next_wave, 9)
        self.assertEqual(s.rows[-1].first_seen, 1534)
        self.assertEqual(s.expected_at, 1653)
        self.assertLessEqual(s.window_start, s.expected_at)
        self.assertLessEqual(s.expected_at, s.window_end)

    def test_missing_eighth_and_overtime_cycles(self):
        s = self.p.advance(1600, [ping(213), ping(1560)])
        self.assertEqual(s.next_wave, 9)
        self.assertEqual((s.window_start, s.window_end), (1623, 1653))
        self.assertTrue(all(r.first_seen is None for r in s.rows[1:]))
        s = self.p.advance(1780)
        self.assertEqual(s.next_wave, 10)
        self.assertEqual((s.window_start, s.window_end), (1743, 1773))
        s = self.p.advance(1900, [ping(1881)])
        self.assertEqual(s.next_wave, 12)
        self.assertEqual(s.expected_at, 2001)
        self.assertEqual(s.rows[10].first_seen, 1881)
        self.assertEqual(s.rows[9].status, WaveStatus.UNCONFIRMED)
        s = self.p.advance(2070)
        self.assertEqual(s.next_wave, 13)
        self.assertEqual(s.expected_at, 2121)

    def test_multi_window_jump_has_no_fabricated_times(self):
        s = self.p.advance(1250)
        self.assertEqual(s.next_wave, 7)
        self.assertEqual(s.display_state, DisplayState.WAITING)
        self.assertEqual(len(s.rows), 6)
        self.assertTrue(all(r.status == WaveStatus.UNCONFIRMED for r in s.rows))
        self.assertIsNone(s.estimated_sum)
        self.assertEqual(self.p.advance(1250), s)
