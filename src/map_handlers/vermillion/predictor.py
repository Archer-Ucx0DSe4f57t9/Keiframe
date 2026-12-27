"""Deterministic, session-local prediction from confirmed minimap appearances."""

from collections.abc import Iterable
import math

from src.map_handlers.vermillion.observations import (
    DisplayState,
    SpawnCandidate,
    SpawnZone,
    WaveRow,
    WaveSnapshot,
    WaveStatus,
)
from src.map_handlers.vermillion.timing import (
    BASE, CONFIRM_GRACE, HALF, Ledger, Ranges, Timing, intersect, merge, propagate,
)


# Spawn order, not necessarily the order the HUD displays the two markers.
LANES = (
    (SpawnZone.WEST_9, SpawnZone.NE_2),
    (SpawnZone.NE_2, SpawnZone.SOUTH_6),
    (SpawnZone.SE_5, SpawnZone.SE_5),
)
FULL_VARIANCE = ((-HALF, HALF),)


def _lane_matches(timing: Timing, first: SpawnCandidate, second: SpawnCandidate) -> Ranges:
    """Common planned offsets for an ordered pair. Drop then ground can
    reverse the visible order by about a second. Allow for sampling as well.
    """
    if (first.zone, second.zone) not in LANES:
        return ()
    if not -2 <= second.first_seen - first.first_seen <= 8:
        return ()
    a = timing.offsets(4, first.first_seen)
    b = timing.offsets(4, second.first_seen, second_lane=True)
    return merge([overlap for x in a for y in b if (overlap := intersect(x, y))])


