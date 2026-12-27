"""Bright minimap ping observations in canonical minimap pixels."""

import math
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np


BBox = tuple[int, int, int, int]
Point = tuple[float, float]
PAIR_SECONDS = 0.75
EXPANDED_PAIR_SECONDS = 1.0
HOT_RED_MIN_VALUE = 140
MIN_FLASH_RADIUS = 14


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
    measured_center: Optional[Point] = None
    clipped: bool = False
    expanded: bool = False
    compact: bool = False

    @property
    def center(self):
        if self.measured_center is not None:
            return self.measured_center
        x, y, w, h = self.bbox
        return x + w / 2, y + h / 2

    @property
    def radius(self):
        # Vertical tips survive horizontal clipping and the stroke adds 1px.
        return 0 if self.compact else (self.bbox[3] - 3) / 2

    @property
    def strong_flash(self):
        return self.expanded and self.radius >= MIN_FLASH_RADIUS

    def confirms(self, previous: "BrightDiamond") -> bool:
        if self.local and previous.local:
            return math.dist(self.center, previous.center) <= 8
        if previous.strong_flash and self.measured_center is None:
            return False
        return self.contracts_from(previous)

    def contracts_from(self, previous: "BrightDiamond") -> bool:
        return (math.dist(self.center, previous.center) <= 8
                and previous.radius >= MIN_FLASH_RADIUS
                and self.radius <= previous.radius * 0.85
                and previous.radius - self.radius >= 3)


@dataclass(frozen=True)
class DiamondMatch:
    hit: BrightDiamond
    method: str
    evidence: tuple[str, ...]


@dataclass
class DiamondPair:
    """Confirmation state owned by one track, never shared across sessions."""
    first: BrightDiamond
    started_at: float
    compact_center: Optional[Point] = None

    def expired(self, at):
        limit = EXPANDED_PAIR_SECONDS if self.first.strong_flash else PAIR_SECONDS
        return at - self.started_at > limit

    def advance(self, at: float, hit: Optional[BrightDiamond], frame: "Optional[DiamondFrame]",
                accepts=None) -> Optional[DiamondMatch]:
        """Evaluate one sample. Spatial rules for secondary hits belong to the caller."""
        previous = self.compact_center
        self.compact_center = None
        if at <= self.started_at or self.expired(at):
            return None
        delayed = at - self.started_at > PAIR_SECONDS
        extra = ()
        # A broken contour or isolated dot cannot by itself confirm a nested
        # flash. Require the same fused rim or compact pair in every consumer.
        if self.first.strong_flash and hit is not None and hit.measured_center is None:
            hit = None
        if hit is None:
            if delayed or frame is None:
                return None
            hit = _followup(frame.mask, self.first)
            if hit is None or (accepts is not None and not accepts(hit)):
                return None
            if hit.compact:
                self.compact_center = hit.center
                if previous is None or math.dist(previous, hit.center) > 3:
                    return None
                extra = ("compact_pair",)
            else:
                extra = ("fused",)
        if delayed:
            if math.dist(self.first.center, hit.center) > 4:
                return None
            extra = ("delayed",)
        if not hit.confirms(self.first):
            return None
        if hit.local and self.first.local:
            return DiamondMatch(hit, "local_pair", ("local_pair",))
        if self.first.clipped or hit.clipped:
            extra += ("clipped",)
        return DiamondMatch(hit, "bright_contraction", ("core", "diamond", "contraction") + extra)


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


@dataclass(frozen=True)
class DiamondFrame:
    """Read-only minimap evidence. Pulses require an independent core."""
    mask: np.ndarray
    pulses: tuple[BrightDiamond, ...]
    cores: tuple[Point, ...]
    dimmed: bool

    def occupied(self, center):
        x, y = (round(v) for v in center)
        # Ignore sparse enemy pixels on the fringe of an old core.
        count = cv2.countNonZero(self.mask[max(0, y - 4):y + 5, max(0, x - 4):x + 5])
        return count >= 8 or (count >= 3 and
                              cv2.countNonZero(self.mask[max(0, y - 2):y + 3, max(0, x - 2):x + 3]) > 0)

    def window_candidates(self, score_shape):
        # Windows also track broken/hollow rings while waiting for a core.
        if self.dimmed:
            return self.pulses
        partial = [hit for hit in find_diamonds(self.mask, score_shape)
                   if all(math.dist(hit.center, p.center) > 8 for p in self.pulses)]
        return (*self.pulses, *partial)


