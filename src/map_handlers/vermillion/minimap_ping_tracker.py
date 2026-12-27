"""Continuous Vermillion observations on the shared minimap worker."""

from collections import deque
from dataclasses import dataclass
import math
import threading
import time
import uuid

from src.game_readers.bright_diamond import PAIR_SECONDS, DiamondFrame, DiamondPair
from src.game_readers.minimap_red_dot_detector import red_dot_detector
from src.map_handlers.vermillion.observations import (
    PingKind, PingObservation, Point, SpawnFilter, SpawnZone,
)
from src.map_handlers.vermillion.ping_shapes import PingShapes, minimap_bounds
from src.utils.logging_util import get_logger


logger = get_logger(__name__)


@dataclass
class _Track:
    pair: DiamondPair
    first_second: int
    last_empty: int | None
    center: Point
    track_id: str | None = None
    empty_since: float | None = None

    @property
    def first(self):
        return self.pair.first


class PingStream:
    """Single writer. A zone is armed by valid absence, never by elapsed time."""

    def __init__(self, session_id: str, geometry: SpawnFilter = SpawnFilter()):
        self.session_id = session_id
        self.geometry = geometry
        self.sequence = 0
        self._replay_shapes = None
        self._last_at = None
        self._last_second = None
        self._empty = {}
        self._tracks: dict[SpawnZone, _Track] = {}
        self._outside: list[Point] = []
        self._unknown_cores: list[Point] = []
        self._interrupted = False
        self._blank = False
        self.notes = []

    def _event(self, kind, at, second, track=None, evidence=()):
        self.sequence += 1
        return PingObservation(
            self.session_id, self.sequence, kind, at,
            track_id=track.track_id if track else None,
            first_game_second=track.first_second if track else second,
            confirmed_game_second=second,
            first_center_px=track.first.center if track else None,
            center_px=track.center if track else None,
            last_empty_second=track.last_empty if track else None,
            evidence=evidence, coverage_valid=kind != PingKind.INTERRUPTED,
        )

    def interrupt(self, at: float, reason="gap") -> list[PingObservation]:
        if self._interrupted:
            return []
        self._interrupted = True
        self.notes.append(reason)
        self._blank = False
        self._empty.clear()
        # An existing point can survive a gap. Keep it occupied, but never
        # pair a pre-gap sample with a post-gap sample.
        for track in self._tracks.values():
            track.last_empty = None
            track.empty_since = None
        return [self._event(PingKind.INTERRUPTED, at, None)]

    def process_frame(self, image, at: float, second: int | None) -> list[PingObservation]:
        """Offline replay uses exactly the same analyzer as live subscriptions."""
        if self._replay_shapes is None:
            self._replay_shapes = PingShapes(self.geometry)
        frame = self._replay_shapes.frame(image) if image is not None else None
        return self.process_diamonds(frame, at, second)

    def process_diamonds(self, frame: DiamondFrame | None, at: float, second: int | None):
        self.notes.clear()
        if frame is None:
            return self.interrupt(at, "missing_frame")
        if second is None or second < 0:
            return self.interrupt(at, "missing_clock")
        if self._last_at is not None and at <= self._last_at:
            return []
        events = []
        if self._last_at is not None:
            if at - self._last_at > PAIR_SECONDS:
                events.extend(self.interrupt(at, "frame_gap"))
            elif not 0 <= second - self._last_second <= 2:
                events.extend(self.interrupt(at, "clock_jump"))
        resuming = self._last_at is None or self._interrupted
        self._last_at, self._last_second = at, second
        self._interrupted = False
        # A surviving core on the first usable frame may be between pulses.
        # Keep just those locations unavailable until the pixels clear.
        if resuming:
            self._unknown_cores = frame.cores
        elif self._unknown_cores:
            self._unknown_cores = [p for p in self._unknown_cores if frame.occupied(p)]
        outside = []
        by_zone = {zone: [] for zone in SpawnZone}
        for pulse in frame.pulses:
            zone = self.geometry.zone_at(pulse.center)
            if zone is not None:
                by_zone[zone].append(pulse)
            else:
                outside.append(pulse.center)

        for zone, hits in by_zone.items():
            track = self._tracks.get(zone)
            match = None
            if track is not None and track.track_id is None and track.last_empty is not None:
                if len(hits) > 1 or track.pair.expired(at):
                    self._reject(track, zone, at - track.pair.started_at,
                                 "split" if len(hits) > 1 else "expired")
                else:
                    match = track.pair.advance(at, hits[0] if hits else None, frame,
                                               lambda hit: self.geometry.zone_at(hit.center) == zone)
                    if match is not None:
                        hits = [match.hit]
            if not hits:
                if track is not None:
                    # A core left between pulse cycles is still occupied.
                    if frame.occupied(track.center):
                        track.empty_since = None
                        continue
                    if track.empty_since is None:
                        track.empty_since = at
                    if at - track.empty_since < 0.15:
                        continue
                    if track.track_id is not None:
                        events.append(self._event(PingKind.LEFT, at, second, track))
                    elif track.last_empty is not None:
                        self._reject(track, zone, at - track.pair.started_at, "disappeared")
                    del self._tracks[zone]
                self._empty[zone] = second
                continue

            # A split inside an occupied fence is not a fresh appearance.
            if track is None:
                first = max(hits, key=lambda hit: hit.radius)
                empty = self._empty.pop(zone, None)
                if (len(hits) > 1 or any(math.dist(first.center, p) <= 8 for p in self._outside)
                        or any(math.dist(first.center, p) <= 4 for p in self._unknown_cores)):
                    empty = None
                self._tracks[zone] = _Track(DiamondPair(first, at), second, empty, first.center)
                reason = "blocked" if empty is None else "start"
                self.notes.append(f"{zone.value}/{reason}/r{first.radius:g}")
                logger.info("TVP start t=%s zone=%s center=(%.1f,%.1f) r=%.1f expanded=%s clipped=%s empty=%s",
                            second, zone.value, *first.center, first.radius, first.expanded, first.clipped, empty)
                continue
            hit = min(hits, key=lambda p: math.dist(track.center, p.center))
            track.empty_since = None
            moved = math.dist(track.center, hit.center) >= 2
            track.center = hit.center
            if track.track_id is not None:
                if hit.strong_flash:
                    self.notes.append(f"{zone.value}/occupied")
                if moved:
                    events.append(self._event(PingKind.MOVED, at, second, track))
                continue
            if match is not None:
                track.track_id = str(self.sequence + 1)
                evidence = match.evidence
                self.notes.append(f"{zone.value}/confirmed")
                logger.info("TVP confirmed t=%s zone=%s delay=%.3f evidence=%s",
                            track.first_second, zone.value, at - track.pair.started_at, evidence)
                events.append(self._event(PingKind.APPEARED, at, second, track, evidence))

        self._outside = outside
        blank = not self._tracks and not self._unknown_cores
        if blank and not self._blank:
            events.append(self._event(PingKind.EMPTY, at, second))
        self._blank = blank
        return events

    def _reject(self, track, zone, age, reason):
        self.notes.append(f"{zone.value}/{reason}")
        logger.info("TVP rejected t=%s zone=%s age=%.3f reason=%s",
                    track.first_second, zone.value, age, reason)
        track.last_empty = None


