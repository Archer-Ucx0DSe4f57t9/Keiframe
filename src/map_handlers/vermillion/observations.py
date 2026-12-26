"""Pure values exchanged by the Vermillion predictor and its callers."""

from dataclasses import dataclass
from enum import Enum
import math


Point = tuple[float, float]


class PingKind(str, Enum):
    APPEARED = "appeared"
    MOVED = "moved"
    LEFT = "left"
    EMPTY = "empty"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class PingObservation:
    """Tracker event before spatial filtering. Only captured_at uses a monotonic
    clock. A gap may have no valid game clock or position.
    """

    session_id: str
    sequence: int
    kind: PingKind
    captured_at: float
    track_id: str | None = None
    first_game_second: int | None = None
    confirmed_game_second: int | None = None
    first_center_px: Point | None = None
    center_px: Point | None = None
    last_empty_second: int | None = None
    evidence: tuple[str, ...] = ()
    coverage_valid: bool = True


class SpawnZone(str, Enum):
    WEST_9 = "WEST_9"
    NE_2 = "NE_2"
    SOUTH_6 = "SOUTH_6"
    SE_5 = "SE_5"


@dataclass(frozen=True)
class SpawnCandidate:
    """One new marker, already spatially filtered. All times are game seconds.

    An observation ID identifies an appearance within one session, not a
    permanent track or position. Repeat deliveries must keep the same ID.
    """

    observation_id: str
    first_seen: float
    zone: SpawnZone
    confirmed_at: float | None = None
    coverage_valid: bool = True
    position_world: Point | None = None
    position_normalized: Point | None = None
    evidence: tuple[str, ...] = ()
    last_empty_second: int | None = None

    @property
    def first_seen_range(self) -> tuple[float | None, float]:
        """Bracket the appearance by the last valid empty frame and first sighting."""
        return self.last_empty_second, self.first_seen

    @classmethod
    def from_observation(cls, observation: PingObservation, zone: SpawnZone,
                         position_world: Point, position_normalized: Point) -> "SpawnCandidate | None":
        """Use the spatial filter's result for the original, unsmoothed center."""
        if (observation.kind != PingKind.APPEARED or not observation.coverage_valid
                or observation.first_center_px is None or observation.first_game_second is None
                or observation.confirmed_game_second is None):
            return None
        return cls(
            observation_id=f"{observation.session_id}:{observation.sequence}",
            first_seen=observation.first_game_second, zone=zone,
            confirmed_at=observation.confirmed_game_second,
            position_world=position_world, position_normalized=position_normalized,
            evidence=observation.evidence, last_empty_second=observation.last_empty_second,
        )

    def __post_init__(self):
        if not self.observation_id or not isinstance(self.zone, SpawnZone):
            raise ValueError("Expected an observation ID and a SpawnZone")
        if not math.isfinite(self.first_seen) or self.first_seen < 0:
            raise ValueError("Invalid first_seen game time")
        if self.last_empty_second is not None and not 0 <= self.last_empty_second <= self.first_seen:
            raise ValueError("Invalid last empty game time")
        if self.confirmed_at is not None and (
            not math.isfinite(self.confirmed_at) or self.confirmed_at < self.first_seen
        ):
            raise ValueError("Confirmation cannot precede first sighting")


SPAWN_POINTS = {
    SpawnZone.WEST_9: (25.31, 88.40),
    SpawnZone.NE_2: (173.68, 157.72),
    SpawnZone.SOUTH_6: (108.33, 23.93),
    SpawnZone.SE_5: (180.98, 29.08),
}


@dataclass(frozen=True)
class SpawnFilter:
    """Inner map rectangle in capture pixels. Normalized Y increases upwards.

    The provisional 20-world-unit search radius is independent of the
    engine's grouping distance. Extra capture margins never change scale.
    """

    left: float = 0
    top: float = 0
    width: float = 264
    height: float = 259
    padded: bool = True
    radius: float = 20

    def __post_init__(self):
        if not all(math.isfinite(x) and x > 0 for x in (self.width, self.height, self.radius)):
            raise ValueError("Invalid minimap dimensions or radius")

    def normalized(self, center: Point) -> Point:
        x, y = center
        return (x - self.left) / self.width, 1 - (y - self.top) / self.height

    def world(self, center: Point) -> Point:
        u, v = self.normalized(center)
        return 10 + 180 * u, (4 + 180 * v if self.padded else 8 + 172 * v)

    def zone_at(self, center: Point) -> SpawnZone | None:
        pos = self.world(center)
        if not (10 <= pos[0] <= 190 and 8 <= pos[1] <= 180):
            return None
        zone = min(SPAWN_POINTS, key=lambda z: math.dist(pos, SPAWN_POINTS[z]))
        return zone if math.dist(pos, SPAWN_POINTS[zone]) <= self.radius + 1e-9 else None

    def candidate(self, observation: PingObservation) -> SpawnCandidate | None:
        center = observation.first_center_px
        if center is None:
            return None
        zone = self.zone_at(center)
        if zone is None:
            return None
        return SpawnCandidate.from_observation(
            observation, zone, self.world(center), self.normalized(center)
        )


class WaveStatus(str, Enum):
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"


class DisplayState(str, Enum):
    COUNTDOWN = "countdown"
    WAITING = "waiting"


@dataclass(frozen=True)
class WaveRow:
    wave_id: int
    status: WaveStatus
    first_seen: float | None
    observation_ids: tuple[str, ...]


@dataclass(frozen=True)
class WaveSnapshot:
    """Closed rows and the current forecast. No text, widget or audio state."""

    revision: int
    rows: tuple[WaveRow, ...]
    next_wave: int
    expected_at: float
    window_start: int
    window_end: int
    confirm_deadline: float
    display_state: DisplayState
    remaining: int
    uncertainty_reason: str | None
    ground_delay: float
    airdrop_delay: float
    estimated_sum: float | None
    possible_sums: tuple[tuple[float, float], ...]
