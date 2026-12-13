"""Bright minimap ping observations in canonical minimap pixels."""

import math
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


BBox = tuple[int, int, int, int]
PAIR_SECONDS = 0.75


def hot_red_mask(bgr):
    b, g, r = cv2.split(bgr.astype(np.int16))
    hue, saturation, value = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV))
    return (
        ((hue <= 8) | (hue >= 172)) & (saturation >= 185) & (value >= 140)
        & (r - g >= 70) & (r - b >= 70) & (g <= 90) & (b <= 90)
    ).astype(np.uint8)


@dataclass(frozen=True)
class BrightDiamond:
    bbox: BBox
    core: Optional[BBox]
    score: float
    local: bool = False

    @property
    def center(self):
        x, y, w, h = self.bbox
        return x + w / 2, y + h / 2

    def confirms(self, previous):
        if math.dist(self.center, previous.center) > 8:
            return False
        if self.local and previous.local:
            return True
        small, large = sorted(self.bbox[2:])
        old_small, old_large = sorted(previous.bbox[2:])
        return old_large >= 28 and large <= old_large * 0.85 and small <= old_small * 0.90


def _central_component(mask, x, y):
    """Only a distinct central island can establish core containment."""
    h, w = mask.shape
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    core = None
    for (cx, cy), (left, top, cw, ch, area) in zip(centers[1:], stats[1:]):
        if (area >= 3 and cw <= w * 0.55 and ch <= h * 0.55
                and math.dist((cx, cy), ((w - 1) / 2, (h - 1) / 2)) <= 3):
            if core is not None:
                return None
            core = (x + int(left), y + int(top), int(cw), int(ch))
    return core


def observe(mask, region, score_shape, local=False):
    x1, y1, x2, y2 = region
    patch = mask[y1:y2, x1:x2]
    x, y, w, h = cv2.boundingRect(patch)
    if not (6 <= w <= 60 and 6 <= h <= 60 and 0.72 <= w / h <= 1.4):
        return None
    shape = patch[y:y + h, x:x + w]
    if cv2.countNonZero(shape) < 12:
        return None
    score, _ = score_shape(shape)
    if score < 0.78:
        # A hollow ring lacks the centre bonus. Require that its bright
        # pixels actually follow all four sides of a diamond.
        if local or score < 0.70 or min(w, h) < 16:
            return None
        ys, xs = np.nonzero(shape)
        dx = (2 * xs / (w - 1)) - 1
        dy = (2 * ys / (h - 1)) - 1
        if np.mean(np.abs(np.abs(dx) + np.abs(dy) - 1) <= 0.23) < 0.85:
            return None
        if any(np.count_nonzero((sx * dx > 0) & (sy * dy > 0)) < len(xs) * 0.12
               for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1))):
            return None
    x += x1
    y += y1
    return BrightDiamond((x, y, w, h), _central_component(shape, x, y), score, local)


def find_diamonds(mask, score_shape):
    # Dilation groups compressed edges. Measure shape and core on original pixels.
    kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    contours, _ = cv2.findContours(cv2.dilate(mask, kernel), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    hits = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        hit = observe(mask, (x, y, x + w, y + h), score_shape)
        if hit is not None:
            hits.append(hit)
    return hits
