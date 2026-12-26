"""Seeded offline comparison, using the report's ideal marker timing model.

The predictor only gets observations. Ground truth is used for scoring, never
as an input. Each run reports how many predictions were actually available.
"""

import random
import unittest

from src.map_handlers.vermillion import SpawnCandidate, SpawnZone, VermillionWavePredictor


def simulated_game(rng):
    delay = rng.choice((2.0, 3.5, 3.875))
    lava = []
    restart, down = 0, 90
    for index, base in enumerate((90, 150, 210, 150, 210, 150, 210, 150, 120)):
        surge = restart + down
        restart = surge + (45 if index == 0 else 15 if index == 1 else 30) + 2
        lava.append((surge - 60, restart))
        down = base + rng.uniform(-15, 15)

    def sighting(plan, drop):
        return plan + rng.uniform(0, 0.3125) + delay + 3 * drop + rng.uniform(0, 0.5625)

    times = {1: sighting(210, False), 2: sighting(360, True)}
    total = 0
    for wave in range(3, 9):
        if wave == 3:
            offset = rng.uniform(-90, 90)
        elif total > 0:
            offset = rng.uniform(-90, 0)
        else:
            offset = rng.uniform(0, 90)
        total += offset
        plan = 180 * wave + offset
        drop = False
        if wave <= 5:
            check = plan + rng.uniform(0, 0.3125) + delay
            drop = any(low <= check < high for low, high in lava)
        times[wave] = sighting(plan, drop)
    return times


def benchmark(games, *, integer_seconds=False, missed_wave=None, scenario="normal"):
    """Replay identical schedules with optional synthetic observation faults.

    Lead measures time from the first forecast for the correct row to the
    sighting. Score its latest estimate at least one game second in advance.
    """
    rng = random.Random(7)
    count = hits = incorrect = unconfirmed = duplicates = affected = 0
    error = fixed_error = width = lead = 0.0
    for _ in range(games):
        predictor = VermillionWavePredictor()
        times = simulated_game(rng)
        timeline = []
        previous = None
        for wave, visible in sorted(times.items(), key=lambda pair: pair[1]):
            t = int(visible) if integer_seconds else visible
            if wave >= 4:
                timeline.append((t - 1, wave, ()))
            if wave == missed_wave:
                continue
            # Stress case only: adjacent waves at SE within five seconds
            # produce a single marker. This is not a detector threshold.
            if scenario == "merge" and previous is not None and t - previous <= 5:
                affected += 1
                continue
            previous = t
            zone = SpawnZone.NE_2 if scenario == "split" and wave == 4 else SpawnZone.SE_5
            valid = scenario != "blackout" or wave != 5
            event = SpawnCandidate(str(wave), t, zone, coverage_valid=valid)
            timeline.append((t, 0, (event,)))
            if not valid:
                affected += 1
            if scenario == "duplicate":
                timeline.append((t + 1, 0, (event,)))
                affected += 1
            if scenario == "split" and wave == 4:
                timeline.append((t + 3, 0, (SpawnCandidate("4.b", t + 3, SpawnZone.SOUTH_6),)))
                affected += 1

        snap = predictor.advance(0)
        available_since = 0
        # Only events and game ticks reach the predictor. A scoring tick
        # shares the snapshot after any observations at that same second.
        for t, wave, events in sorted(timeline, key=lambda item: item[:2]):
            while int(snap.confirm_deadline) + 1 < t:
                available_since = int(snap.confirm_deadline) + 1
                snap = predictor.advance(available_since)
            before = snap.next_wave
            snap = predictor.advance(t, events)
            if before != snap.next_wave:
                available_since = t
            if wave and snap.next_wave == wave:
                visible = times[wave]
                count += 1
                lead += visible - available_since
                error += abs(snap.expected_at - visible)
                fixed_error += abs(180 * wave + 3.5 - visible)
                width += snap.window_end - snap.window_start
                hits += snap.window_start <= visible <= snap.window_end
        assigned = set()
        for row in predictor.advance(1600).rows:
            unconfirmed += row.first_seen is None
            incorrect += any(int(i.split(".")[0]) != row.wave_id for i in row.observation_ids)
            for key in row.observation_ids:
                duplicates += key in assigned
                assigned.add(key)

    return {
        "games": games, "predictions": count, "opportunities": games * 5,
        "mae": error / count, "fixed_mae": fixed_error / count,
        "mean_width": width / count, "coverage": hits / count,
        "mean_lead": lead / count, "unavailable": games * 5 - count,
        "wrong_rows": incorrect, "unconfirmed": unconfirmed,
        "unconfirmed_rate": unconfirmed / (games * 8),
        "duplicates": duplicates, "injected": affected,
    }


class SimulationTests(unittest.TestCase):
    def test_paired_faults(self):
        clean = benchmark(500, integer_seconds=True)
        repeated = benchmark(500, integer_seconds=True, scenario="duplicate")
        for metric in ("predictions", "mae", "unconfirmed", "wrong_rows", "duplicates"):
            self.assertEqual(repeated[metric], clean[metric])
        for scenario in ("merge", "split", "blackout"):
            with self.subTest(scenario=scenario):
                metrics = benchmark(500, integer_seconds=True, scenario=scenario)
                self.assertGreater(metrics["injected"], 0)
                self.assertEqual(metrics["duplicates"], 0)
                self.assertLess(metrics["wrong_rows"], 10)
                self.assertGreater(metrics["mean_lead"], 90)
                if scenario == "blackout":
                    self.assertGreaterEqual(metrics["unconfirmed"], 500)

    def test_complete_observations(self):
        metrics = benchmark(1000)
        self.assertGreater(metrics["predictions"], 0.95 * metrics["opportunities"])
        self.assertLess(metrics["mae"], 26)
        self.assertLess(metrics["mae"], metrics["fixed_mae"] * 0.6)
        self.assertGreater(metrics["coverage"], 0.95)
        self.assertLess(metrics["mean_width"], 120)

    def test_missing_third_and_integer_clock(self):
        metrics = benchmark(500, integer_seconds=True, missed_wave=3)
        self.assertGreaterEqual(metrics["unconfirmed"], 500)
        self.assertLess(metrics["wrong_rows"], 10)
        self.assertGreater(metrics["predictions"], 2300)
        self.assertGreater(metrics["coverage"], 0.95)


if __name__ == "__main__":
    print("continuous", benchmark(200000))
    for case in ("normal", "duplicate", "split", "merge", "blackout"):
        print(case, benchmark(20000, integer_seconds=True, scenario=case))
    print("missing third", benchmark(20000, integer_seconds=True, missed_wave=3))
