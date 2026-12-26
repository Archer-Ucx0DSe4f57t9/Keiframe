"""Mission-time model. Plan times and visible marker times are different clocks
in the sense of latency, but both are expressed in game seconds.
"""

from dataclasses import dataclass
import math


BASE = {1: 210, 2: 360, 3: 540, 4: 720, 5: 900, 6: 1080, 7: 1260, 8: 1440}
HALF = 90
SMOOTH = 3.0
GROUND_LIMIT = 12
DROP_LIMIT = 15
SECOND_LANE_WAIT = 4
CONFIRM_GRACE = 2
PERIOD = 120
Interval = tuple[float, float]
Ranges = tuple[Interval, ...]


def intersect(a: Interval, b: Interval) -> Interval | None:
    low, high = max(a[0], b[0]), min(a[1], b[1])
    return (low, high) if low <= high else None


def merge(ranges: list[Interval]) -> Ranges:
    result = []
    for low, high in sorted(ranges):
        if result and low <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], high))
        else:
            result.append((low, high))
    return tuple(result)


def propagate(previous: Ranges, offsets: Ranges, wave: int) -> Ranges:
    """Project every compatible sign branch, keeping disjoint alternatives.

    Bounds conservatively enclose the game's fixed-point values. The scheduled
    offset is selected *before* it is added to the running sum.
    """
    if wave == 3:
        return offsets

    results = []
    for low, high in previous:
        for a, b in offsets:
            if low <= 0 and b >= 0:
                results.append((low + max(0, a), min(0, high) + b))
            if high > 0 and a < 0:
                results.append((max(0, low) + a, high + min(0, b)))
    return merge(results)


@dataclass(frozen=True)
class Ledger:
    possible: Ranges = ((0.0, 0.0),)
    estimate: float | None = 0.0

    def record(self, wave: int, offsets: Ranges, estimate: float | None) -> "Ledger":
        possible = propagate(self.possible, offsets, wave)
        if not possible:
            raise ValueError("Offsets conflict with the mission schedule")
        total = None
        if self.estimate is not None and estimate is not None:
            total = self.estimate + estimate
            # Keep a point estimate inside the supported ranges, including
            # after a sign change ruled out the previous best estimate.
            total = min((max(a, min(b, total)) for a, b in possible),
                        key=lambda x: abs(x - total))
        return Ledger(possible, total)

    def forecast(self, wave: int) -> tuple[float, Interval, str | None]:
        base = BASE[wave]
        if wave == 3:
            return base, (base - HALF, base + HALF), "initial_variance"
        low, high = self.possible[0][0], self.possible[-1][1]
        if low > SMOOTH:
            return base - 45, (base - HALF, base), None
        if high < -SMOOTH:
            return base + 45, (base, base + HALF), None
        weight = 0 if self.estimate is None else max(-1, min(1, self.estimate / SMOOTH))
        reason = "incomplete_history" if self.estimate is None else "uncertain_sign"
        return base - 45 * weight, (base - HALF, base + HALF), reason


@dataclass
class Timing:
    ground: float = 3.3
    drop: float = 6.3
    # An interval of possible first overtime *triggers*, never observations.
    overtime: Interval = (1620.0, 1650.0)
    overtime_center: float = 1635.0

    def calibrate(self, wave: int, first_seen: float) -> None:
        delay = first_seen - BASE[wave]
        if wave == 1 and 0 <= delay <= GROUND_LIMIT:
            self.ground = delay
            self.drop = delay + 3
        elif wave == 2 and 3 <= delay <= DROP_LIMIT:
            self.drop = delay

    def anchor_eighth(self, planned: Interval, estimate: float) -> None:
        low, high = planned
        # A late HUD sample can put the point estimate past the last
        # possible trigger even though its uncertainty overlaps the limit.
        estimate = max(low, min(high, estimate))
        self.overtime = (max(1500, low) + PERIOD, max(1500, high) + PERIOD)
        self.overtime_center = max(1500, estimate) + PERIOD

    def anchor_overtime(self, wave: int, first_seen: float) -> None:
        # Store phase relative to wave 9, not the time a caller noticed it.
        phase = first_seen - (wave - 9) * PERIOD - self.ground
        self.overtime = (phase, phase)
        self.overtime_center = phase

    def visible_limits(self, wave: int) -> Interval:
        """Broad eligibility bounds independent of the displayed forecast."""
        if wave <= 2:
            return BASE[wave], BASE[wave] + (GROUND_LIMIT if wave == 1 else DROP_LIMIT)
        if wave >= 9:
            shift = PERIOD * (wave - 9)
            low, high = self.overtime
            return low + shift, high + shift + GROUND_LIMIT
        extra = SECOND_LANE_WAIT if wave == 4 else 0
        limit = DROP_LIMIT if wave <= 5 else GROUND_LIMIT
        return BASE[wave] - HALF + min(2, self.ground), BASE[wave] + HALF + limit + extra

    def offsets(self, wave: int, first_seen: float, *, second_lane: bool = False) -> Ranges:
        """Infer possible v from a first sighting, accounting for integer
        seconds, refresh jitter and the unobserved drop decision.
        """
        delays = [self.ground]
        if wave <= 5:
            delays.append(self.drop)
        possible = []
        for delay in delays:
            # 1.5s covers integer sampling and typical in-game polling jitter.
            # For lane 2 the first lane must finish entering first.
            low = max(min(2, self.ground), delay - 1.5)
            high = delay + 1.5
            if second_lane:
                low += 2
                high += SECOND_LANE_WAIT
            relative = first_seen - BASE[wave]
            bounds = intersect((relative - high, relative - low),
                               (-HALF, math.nextafter(float(HALF), 0)))
            if bounds:
                possible.append(bounds)
        return merge(possible)

    def forecast(self, wave: int, ledger: Ledger) -> tuple[float, int, int, str | None]:
        if wave <= 2:
            expected = BASE[wave] + (self.ground if wave == 1 else self.drop)
            return expected, math.floor(expected), math.ceil(expected), None
        if wave <= 8:
            center, (low, high), reason = ledger.forecast(wave)
        else:
            shift = (wave - 9) * PERIOD
            center = self.overtime_center + shift
            low, high = (bound + shift for bound in self.overtime)
            reason = "overtime_phase" if low != high else None
        return (center + self.ground, math.floor(low + self.ground),
                math.ceil(high + self.ground), reason)