def _mask(image, bounds):
    # A translucent overlay can dim the entire map. Ignore the HUD margin
    # and a few bright outliers, and require non-red scenery as a reference.
    left, top, width, height = bounds
    inner = image[max(0, int(top)):int(top + height),
                  max(0, int(left)):int(left + width)]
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


def analyze_diamonds(image, score_shape, bounds=(0, 0, 264, 259)) -> DiamondFrame:
    """Keep the measured core even when the outer ring is asymmetric."""
    left, _, width, _ = bounds
    mask, dimmed = _mask(image, bounds)
    _, labels, stats, centers = cv2.connectedComponentsWithStats(mask)
    cores = {}
    expanded = {}
    for label, (_, _, w, h, area) in enumerate(stats[1:], 1):
        center = tuple(map(float, centers[label]))
        if 3 <= area <= 95 and 2 <= w <= 11 and 2 <= h <= 11:
            cores[label] = center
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
            if x + w >= left + width - 14:
                cx = x + span
            elif x <= left + 14:
                cx = x + w - 1 - span
            else:
                continue
        else:
            cx = x + (w - 1) / 2
            hit = observe(mask, (x, y, x + w, y + h), score_shape)
            if hit is None or hit.core is None:
                continue
        # Both horizontal sides of the expected center must still be
        # visible. A sliver of a clipped core cannot locate a new ping.
        if min(cx - x, x + w - 1 - cx) < 3:
            continue
        # On a dim map only accept a verified nested diamond, never a
        # small red unit or a warning ring around it.
        nearby = [] if dimmed else [i for i, point in cores.items() if math.dist((cx, cy), point) <= 3]
        nearby.extend(i for i, point in expanded.items()
                      if fits_expanded_core(stats[i, cv2.CC_STAT_HEIGHT], h)
                      and math.dist((cx, cy), point) <= 3)
        if len(nearby) != 1:
            continue
        core_id = nearby[0]
        center = expanded[core_id] if core_id in expanded else cores[core_id]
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
        bbox = tuple(map(int, stats[label, :4]))
        core = tuple(map(int, stats[core_id, :4]))
        score = float(edges.mean()) if clipped else hit.score
        pulses.append(BrightDiamond(bbox, core, score, measured_center=center,
                                     clipped=clipped, expanded=core_id in expanded))
    mask.flags.writeable = False
    return DiamondFrame(mask, tuple(pulses), (*cores.values(), *expanded.values()), dimmed)


def _followup(mask, first: BrightDiamond) -> Optional[BrightDiamond]:
    """Secondary evidence only. Never use these shapes to start a track."""
    if not first.strong_flash:
        return None
    cx, cy = (round(v) for v in first.center)
    reach = math.ceil(first.radius) + 4
    left, top = max(0, cx - reach), max(0, cy - reach)
    patch = mask[top:cy + reach + 1, left:cx + reach + 1]
    _, labels, stats, centers = cv2.connectedComponentsWithStats(patch)
    matches = []
    for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
        center = (float(left + centers[label, 0]), float(top + centers[label, 1]))
        if area < 15 or math.dist(center, first.center) > 4:
            continue
        bbox = (int(left + x), int(top + y), int(w), int(h))
        if 5 <= w <= 11 and 5 <= h <= 11 and 0.4 <= area / (w * h) <= 0.85:
            # The outer flash must actually have disappeared.
            if cv2.countNonZero(patch) < 100:
                matches.append(BrightDiamond(bbox, bbox, first.score, measured_center=center, compact=True))
            continue
        # Compression can join the shrinking inner and outer diamonds.
        # Require a bright centre and diagonal rim in all four quadrants.
        if not (16 <= h <= 30 and 0.85 <= w / h <= 1.15 and 0.2 <= area / (w * h) <= 0.38):
            continue
        ys, xs = np.nonzero(labels[y:y + h, x:x + w] == label)
        dx, dy = 2 * xs / (w - 1) - 1, 2 * ys / (h - 1) - 1
        distance = np.abs(dx) + np.abs(dy)
        rim = np.abs(distance - 1) <= 0.18
        if np.count_nonzero(distance < 0.35) < 8 or np.mean(distance > 1.2) > 0.05:
            continue
        if all(np.count_nonzero(rim & (sx * dx > 0) & (sy * dy > 0)) >= h / 2
               for sx in (-1, 1) for sy in (-1, 1)):
            matches.append(BrightDiamond(bbox, None, first.score, measured_center=center))
    return matches[0] if len(matches) == 1 else None
