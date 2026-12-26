"""Single-frame shape evidence in canonical minimap pixels."""

from dataclasses import dataclass
import math

import cv2
import numpy as np

from src.game_readers.bright_diamond import (
    HOT_RED_MIN_VALUE, fits_expanded_core, hot_red_mask, is_expanded_core, observe,
)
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

    def _mask(self, image):
        # A translucent overlay can dim the entire map. Ignore the HUD margin
        # and a few bright outliers, and require non-red scenery as a reference.
        g = self.geometry
        inner = image[max(0, int(g.top)):int(g.top + g.height),
                      max(0, int(g.left)):int(g.left + g.width)]
        if not inner.size:
            return hot_red_mask(image), False
        dark = cv2.inRange(inner, (0, 0, 0), (HOT_RED_MIN_VALUE - 1,) * 3)
        outliers = max(1, dark.size // 1000)
        if dark.size - cv2.countNonZero(dark) < outliers:
            reference = cv2.max(inner[:, :, 0], inner[:, :, 1]).ravel()
            peak = int(np.partition(reference, -outliers)[-outliers])
            if peak >= 80:
                return hot_red_mask(cv2.convertScaleAbs(image, alpha=255 / peak)), True
        return hot_red_mask(image), False

    def analyze(self, image):
        """Keep the measured core even when the outer ring is asymmetric."""
        mask, dimmed = self._mask(image)
        _, labels, stats, centers = cv2.connectedComponentsWithStats(mask)
        cores = []
        expanded = {}
        for label, (_, _, w, h, area) in enumerate(stats[1:], 1):
            center = tuple(map(float, centers[label]))
            if 3 <= area <= 95 and 2 <= w <= 11 and 2 <= h <= 11:
                cores.append(center)
            elif is_expanded_core(labels, label, stats[label]):
                expanded[label] = center
        pulses = []
        for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
            if label in expanded or not (19 <= h <= 59 and h * 0.48 <= w <= h * 1.15 and area >= h):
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
            # On a dim map only accept a verified nested diamond, never a
            # small red unit or a warning ring around it.
            nearby = [] if dimmed else [point for point in cores if math.dist((cx, cy), point) <= 3]
            nearby.extend(point for i, point in expanded.items()
                          if fits_expanded_core(stats[i, cv2.CC_STAT_HEIGHT], h)
                          and math.dist((cx, cy), point) <= 3)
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
        return mask, pulses, cores + list(expanded.values())
