"""Continuous Vermillion observations on the shared minimap worker."""

from collections import deque
from dataclasses import dataclass
import math
import threading
import time
import uuid

import cv2

from src.game_readers.bright_diamond import PAIR_SECONDS
from src.game_readers.minimap_red_dot_detector import red_dot_detector
from src.map_handlers.vermillion.observations import (
    PingKind, PingObservation, Point, SpawnFilter, SpawnZone,
)
from src.map_handlers.vermillion.ping_shapes import PingShapes, Pulse


@dataclass
class _Track:
    first: Pulse
    first_at: float
    first_second: int
    last_empty: int | None
    center: Point
    track_id: str | None = None
    empty_since: float | None = None


class PingStream:
    """Single writer. A zone is armed by valid absence, never by elapsed time."""

    def __init__(self, session_id: str, geometry: SpawnFilter = SpawnFilter()):
        self.session_id = session_id
        self.geometry = geometry
        self.shapes = PingShapes(geometry)
        self.sequence = 0
        self._last_at = None
        self._last_second = None
        self._empty = {}
        self._tracks: dict[SpawnZone, _Track] = {}
        self._outside: list[Point] = []
        self._unknown_cores: list[Point] = []
        self._interrupted = False
        self._blank = False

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

    def interrupt(self, at: float) -> list[PingObservation]:
        if self._interrupted:
            return []
        self._interrupted = True
        self._blank = False
        self._empty.clear()
        # An existing point can survive a gap. Keep it occupied, but never
        # pair a pre-gap sample with a post-gap sample.
        for track in self._tracks.values():
            track.last_empty = None
            track.empty_since = None
        return [self._event(PingKind.INTERRUPTED, at, None)]

    def process_frame(self, image, at: float, second: int | None) -> list[PingObservation]:
        if image is None or second is None or second < 0:
            return self.interrupt(at)
        if self._last_at is not None and at <= self._last_at:
            return []
        events = []
        if self._last_at is not None and (
                at - self._last_at > PAIR_SECONDS or not 0 <= second - self._last_second <= 2):
            events.extend(self.interrupt(at))
        resuming = self._last_at is None or self._interrupted
        self._last_at, self._last_second = at, second
        self._interrupted = False
        mask, pulses, cores = self.shapes.analyze(image)
        # A surviving core on the first usable frame may be between pulses.
        # Keep just those locations unavailable until the pixels clear.
        if resuming:
            self._unknown_cores = cores
        elif self._unknown_cores:
            self._unknown_cores = [p for p in self._unknown_cores if self._occupied(mask, p)]
        outside = []
        by_zone = {zone: [] for zone in SpawnZone}
        for pulse in pulses:
            zone = self.geometry.zone_at(pulse.center)
            if zone is not None:
                by_zone[zone].append(pulse)
            else:
                outside.append(pulse.center)

        for zone, hits in by_zone.items():
            track = self._tracks.get(zone)
            if not hits:
                if track is not None:
                    # A core left between pulse cycles is still occupied.
                    if self._occupied(mask, track.center):
                        track.empty_since = None
                        continue
                    if track.empty_since is None:
                        track.empty_since = at
                    if at - track.empty_since < 0.15:
                        continue
                    if track.track_id is not None:
                        events.append(self._event(PingKind.LEFT, at, second, track))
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
                self._tracks[zone] = _Track(first, at, second, empty, first.center)
                continue
            hit = min(hits, key=lambda p: math.dist(track.center, p.center))
            track.empty_since = None
            moved = math.dist(track.center, hit.center) >= 2
            track.center = hit.center
            if track.track_id is not None:
                if moved:
                    events.append(self._event(PingKind.MOVED, at, second, track))
                continue
            if track.last_empty is None:
                continue
            if len(hits) > 1 or at - track.first_at > PAIR_SECONDS:
                track.last_empty = None
                continue
            if hit.contracts_from(track.first):
                track.track_id = str(self.sequence + 1)
                evidence = ("core", "diamond", "contraction")
                if track.first.clipped or hit.clipped:
                    evidence += ("clipped",)
                events.append(self._event(PingKind.APPEARED, at, second, track, evidence))

        self._outside = outside
        blank = not self._tracks and not self._unknown_cores
        if blank and not self._blank:
            events.append(self._event(PingKind.EMPTY, at, second))
        self._blank = blank
        return events

    @staticmethod
    def _occupied(mask, center):
        x, y = (round(v) for v in center)
        return cv2.countNonZero(mask[max(0, y - 4):y + 5, max(0, x - 4):x + 5]) >= 3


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

        def receive(image, at, second, frame_game_id):
            if at < started_at or session != self._session:
                return
            if frame_game_id != game_id:
                image = None
            events = stream.process_frame(image, at, second)
            if events:
                with self._lock:
                    if session == self._session:
                        self._enqueue(stream, events)

        self._session, self._game_id = session, game_id
        self._subscription = self.detector.subscribe_frames(receive)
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
                    if event.kind == PingKind.INTERRUPTED:
                        self._queue.append(event)
                    else:
                        self._queue.extend(stream.interrupt(event.captured_at))
                    return
            self._queue.append(event)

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
        self.detector.unsubscribe_frames(subscription)

    def reset(self) -> None:
        if self._session is not None:
            self.stop_monitor(self._session)

    def shutdown(self) -> None:
        self.reset()
