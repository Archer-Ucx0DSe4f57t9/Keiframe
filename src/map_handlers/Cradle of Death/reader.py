"""Read Cradle of Death countdowns from native BGR frames."""

import math
import re

import cv2
import numpy as np

from src.utils.fileutil import get_resources_dir
from .geometry import LAYOUTS, native_panel


LABELS = "0123456789:"
WARMUP_SECONDS = 12


def region(panel, scale, left, top, right, bottom):
    return panel[round(top * scale):round(bottom * scale),
                 round(left * scale):round(right * scale)]


def bright_ink(pixels):
    return np.maximum(pixels.min(axis=2), 35) - np.uint8(35)


def normal_border(panel, scale):
    edge = region(panel, scale, 0, 15, 22, 60).astype(np.int16)
    chroma = edge.max(axis=2) - edge.min(axis=2)
    colorful = chroma >= max(75, np.percentile(chroma, 95))
    if np.count_nonzero(colorful) < 8 * scale:
        return False
    b, g, r = np.median(edge[colorful], axis=0)
    return ((b > g > r and b - g > 30) or (g > b > r and g - b > 25)
            or (r > g > b and g - b > 40))


def glyphs(panel, scale, language="zh"):
    line = bright_ink(region(panel, scale, *LAYOUTS[language].digits))
    columns = (line >= 65).any(axis=0)
    edges = np.flatnonzero(np.diff(np.r_[False, columns, False])).reshape(-1, 2)
    if len(edges) not in (4, 5):
        return [], None
    features = []
    for start, end in edges:
        glyph = line[:, start:end]
        rows = np.flatnonzero((glyph >= 65).any(axis=1))
        box = glyph[rows[0]:rows[-1] + 1].astype(np.float32)
        feature = cv2.resize(box, (12, 18), interpolation=cv2.INTER_LINEAR).ravel()
        features.append(feature / np.linalg.norm(feature))
    return np.stack(features), (edges[0, 0] + edges[-1, 1]) / 2


class CountdownReader:
    """One instance per countdown. reset() on a new game or playback seek."""

    def __init__(self, model_path=None, *, language="zh"):
        self.language = language
        self.layout = LAYOUTS[language]
        if model_path is None:
            model_path = get_resources_dir("templates", "cradle_of_death", f"countdown_{language}.npz")
            if model_path is None:
                raise FileNotFoundError(f"死亡摇篮倒计时模型缺失 ({language})")
        self.models = {}
        with np.load(model_path, allow_pickle=False) as model:
            if str(model["format"]) != f"cod-{language}-native-v1":
                raise ValueError("Unsupported countdown model")
            for width in (1920, 2560, 3840):
                self.models[width] = tuple(model[f"{width}_{key}"] for key in
                                           ("header", "features", "classes", "center"))
        self.reset()

    def reset(self):
        self.first_panel_time = None
        self.last_time = None

    def _header_offset(self, panel, width):
        scale = width / 1920
        if not normal_border(panel, scale):
            return None
        header = self.models[width][0]
        patch = bright_ink(region(panel, scale, *self.layout.header_search))
        corr = cv2.matchTemplate(patch, header, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, _) = cv2.minMaxLoc(corr)
        if score < 0.85:
            return None
        return x - (round(self.layout.header[0] * scale) - round(self.layout.header_search[0] * scale))

    def _digits(self, panel, width, offset):
        scale = width / 1920
        features, center = glyphs(panel, scale, self.language)
        _, bank, classes, nominal_center = self.models[width]
        if center is None or abs(center - offset - nominal_center) > 2 * scale:
            return None
        similarities = features @ bank.T
        scores = np.stack([similarities[:, classes == i].max(axis=1)
                           for i in range(len(LABELS))], axis=1)
        best = scores.argmax(axis=1)
        top = np.sort(scores, axis=1)[:, -2:]
        if np.any(top[:, 1] < 0.91) or np.any(top[:, 1] - top[:, 0] < 0.025):
            return None
        text = "".join(LABELS[i] for i in best)
        if not re.fullmatch(r"[1-9][0-9]?:[0-5][0-9]", text):
            return None
        minutes, seconds = map(int, text.split(":"))
        value = minutes * 60 + seconds
        return value if 90 <= value <= 1800 else None

    def read_frame(self, frame: np.ndarray) -> int | None:
        """Read a single image known to be past startup. Return seconds or None."""
        item = native_panel(frame, self.language)
        if item is None:
            return None
        panel, width = item
        offset = self._header_offset(panel, width)
        return None if offset is None else self._digits(panel, width, offset)

    def update(self, frame: np.ndarray, timestamp: float) -> int | None:
        """Read a stream in time order, suppressing startup and invalid frames."""
        return self.update_panel(native_panel(frame, self.language), timestamp)

    def update_panel(self, item, timestamp):
        """Read an already cropped native panel in capture order."""
        if not math.isfinite(timestamp):
            raise ValueError("Expected a finite timestamp in seconds")
        if self.last_time is not None and timestamp < self.last_time:
            self.reset()
        self.last_time = timestamp
        if item is None:
            return None
        panel, width = item
        offset = self._header_offset(panel, width)
        if offset is None:
            return None
        if self.first_panel_time is None:
            self.first_panel_time = timestamp
        if timestamp - self.first_panel_time < WARMUP_SECONDS:
            return None
        return self._digits(panel, width, offset)
