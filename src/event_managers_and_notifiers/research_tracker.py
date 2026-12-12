"""Track confirmed research using game seconds, independent of Qt and wall time."""

from dataclasses import dataclass

from src.game_readers.research_queue_reader import same_selection, similar_title


@dataclass
class ResearchTrack:
    slots: tuple
    end: float
    title: bytes
    selection: frozenset


class ResearchTracker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.tracks = []
        self._selected = None
        self._pending = None
        self._last_time = None

    def update(self, now, observation):
        if self._last_time is not None and now < self._last_time:
            self.reset()
        self._last_time = now
        signature = None if observation is None else observation.slots
        confirmed = (observation is not None and self._pending is not None
                     and self._pending.slots == signature
                     and similar_title(self._pending.title, observation.title))
        self._pending = observation
        if observation is None:
            self._selected = None
        elif confirmed:
            self._observe(now, observation)
        for track in self.tracks[:]:
            while now >= track.end:
                track.slots = track.slots[1:]
                if not track.slots or track.slots[0] is None:
                    self._drop(track)
                    break
                track.end += track.slots[0].seconds
        return tuple((track.slots[0], track.end) for track in self.tracks)

    def _drop(self, track):
        self.tracks.remove(track)
        if self._selected is track:
            self._selected = None

    def _observe(self, now, observation):
        slots = observation.slots
        selected = self._selected
        continuous = (selected is not None and similar_title(selected.title, observation.title)
                      and same_selection(selected.selection, observation.selection))
        if not slots:
            if continuous:
                self._drop(selected)
            elif selected is None:
                located = [track for track in self.tracks if similar_title(track.title, observation.title)
                           and same_selection(track.selection, observation.selection)]
                if len(located) == 1:
                    self._drop(located[0])
            self._selected = None
            return
        head = slots[0]
        family = [track for track in self.tracks if track.slots[0].building == head.building]
        matches = [track for track in family if similar_title(track.title, observation.title)
                   and head in track.slots]
        if continuous and selected in family:
            track = selected
        elif len(matches) == 1:
            track = matches[0]
        elif family:
            located = [track for track in family if similar_title(track.title, observation.title)
                       and same_selection(track.selection, observation.selection)]
            if len(located) != 1:
                self._selected = None
                return
            track = located[0]
        else:
            track = None
        measured = now + head.seconds * (1 - (observation.progress or 0))
        if track is None:
            track = ResearchTrack(slots, measured, observation.title, observation.selection)
            self.tracks.append(track)
        else:
            if head != track.slots[0] or (observation.progress is not None
                    and abs(measured - track.end) > max(1.5, head.seconds * 0.015)):
                track.end = measured
            track.slots = slots
            track.title = observation.title
            track.selection = observation.selection
        track.end = max(now + 0.01, track.end)
        self._selected = track
