"""Offline SC2 dialogue frame detector. Coordinates are half-open at 1080p."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT / "portrait_templates.npz"
RACES = {"人": "terran", "神": "protoss", "虫": "zerg"}
BOX = (6, 307, 252, 675)
PAD = 5
SIDES = ("top", "bottom", "left", "right")
HIGH, LOW = 0.45, 0.30


def normalize(bgr_img):
    if bgr_img.ndim != 3 or bgr_img.shape[2] != 3 or bgr_img.dtype != np.uint8:
        raise ValueError("Expected uint8 BGR")
    h, w = bgr_img.shape[:2]
    if not h or w * 9 != h * 16:
        raise ValueError(f"Expected 16:9, got {w}x{h}")
    if w == 1920:
        return bgr_img
    method = cv2.INTER_AREA if w > 1920 else cv2.INTER_LINEAR
    return cv2.resize(bgr_img, (1920, 1080), interpolation=method)


def features(frame):
    x, y, r, b = BOX
    roi = frame[y-PAD:b+PAD, x-PAD:r+PAD]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0.8)
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    return np.sqrt(cv2.magnitude(dx, dy))


def menu_gate(frame):
    sample = cv2.cvtColor(frame[::8, ::8], cv2.COLOR_BGR2GRAY)
    panel = cv2.cvtColor(frame[150:670, 750:1170], cv2.COLOR_BGR2GRAY)
    vertical = cv2.absdiff(panel[:, 1:], panel[:, :-1]).mean(axis=0)
    buttons = panel[:, 55:-55]
    horizontal = cv2.absdiff(buttons[1:], buttons[:-1]).mean(axis=1)
    rails = float(min(vertical[:65].max(), vertical[-65:].max()))
    rows = int(np.count_nonzero(horizontal > 20))
    mean = float(sample.mean())
    blackout = mean < 8 and np.percentile(sample, 99) < 35
    paused = blackout or (mean < 40 and rails > 25 and rows >= 12)
    return bool(paused), dict(mean=mean, rails=rails, rows=rows, blackout=bool(blackout))


@lru_cache(maxsize=1)
def templates():
    with np.load(BUNDLE, allow_pickle=False) as data:
        # Each mask label is a solid rectangle. Slice it to avoid masked
        # normalized correlation's zero-variance NaNs and weight sides equally.
        mask = data["mask"]
        strips = []
        for label in range(1, 5):
            x, y, w, h = cv2.boundingRect((mask == label).astype(np.uint8))
            strips.append((slice(y, y+h), slice(x, x+w)))
        result = {}
        for race in RACES.values():
            target = data[race]
            result[race] = [(s, target[s]) for s in strips]
        return result


def match(edge, strips):
    maps = []
    for (ys, xs), target in strips:
        patch = edge[ys.start:ys.stop+2*PAD, xs.start:xs.stop+2*PAD]
        maps.append(cv2.matchTemplate(patch, target, cv2.TM_CCOEFF_NORMED))
    scores = np.mean(maps, axis=0)
    _, peak, _, (x, y) = cv2.minMaxLoc(scores)
    return dict(score=peak, offset=(x-PAD, y-PAD),
                sides={name: float(m[y, x]) for name, m in zip(SIDES, maps)})


def detect_frame(bgr_img) -> dict:
    frame = normalize(bgr_img)
    paused, gate = menu_gate(frame)
    if paused:
        return dict(status="paused", score=0.0, race=None, is_present=False,
                    gate=gate, matches={})
    edge = features(frame)
    matches = {race: match(edge, strips) for race, strips in templates().items()}
    race = max(matches, key=lambda key: matches[key]["score"])
    score = matches[race]["score"]
    return dict(status="active", score=score, race=race, is_present=score >= HIGH,
                gate=gate, matches=matches)


class PortraitStateMachine:
    """Feed one detect_frame result per frame. Events are 'on', 'off' or None."""

    def __init__(self, t_high=HIGH, t_low=LOW, k_on=2, k_off=3):
        if not 0 <= t_low < t_high <= 1 or min(k_on, k_off) < 1:
            raise ValueError("Invalid thresholds or frame counts")
        self.t_high, self.t_low = t_high, t_low
        self.k_on, self.k_off = k_on, k_off
        self.reset()

    def reset(self):
        self.is_present = False
        self.count = 0

    def update(self, result):
        if result["status"] == "paused":
            return None
        score = result["score"]
        change = score <= self.t_low if self.is_present else score >= self.t_high
        self.count = self.count + 1 if change else 0
        if self.count < (self.k_off if self.is_present else self.k_on):
            return None
        self.count = 0
        self.is_present = not self.is_present
        return "on" if self.is_present else "off"
