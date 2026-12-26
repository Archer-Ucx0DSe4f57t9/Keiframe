"""Bright minimap ping observations in canonical minimap pixels."""

import math
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


BBox = tuple[int, int, int, int]
PAIR_SECONDS = 0.75
HOT_RED_MIN_VALUE = 140


def hot_red_mask(bgr):
    b, g, r = cv2.split(bgr.astype(np.int16))
    hue, saturation, value = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV))
    return (
        ((hue <= 8) | (hue >= 172)) & (saturation >= 185) & (value >= HOT_RED_MIN_VALUE)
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


def fits_expanded_core(core_height, outer_height):
    # The inner diamond spans about 68% of the flash. Vertical tips survive HUD clipping.
    return 0.55 <= core_height / outer_height <= 0.78


def is_expanded_core(labels, label, stats):
    """The initial flash has a filled inner diamond, before the small dot appears."""
    x, y, w, h, area = map(int, stats)
    if not (12 <= h <= 36 and 0.85 <= w / h <= 1.15 and 0.38 <= area / (w * h) <= 0.62):
        return False
    ys, xs = np.nonzero(labels[y:y + h, x:x + w] == label)
    distance = np.abs(2 * xs / (w - 1) - 1) + np.abs(2 * ys / (h - 1) - 1)
    # Allow antialiasing and the narrow dark seam through the inner diamond.
    return np.mean(distance <= 1.15) >= 0.90 and np.mean(distance < 0.5) >= 0.08


def _central_component(mask, x, y):
    """Only a distinct central island can establish core containment."""
    h, w = mask.shape
    _, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    core = None
    for label, (cx, cy) in enumerate(centers[1:], 1):
        left, top, cw, ch, area = stats[label]
        if area < 3 or math.dist((cx, cy), ((w - 1) / 2, (h - 1) / 2)) > 3:
            continue
        if cw > w * 0.55 or ch > h * 0.55:
            if not (fits_expanded_core(ch, h) and fits_expanded_core(cw, w)
                    and is_expanded_core(labels, label, stats[label])):
                continue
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