class MinimapPingTracker:
    """One session per adapter. It never stops the shared detector worker."""

    def __init__(self, detector=red_dot_detector, geometry=SpawnFilter(), capacity=128):
        if capacity < 2:
            raise ValueError("Observation queue too small")
        self.detector = detector
        self.geometry = geometry
        self._capacity = capacity
        self._lock = threading.Lock()
        self._queue = deque()
        self._samples = deque(maxlen=2048)
        self._subscription = None
        self._session = None
        self._game_id = None

    def start_continuous_monitor(self, game_id) -> str:
        if game_id is None:
            raise ValueError("A game ID is required")
        if self._session is not None and game_id == self._game_id:
            return self._session
        self.reset()
        session = uuid.uuid4().hex
        stream = PingStream(session, self.geometry)
        started_at = time.perf_counter()

        def receive(frame, at, second, frame_game_id):
            if at < started_at or session != self._session:
                return
            if frame_game_id != game_id:
                frame = None
            events = stream.process_diamonds(frame, at, second)
            with self._lock:
                if session == self._session:
                    self._enqueue(stream, events)
                    if frame is not None and second is not None and second >= 0:
                        self._samples.append((second, at, tuple(stream.notes)))
                    elif stream.notes and self._samples:
                        self._samples.append((self._samples[-1][0], None, tuple(stream.notes)))

        self._session, self._game_id = session, game_id
        self._subscription = self.detector.subscribe_diamonds(receive, minimap_bounds(self.geometry))
        return session

    def _enqueue(self, stream, events):
        optional = (PingKind.MOVED, PingKind.EMPTY)
        for event in events:
            if event.kind == PingKind.MOVED:
                previous = next((e for e in reversed(self._queue)
                                 if e.kind == PingKind.MOVED and e.track_id == event.track_id), None)
                if previous is not None:
                    self._queue.remove(previous)
            if len(self._queue) >= self._capacity:
                discard = next((e for e in self._queue if e.kind in optional), None)
                if discard is not None:
                    self._queue.remove(discard)
                elif event.kind in optional:
                    continue
                else:
                    self._queue.clear()
                    logger.warning("TVP observation queue overflow, coverage interrupted")
                    if event.kind == PingKind.INTERRUPTED:
                        self._queue.append(event)
                    else:
                        self._queue.extend(stream.interrupt(event.captured_at, "queue_overflow"))
                    return
            self._queue.append(event)

    def diagnostics(self, start, end):
        """Summarize a missed window without retaining images or player data."""
        with self._lock:
            samples = tuple(self._samples)
        times = []
        notes = deque(maxlen=12)
        for second, at, reasons in samples:
            if start <= second <= end:
                if at is not None:
                    times.append(at)
                notes.extend(f"{second}/{reason}" for reason in reasons)
        gap = max((b - a for a, b in zip(times, times[1:])), default=0)
        return f"frames={len(times)} max_gap={gap:.3f}s recent={','.join(notes) or '-'}"

    def drain_observations(self, monitor_id: str) -> tuple[PingObservation, ...]:
        with self._lock:
            if monitor_id != self._session or self._session is None:
                return ()
            events = tuple(self._queue)
            self._queue.clear()
            return events

    def stop_monitor(self, monitor_id: str) -> None:
        with self._lock:
            if monitor_id != self._session or self._session is None:
                return
            subscription = self._subscription
            self._session = self._subscription = self._game_id = None
            self._queue.clear()
            self._samples.clear()
        self.detector.unsubscribe_diamonds(subscription)

    def reset(self) -> None:
        if self._session is not None:
            self.stop_monitor(self._session)

    def shutdown(self) -> None:
        self.reset()
