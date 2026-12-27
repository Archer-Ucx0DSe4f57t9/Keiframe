from dataclasses import replace
import unittest

from src.map_handlers.vermillion import (
    DisplayState, PingKind, PingObservation, SpawnCandidate, SpawnZone,
    VermillionWavePredictor, WaveStatus,
)
from src.map_handlers.vermillion.timing import Ledger, propagate


def marker(t, **kwargs):
    return SpawnCandidate(str(t), t, SpawnZone.WEST_9, **kwargs)


class PredictorTests(unittest.TestCase):
    def setUp(self):
        self.p = VermillionWavePredictor()

    def test_manual_waves_keep_hud_calibration_and_reach_overtime(self):
        for wave, second in enumerate((210, 360, 450, 780, 950, 1040, 1290, 1520, 1643), 1):
            self.p.advance(second)
            snap = self.p.confirm_manual()
            self.assertEqual(snap.next_wave, wave + 1)
            self.assertEqual(snap.rows[-1].first_seen, second)
            self.assertEqual(snap.rows[-1].status, WaveStatus.CONFIRMED)
            self.assertEqual(snap.ground_delay, 3.3)
            self.assertEqual(self.p.confirm_manual(), snap)
        self.assertAlmostEqual(snap.expected_at, 1763)
        self.p.reset()
        self.assertEqual(self.p.advance(213, [marker(213)]).next_wave, 2)

    def test_observation_preserves_first_sighting_and_rejects_gaps(self):
        event = PingObservation(
            "match", 7, PingKind.APPEARED, 55555.3, track_id="t",
            first_game_second=213, confirmed_game_second=215, last_empty_second=212,
            first_center_px=(22, 138), center_px=(35, 130), evidence=("pulse",),
        )
        location = (SpawnZone.WEST_9, (25.31, 88.4), (0.085, 0.53))
        candidate = SpawnCandidate.from_observation(event, *location)
        self.assertEqual(candidate.first_seen_range, (212, 213))
        self.assertEqual(candidate.evidence, ("pulse",))
        self.assertEqual(self.p.advance(215, [candidate]).ground_delay, 3)
        for kind in (PingKind.INTERRUPTED, PingKind.EMPTY, PingKind.MOVED, PingKind.LEFT):
            self.assertIsNone(SpawnCandidate.from_observation(replace(event, kind=kind), *location))
        for changes in (dict(coverage_valid=False), dict(first_game_second=None),
                        dict(confirmed_game_second=None), dict(first_center_px=None)):
            self.assertIsNone(SpawnCandidate.from_observation(replace(event, **changes), *location))

    def test_initial_countdown_and_independent_calibration(self):
        initial = self.p.advance(0)
        self.assertAlmostEqual(initial.expected_at, 213.3)
        self.assertEqual(initial.display_state, DisplayState.COUNTDOWN)
        second = self.p.advance(214, [marker(214)])
        self.assertEqual((second.ground_delay, second.expected_at), (4, 367))
        third = self.p.advance(368, [marker(368)])
        self.assertEqual((third.ground_delay, third.airdrop_delay), (4, 8))
        self.assertEqual((third.window_start, third.expected_at, third.window_end), (454, 544, 634))
        self.assertEqual(third.estimated_sum, 0)

    def test_calibration_edges(self):
        for t in (210, 222):
            with self.subTest(t=t):
                self.p.reset()
                s = self.p.advance(t, [marker(t)])
                self.assertEqual(s.ground_delay, t - 210)
                self.assertEqual(s.next_wave, 2)
        for t in (360, 362, 363, 375):
            with self.subTest(t=t):
                self.p.reset()
                s = self.p.advance(t, [marker(t)])
                self.assertEqual(s.ground_delay, 3.3)
                self.assertEqual(s.airdrop_delay, t - 360 if t >= 363 else 6.3)
                self.assertEqual(s.next_wave, 3)

    def test_invalid_times_do_not_calibrate(self):
        s = self.p.advance(400, [marker(t) for t in (209, 223, 359, 376)])
        self.assertEqual((s.ground_delay, s.airdrop_delay), (3.3, 6.3))
        self.assertEqual([r.status for r in s.rows], [WaveStatus.UNCONFIRMED] * 2)

    def test_missing_second_retains_first(self):
        s = self.p.advance(400, [marker(212)])
        self.assertEqual((s.ground_delay, s.airdrop_delay), (2, 5))
        self.assertEqual(s.rows[1].status, WaveStatus.UNCONFIRMED)

    def test_sign_and_zero_schedule(self):
        self.assertEqual(propagate(((0, 0),), ((-90, 90),), 4), ((0, 90),))
        self.assertEqual(propagate(((3, 3),), ((0, 0),), 4), ())
        self.assertEqual(propagate(((-1, -1),), ((-5, -1),), 5), ())
        self.assertEqual(propagate(((-10, 10),), ((4, 8),), 6), ((-6, 8),))

    def test_smoothing_and_conservative_windows(self):
        for offset, center in ((-3, 765), (0, 720), (1.5, 697.5), (3, 675)):
            with self.subTest(offset=offset):
                point, window, _ = Ledger(((offset, offset),), offset).forecast(4)
                self.assertEqual((point, window), (center, (630, 810)))
        self.assertEqual(Ledger(((-1, 12),), 8).forecast(4)[1], (630, 810))
        self.assertEqual(Ledger(((4, 6),), 5).forecast(4)[:2], (675, (630, 720)))
        self.assertEqual(Ledger(((-6, -4),), -5).forecast(4)[:2], (765, (720, 810)))

    def test_full_game_uses_plan_offsets_not_confirmations(self):
        # Offsets +45, -65, +62, -80, +68, -35.
        events = [213, 366, 588, 658, 965, 1003, 1331, 1408]
        s = self.p.advance(589, [marker(t, confirmed_at=t + 1) for t in events[:3]])
        self.assertEqual((s.window_start, s.expected_at, s.window_end), (633, 678, 723))
        before = self.p.advance(632)
        self.assertEqual(before.remaining, 1)
        self.assertEqual(self.p.advance(633).display_state, DisplayState.WAITING)
        for t in events[3:]:
            s = self.p.advance(t + 1, [marker(t, confirmed_at=t + 1)])
        self.assertEqual(s.next_wave, 9)
        self.assertEqual([r.first_seen for r in s.rows], events)
        self.assertEqual(s.estimated_sum, -5)
        self.assertEqual(s.expected_at, 1623)

    def test_repeat_and_reset(self):
        event = marker(214)
        first = self.p.advance(214, [event])
        self.assertEqual(first, self.p.advance(214, [event, event]))
        with self.assertRaises(ValueError):
            self.p.advance(213)
        with self.assertRaises(ValueError):
            self.p.advance(215, [marker(215, confirmed_at=216)])
        self.p.reset()
        self.p.reset()
        self.assertEqual(self.p.advance(0), VermillionWavePredictor().advance(0))
        self.assertEqual(first.rows, self.p.advance(214, [event]).rows)

    def test_invalid_or_unobserved_marker(self):
        for t in (float("nan"), float("inf"), -1):
            with self.assertRaises(ValueError):
                marker(t)
        with self.assertRaises(ValueError):
            marker(210, confirmed_at=209)
        s = self.p.advance(214, [marker(213, coverage_valid=False)])
        self.assertEqual(s.next_wave, 1)
        self.assertEqual(s.ground_delay, 3.3)