class VermillionWavePredictor:
    """Call advance on game ticks and on new evidence, even in the same second.

    Observations are new spatially qualified appearances, not per-frame red
    pixels. The caller supplies only the current session and resets on a new
    game. A snapshot contains no unconfirmed candidates for presentation.
    """

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._timing = Timing()
        self._ledger = Ledger()
        self._rows: list[WaveRow] = []
        self._pending: list[SpawnCandidate] = []
        self._seen: set[str] = set()
        self._fourth: SpawnCandidate | None = None
        self._before_fourth = Ledger()
        self._now = -1.0
        self._manual_until = -1.0
        self._revision = 0

    def advance(self, game_second: float,
                observations: Iterable[SpawnCandidate] = ()) -> WaveSnapshot:
        if not math.isfinite(game_second) or game_second < 0 or game_second < self._now:
            raise ValueError("Use nondecreasing game time or reset for a new session")
        batch = tuple(observations)
        for event in batch:
            ready = event.confirmed_at if event.confirmed_at is not None else event.first_seen
            if ready > game_second:
                raise ValueError("Observation is not yet available at this game time")

        changed = game_second != self._now
        self._now = game_second
        for event in batch:
            if (event.observation_id in self._seen or not event.coverage_valid
                    or event.first_seen <= self._manual_until):
                continue
            self._seen.add(event.observation_id)
            self._pending.append(event)
            changed = True
        if changed:
            self._pending.sort(key=lambda obs: (obs.first_seen, obs.observation_id))
            self._resolve()
            self._revision += 1
        return self._snapshot()

    def confirm_manual(self) -> WaveSnapshot:
        """Confirm the open wave after draining automatic evidence for this tick."""
        snap = self._snapshot()
        wave = snap.next_wave
        now = self._now
        # A wave killed on spawn can precede the HUD marker by several seconds.
        earliest = BASE[wave] - HALF if 3 <= wave <= 8 else self._timing.visible_limits(wave)[0]
        last = self._rows[-1].first_seen if self._rows else None
        if (now < earliest or now > snap.confirm_deadline
                or (last is not None and now - last <= CONFIRM_GRACE)):
            return snap

        # Key timing is approximate. Don't calibrate HUD latency from a keypress.
        if 3 <= wave <= 8:
            relative = now - BASE[wave]
            delay = snap.confirm_deadline - BASE[wave] - HALF
            offsets = ((max(-HALF, relative - delay), min(HALF, relative)),)
            if not propagate(self._ledger.possible, offsets, wave):
                offsets = FULL_VARIANCE
            plan = now - self._timing.ground
            self._ledger = self._ledger.record(wave, offsets, plan - BASE[wave])
            if wave == 8:
                self._timing.anchor_eighth(
                    (BASE[8] + offsets[0][0], BASE[8] + offsets[-1][1]), plan)
        elif wave >= 9:
            self._timing.anchor_overtime(wave, now)

        self._fourth = None
        self._pending.clear()
        self._manual_until = now + CONFIRM_GRACE
        self._rows.append(WaveRow(wave, WaveStatus.CONFIRMED, now, (f"manual:{wave}",)))
        self._revision += 1
        return self._snapshot()

    def _offsets(self, wave: int, event: SpawnCandidate) -> Ranges:
        if wave != 4:
            return self._timing.offsets(wave, event.first_seen)
        # A lone marker may also be lane 2 after lane 1 was hidden or merged.
        choices = []
        if event.zone != SpawnZone.SOUTH_6:
            choices.extend(self._timing.offsets(4, event.first_seen))
        if event.zone != SpawnZone.WEST_9:
            choices.extend(self._timing.offsets(4, event.first_seen, second_lane=True))
        return merge(choices)

    def _fits(self, wave: int, event: SpawnCandidate, ledger: Ledger) -> bool:
        low, high = self._timing.visible_limits(wave)
        if not low <= event.first_seen <= high:
            return False
        if 3 <= wave <= 8:
            return bool(propagate(ledger.possible, self._offsets(wave, event), wave))
        return True

    def _could_be_next(self, wave: int, event: SpawnCandidate) -> bool:
        # Only adjacent random waves have overlapping observation intervals.
        if not 3 <= wave <= 7:
            return False
        if event.first_seen < self._timing.visible_limits(wave + 1)[0]:
            return False
        unknown = self._ledger.record(wave, FULL_VARIANCE, None)
        return self._fits(wave + 1, event, unknown)

    def _companion(self, candidate: SpawnCandidate) -> tuple[WaveRow, Ledger] | None:
        """Preview a merged wave 4 row, recomputing S from wave 3 exactly once."""
        other = self._fourth
        if other is None:
            return None
        for first, second in ((other, candidate), (candidate, other)):
            offsets = _lane_matches(self._timing, first, second)
            if not propagate(self._before_fourth.possible, offsets, 4):
                continue
            estimate = first.first_seen - BASE[4] - self._timing.ground
            ledger = self._before_fourth.record(4, offsets, estimate)
            row = WaveRow(
                4, WaveStatus.CONFIRMED, min(first.first_seen, second.first_seen),
                (first.observation_id, second.observation_id),
            )
            return row, ledger
        return None

    def _required_by_next(self, wave: int, shared: SpawnCandidate) -> bool:
        """A next-only observation can disambiguate a shared boundary.

        Check both possible orders of a wave 4 pair before concluding that
        two different wave numbers are necessary.
        """
        if not 3 <= wave <= 7:
            return False
        after = self._ledger.record(wave, self._offsets(wave, shared), None)
        deadline = self._timing.visible_limits(wave)[1] + CONFIRM_GRACE
        for other in self._pending:
            if other.first_seen <= shared.first_seen or (other.confirmed_at or other.first_seen) > deadline:
                continue
            if self._fits(wave, other, self._ledger) or not self._fits(wave + 1, other, after):
                continue
            if wave == 3 and (_lane_matches(self._timing, shared, other)
                              or _lane_matches(self._timing, other, shared)):
                continue
            return True
        return False

    def _resolve(self) -> None:
        while True:
            wave = len(self._rows) + 1
            low, high = self._timing.visible_limits(wave)
            # Keep a possible companion even before the fifth wave's lower bound.
            if wave != 5 or self._fourth is None:
                self._pending = [e for e in self._pending if e.first_seen >= low]

            current = []
            companions = []
            confirmed = None
            for event in tuple(self._pending):
                fits = self._fits(wave, event, self._ledger)
                if wave == 5 and self._fourth is not None:
                    pair = self._companion(event)
                    if pair and not fits:
                        self._rows[-1], self._ledger = pair
                        self._fourth = None
                        self._pending.remove(event)
                        continue
                    # It may be the fifth wave or a split of the fourth. Leave
                    # both interpretations open until separate evidence arrives.
                    if pair:
                        companions.append((event, pair))
                        current.append(event)
                        continue
                if not fits:
                    continue
                current.append(event)
                if not self._could_be_next(wave, event) or self._required_by_next(wave, event):
                    confirmed = event
                    break

            if confirmed is not None:
                if len(companions) == 1 and self._fourth is not None:
                    earlier, (row, ledger) = companions[0]
                    if self._fits(5, confirmed, ledger):
                        self._rows[-1], self._ledger = row, ledger
                        self._pending.remove(earlier)
                self._close(wave, confirmed)
                self._pending.remove(confirmed)
                continue

            if self._now <= high + CONFIRM_GRACE:
                return
            # An unresolved shared sighting cannot silently turn into evidence
            # for the next row simply because this row just expired.
            for event in current:
                self._pending.remove(event)
            self._close(wave, None)

    def _close(self, wave: int, event: SpawnCandidate | None) -> None:
        if wave == 4:
            self._before_fourth = self._ledger
            self._fourth = event
        elif wave == 5:
            self._fourth = None

        if event is None:
            if 3 <= wave <= 8:
                self._ledger = self._ledger.record(wave, FULL_VARIANCE, None)
            self._rows.append(WaveRow(wave, WaveStatus.UNCONFIRMED, None, ()))
            return

        seen = event.first_seen
        if wave <= 2:
            self._timing.calibrate(wave, seen)
        elif wave <= 8:
            offsets = self._offsets(wave, event)
            plan = seen - self._timing.ground
            if wave == 4 and event.zone == SpawnZone.SOUTH_6:
                # Only the second lane can originate here.
                plan -= 3
            self._ledger = self._ledger.record(wave, offsets, plan - BASE[wave])
            if wave == 8:
                bounds = BASE[8] + offsets[0][0], BASE[8] + offsets[-1][1]
                self._timing.anchor_eighth(bounds, plan)
        else:
            self._timing.anchor_overtime(wave, seen)
        self._rows.append(WaveRow(wave, WaveStatus.CONFIRMED, seen, (event.observation_id,)))

    def _snapshot(self) -> WaveSnapshot:
        wave = len(self._rows) + 1
        expected, start, end, reason = self._timing.forecast(wave, self._ledger)
        remaining = max(0, math.ceil(start - self._now))
        return WaveSnapshot(
            revision=self._revision, rows=tuple(self._rows), next_wave=wave,
            expected_at=expected, window_start=start, window_end=end,
            confirm_deadline=self._timing.visible_limits(wave)[1] + CONFIRM_GRACE,
            display_state=DisplayState.COUNTDOWN if remaining else DisplayState.WAITING,
            remaining=remaining, uncertainty_reason=reason,
            ground_delay=self._timing.ground, airdrop_delay=self._timing.drop,
            estimated_sum=self._ledger.estimate, possible_sums=self._ledger.possible,
        )
