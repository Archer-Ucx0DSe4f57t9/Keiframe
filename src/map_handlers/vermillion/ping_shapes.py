"""Single-frame shape evidence in canonical minimap pixels."""

from dataclasses import dataclass
import math

import cv2
import numpy as np

from src.game_readers.bright_diamond import hot_red_mask, observe
from src.game_readers.minimap_red_dot_detector import RedDotFrameAnalyzer
from src.map_handlers.vermillion.observations import Point, SpawnFilter


@dataclass(frozen=True)
class Pulse:
    center: Point
    radius: float
    clipped: bool

    def contracts_from(self, previous: "Pulse") -> bool:
        return (math.dist(self.center, previous.center) <= 8
                and previous.radius >= 14
                and self.radius <= previous.radius * 0.85
                and previous.radius - self.radius >= 3)


class PingShapes:
    def __init__(self, geometry: SpawnFilter):
        self.geometry = geometry
        self._analyzer = RedDotFrameAnalyzer()

    def analyze(self, image):
        """Keep the measured core even when the outer ring is asymmetric."""
        mask = hot_red_mask(image)
        _, labels, stats, centers = cv2.connectedComponentsWithStats(mask)
        cores = [tuple(map(float, center)) for (_, _, w, h, area), center in zip(stats[1:], centers[1:])
                 if 3 <= area <= 95 and 2 <= w <= 11 and 2 <= h <= 11]
        pulses = []
        for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
            if not (19 <= h <= 59 and h * 0.48 <= w <= h * 1.15 and area >= h):
                continue
            # The vertical extent survives horizontal clipping. At least one
            # horizontal tip must agree with the independently measured core.
            span = (int(h) - 1) / 2
            cy = y + span
            clipped = bool(w < h - 3)
            if clipped:
                if x + w >= self.geometry.left + self.geometry.width - 14:
                    cx = x + span
                elif x <= self.geometry.left + 14:
                    cx = x + w - 1 - span
                else:
                    continue
            else:
                cx = x + (w - 1) / 2
                hit = observe(mask, (x, y, x + w, y + h), self._analyzer._score_diamond_candidate)
                if hit is None or hit.core is None:
                    continue
            # Both horizontal sides of the expected center must still be
            # visible. A sliver of a clipped core cannot locate a new ping.
            if min(cx - x, x + w - 1 - cx) < 3:
                continue
            nearby = [point for point in cores if math.dist((cx, cy), point) <= 3]
            if len(nearby) != 1:
                continue
            center = nearby[0]
            # A warning circle can also shrink around an enemy pixel. Check
            # actual diagonal support on the visible outer component only.
            ys, xs = np.nonzero(labels[y:y + h, x:x + w] == label)
            dx, dy = xs + x - center[0], ys + y - center[1]
            radius = span - 1
            edges = np.abs(np.abs(dx) + np.abs(dy) - radius) <= 2.5
            if edges.mean() < 0.72:
                continue
            if any(np.count_nonzero(edges & (side * dy > 0)) < radius for side in (-1, 1)):
                continue
            pulses.append(Pulse(center, radius, clipped))
        return mask, pulses, cores
