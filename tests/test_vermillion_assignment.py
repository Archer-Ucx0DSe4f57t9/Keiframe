import unittest

from src.map_handlers.vermillion import (
    SpawnCandidate, SpawnZone, VermillionWavePredictor, WaveStatus,
)


W, NE, S, SE = SpawnZone


def ping(t, zone=W, *, key=None):
    return SpawnCandidate(key or str(t), t, zone)


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.p = VermillionWavePredictor()
        self.p.advance(366, [ping(213), ping(366)])

    def test_fourth_lane_pairs_count_once_in_both_orders(self):
        for a, b in ((W, NE), (NE, S), (SE, SE)):
            for reverse in (True, False):
                with self.subTest(a=a, b=b, reverse=reverse):
                    p = VermillionWavePredictor()
                    first = ping(706 if reverse else 705, a, key="a")
                    second = ping(705 if reverse else 708, b, key="b")
                    s = p.advance(710, [ping(213), ping(580), second, first])
                    self.assertEqual(s.next_wave, 5)
                    self.assertEqual(s.rows[-1].first_seen, 705)
                    self.assertCountEqual(s.rows[-1].observation_ids, ("a", "b"))
                    self.assertTrue(15 < s.estimated_sum < 26)
                    self.assertEqual(s, p.advance(710, [first, second]))

    def test_se_merged_only_once_then_same_zone_repeats(self):
        s = self.p.advance(850, [ping(580, SE), ping(705, SE), ping(850, SE)])
        self.assertEqual([r.first_seen for r in s.rows[2:]], [580, 705, 850])
        self.assertEqual(s.next_wave, 6)

    def test_lone_second_lane_does_not_assume_it_was_first(self):
        s = self.p.advance(710, [ping(580), ping(708, S)])
        self.assertEqual(s.rows[3].first_seen, 708)
        self.assertEqual(s.estimated_sum, 19)
        self.assertLess(s.possible_sums[0][0], s.estimated_sum)

    def test_close_3_4_planned_times_do_not_trigger_global_cooldown(self):
        # Plans 629 and 631, plus two seconds. The first marker is
        # strictly too early to belong to wave 4.
        for zone in (W, NE):
            with self.subTest(zone=zone):
                p = VermillionWavePredictor()
                s = p.advance(633, [ping(212), ping(631), ping(633, zone)])
                self.assertEqual([r.first_seen for r in s.rows[2:]], [631, 633])
                self.assertEqual(s.next_wave, 5)

    def test_screen_seconds_are_not_plan_times(self):
        s = self.p.advance(631, [ping(629), ping(631, NE)])
        self.assertEqual(s.next_wave, 4)
        self.assertEqual(s.rows[-1].first_seen, 629)
        self.p.reset()
        s = self.p.advance(811, [ping(213), ping(513), ping(809), ping(811, NE)])
        self.assertEqual(s.next_wave, 5)
        self.assertEqual(s.rows[3].observation_ids, ("809", "811"))

    def test_4_5_near_boundary_with_incompatible_pair(self):
        # A fourth wave cannot send WEST then SOUTH. No eight-second blackout.
        s = self.p.advance(813, [ping(513), ping(811), ping(813, S)])
        self.assertEqual([r.first_seen for r in s.rows[3:]], [811, 813])
        self.assertEqual(s.next_wave, 6)

    def test_both_first_sightings_inside_overlap_remain_pending(self):
        # A later visible marker can be an earlier planned drop or lane 2.
        for zone in (W, NE):
            p = VermillionWavePredictor()
            s = p.advance(634, [ping(213), ping(632), ping(634, zone)])
            self.assertEqual(s.next_wave, 3)
            self.assertEqual(s.estimated_sum, 0)
        s = self.p.advance(814, [ping(513), ping(812), ping(814, S)])
        self.assertEqual(s.next_wave, 4)
        self.assertEqual(s.estimated_sum, -30)

    def test_independent_next_marker_resolves_previous_candidate(self):
        # Neither marker can be a lane paired with the other, and the
        # second is too late to be wave 6. Process both before expiring 6.
        p = VermillionWavePredictor()
        self.assertEqual(p.advance(1173, [ping(1173)]).next_wave, 6)
        s = p.advance(1180, [ping(1180)])
        self.assertEqual([row.first_seen for row in s.rows[-2:]], [1173, 1180])
        self.assertEqual(s.next_wave, 8)

    def test_ambiguous_companion_waits_then_resolves(self):
        self.p.advance(810, [ping(483), ping(810, NE)])
        s = self.p.advance(814, [ping(814, S)])
        self.assertEqual(s.next_wave, 5)
        self.assertEqual(s.rows[-1].observation_ids, ("810",))
        self.assertEqual(s.estimated_sum, 27)
        s = self.p.advance(853, [ping(853)])
        self.assertEqual(s.next_wave, 6)
        self.assertEqual(s.rows[3].observation_ids, ("810", "814"))
        self.assertEqual(s.rows[4].first_seen, 853)
        self.assertEqual(s.estimated_sum, -23)

    def test_unresolved_companion_is_not_guessed_on_timeout(self):
        s = self.p.advance(814, [ping(483), ping(810, NE), ping(814, S)])
        self.assertEqual(s.next_wave, 5)
        s = self.p.advance(s.confirm_deadline + 1)
        self.assertEqual(s.rows[4].status, WaveStatus.UNCONFIRMED)
        self.assertEqual(s.rows[4].observation_ids, ())

    def test_merged_boundary_marker_does_not_count_twice(self):
        s = self.p.advance(634, [ping(634, SE)])
        self.assertEqual(s.next_wave, 3)
        s = self.p.advance(655)
        self.assertEqual(s.next_wave, 4)
        self.assertEqual(s.rows[-1].status, WaveStatus.UNCONFIRMED)
        s = self.p.advance(715, [ping(715, SE)])
        self.assertEqual(s.rows[3].observation_ids, ("715",))

    def test_different_ids_can_share_a_second(self):
        s = self.p.advance(705, [ping(580), ping(705, W, key="west")])
        s = self.p.advance(705, [ping(705, NE, key="east")])
        self.assertEqual(s.rows[3].observation_ids, ("west", "east"))
        self.assertEqual(s.next_wave, 5)
