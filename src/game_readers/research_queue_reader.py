"""Identify single-selection queue evidence; no game state or Qt dependencies."""

from dataclasses import dataclass

import cv2
import numpy as np

from src.db.research_icon_catalog import ResearchEntry
from src.game_readers.research_queue_icons import extract_queue_icons, normalize_client, queue_offset


@dataclass(frozen=True)
class QueueObservation:
    title: bytes
    slots: tuple
    progress: float | None
    selection: frozenset


def _features(image):
    return cv2.resize(image[3:-3, 3:-3], (18, 18), interpolation=cv2.INTER_AREA)


def _title(frame, offset=0):
    mask = frame[891 + offset:918 + offset, 838:1052].max(axis=2) > 75
    if mask.sum() < 35:
        return b""
    return np.packbits(mask).tobytes()


def similar_title(first, second):
    if not first or not second:
        return False
    left = int.from_bytes(first, "little")
    right = int.from_bytes(second, "little")
    return (left ^ right).bit_count() < 0.2 * (left | right).bit_count()


def _selection(frame):
    world = frame[70:745:3, 180:1750:3]
    blue, green, red = cv2.split(world)
    mask = (green > 90) & (green.astype(int) > red.astype(int) * 2 + 20)
    mask &= green.astype(int) > blue.astype(int) * 2 + 20
    rows, cols = np.nonzero(mask)
    return frozenset((rows // 4 * 140 + cols // 4).tolist())


def same_selection(first, second):
    common = len(first & second)
    return common >= 6 and common > 0.68 * len(first | second)


class ResearchQueueReader:
    def __init__(self, entries):
        self.samples = []
        self.entries = {}
        for entry in entries:
            image = cv2.imdecode(np.frombuffer(entry.png, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"图库样本不是有效的 PNG：{entry.building} / {entry.name}")
            key = (entry.building, entry.name)
            self.entries.setdefault(key, entry)
            self.samples.append((key, _features(image)))

    def _match(self, image, building=None) -> ResearchEntry | None:
        target = _features(image)
        scores = {}
        for key, sample in self.samples:
            if building is None or key[0] == building:
                error = cv2.norm(target, sample, cv2.NORM_L1) / target.size
                scores[key] = min(scores.get(key, float("inf")), error)
        best = sorted(scores, key=scores.get)[:2]
        if not best or scores[best[0]] > 23:
            return None
        if len(best) > 1 and scores[best[1]] - scores[best[0]] < 4:
            return None
        return self.entries[best[0]]

    def read(self, frame):
        frame = normalize_client(frame)
        offset = queue_offset(frame)
        title = _title(frame, offset or 0)
        if not title:
            return None
        if offset is None:
            empty_head = np.mean(frame[935:983, 833:881].max(axis=2) < 25) > 0.97
            armor = np.mean(frame[986:1032, 923:969].max(axis=2) > 65) > 0.18
            if empty_head and armor:
                return QueueObservation(title, (), None, _selection(frame))
            return None
        _, icons = extract_queue_icons(frame)
        head = self._match(icons[0].image)
        if head is None:
            return None
        slots = [head]
        occupied = 1
        for icon in icons[1:]:
            item = self._match(icon.image, head.building)
            slots.append(item)
            if item is not None or icon.suggested:
                occupied = len(slots)
        values = frame[978 + offset:982 + offset, 893:999].max(axis=2).mean(axis=0) > 90
        count = int(values.sum())
        progress = count / len(values) if not values[count:].any() else None
        return QueueObservation(title, tuple(slots[:occupied]), progress, _selection(frame))
