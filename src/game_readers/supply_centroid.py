"""Native-pixel glyph centroid inference for the supply HUD."""

import re
from dataclasses import dataclass

import cv2
import numpy as np


WIDTHS = (1920, 2560, 3840)
NATIVE_SIZES = tuple((width * 9 // 16, width) for width in WIDTHS)
CONTEXT = (1788, 8, 122, 37)
LABELS = "0123456789/"
FEATURE_SHAPE = (20, 16)
ANCHORED_FORMAT = "supply-native-centroid-anchor-v3"
MIN_SCORE = 0.80
MIN_MARGIN = 0.035


@dataclass(frozen=True)
class NativeSupplyCrop:
    pixels: np.ndarray
    roi: tuple[int, int, int, int]
    client_width: int

    @classmethod
    def from_frame(cls, frame: np.ndarray) -> "NativeSupplyCrop | None":
        if frame is None or frame.ndim != 3 or frame.dtype != np.uint8:
            return None
        height, width, channels = frame.shape
        if (height, width) not in NATIVE_SIZES or channels != 3:
            return None
        scale = width / 1920
        roi = tuple(round(value * scale) for value in CONTEXT)
        x, y, w, h = roi
        return cls(frame[y:y + h, x:x + w].copy(), roi, width)


def segment(context, scale=1.0):
    if context.shape != (round(CONTEXT[3] * scale), round(CONTEXT[2] * scale), 3):
        raise ValueError(f"Unexpected context shape: {context.shape}")
    text = context[round(6 * scale):round(34 * scale), round(15 * scale):round(116 * scale)]
    low, high = text.min(axis=2), text.max(axis=2)
    kernel_size = 2 * round(2 * scale) + 1
    kernel = np.ones((kernel_size, kernel_size), np.uint8)
    contrast = cv2.morphologyEx(low, cv2.MORPH_TOPHAT, kernel)
    white = (low >= 128) & ((high - low) < 78)
    projection = contrast * white
    _, _, stats, _ = cv2.connectedComponentsWithStats((projection >= 42).astype(np.uint8))
    boxes = sorted((x, y, w, h) for x, y, w, h, area in stats[1:]
                   if h >= 8 * scale and area >= 8 * scale**2)
    features = []
    for x, y, w, h in boxes:
        strokes = projection[y:y + h, x:x + w]
        if scale != 1:
            w, h = max(1, round(w / scale)), max(1, round(h / scale))
        if w > FEATURE_SHAPE[1] - 2 or h > FEATURE_SHAPE[0] - 2:
            return [], None
        if scale != 1:
            strokes = cv2.resize(strokes, (w, h), interpolation=cv2.INTER_AREA)
        patch = np.zeros(FEATURE_SHAPE, np.float32)
        left, top = (patch.shape[1] - w) // 2, (patch.shape[0] - h) // 2
        patch[top:top + h, left:left + w] = strokes
        features.append(patch / np.linalg.norm(patch))
    return features, boxes[0][0] / scale if boxes else None


def glyph_scores(feature, centroids):
    # Zero padding allows ±1 pixel displacement without wrapping a stroke around.
    padded = np.pad(feature, 1)
    variants = np.lib.stride_tricks.sliding_window_view(padded, FEATURE_SHAPE).reshape(9, -1)
    variants = variants / np.maximum(np.linalg.norm(variants, axis=1, keepdims=True), 1e-8)
    return (variants @ centroids.reshape(len(LABELS), -1).T).max(axis=0)


def decode_scored(features, centroids, min_score=MIN_SCORE, min_margin=MIN_MARGIN):
    if not 4 <= len(features) <= 7:
        return None
    text = []
    lowest_score = float("inf")
    for feature in features:
        scores = glyph_scores(feature, centroids)
        second, best = np.argsort(scores)[-2:]
        score = scores[best]
        if score < min_score or score - scores[second] < min_margin:
            return None
        text.append(LABELS[best])
        lowest_score = min(lowest_score, float(score))
    value = "".join(text)
    if not re.fullmatch(r"(0|[1-9][0-9]{0,2})/[1-9][0-9]{1,2}", value):
        return None
    used, cap = map(int, value.split("/"))
    return (value, lowest_score) if used <= cap <= 250 else None


def decode_anchored(features, origin, centroids, bounds, min_score=MIN_SCORE, min_margin=MIN_MARGIN):
    if origin is None or not bounds[0] <= origin <= bounds[1]:
        return None
    return decode_scored(features, centroids, min_score, min_margin)


class NativeSupplyModel:
    def __init__(self, path):
        with np.load(path, allow_pickle=False) as resource:
            if (str(resource["format"]) != ANCHORED_FORMAT or str(resource["labels"]) != LABELS
                    or tuple(resource["widths"]) != WIDTHS):
                raise ValueError("Incompatible supply model format or labels")
            centroids = resource["centroids"]
            bounds = resource["origin_bounds"]
            self.min_score = float(resource.get("min_score", MIN_SCORE))
            self.min_margin = float(resource.get("min_margin", MIN_MARGIN))
        if (centroids.shape != (len(WIDTHS), len(LABELS), *FEATURE_SHAPE)
                or not np.isfinite(centroids).all()
                or not (0 < self.min_score <= 1 and 0 < self.min_margin <= 1)
                or bounds.shape != (len(WIDTHS), 2)
                or not np.isfinite(bounds).all() or np.any(bounds[:, 0] > bounds[:, 1])):
            raise ValueError("Invalid supply model centroids or anchor bounds")
        self.centroids = centroids
        self.bounds = bounds

    def read(self, crop: NativeSupplyCrop):
        index = WIDTHS.index(crop.client_width)
        features, origin = segment(crop.pixels, crop.client_width / 1920)
        return decode_anchored(features, origin, self.centroids[index], self.bounds[index],
                               self.min_score, self.min_margin)
