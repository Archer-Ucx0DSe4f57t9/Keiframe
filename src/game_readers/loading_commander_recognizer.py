"""左侧加载立绘的掩膜零均值归一化互相关匹配。"""

from pathlib import Path

import cv2
import numpy as np

from src.game_readers.commander_catalog import COMMANDERS
from src.utils.fileutil import get_resources_dir
from src.utils.logging_util import get_logger


logger = get_logger(__name__)
MODEL_NAME = "commander_loading_v1.npz"
FORMAT = "loading-commander-zncc-v1"
ROI = (110, 150, 420, 470)
SCALE_DIV = 4
DS_SHAPE = (80, 77)
_NAMES = tuple(item.canonical_en for item in COMMANDERS)
_RADIUS = 8
_OFFSETS = range(2 * _RADIUS // SCALE_DIV + 1)


class LoadingCommanderRecognizer:
    def __init__(self, model_path=None):
        self.reset()
        self.available = False
        try:
            if model_path is None:
                directory = get_resources_dir("templates", "loading_commanders")
                if not directory:
                    raise FileNotFoundError(MODEL_NAME)
                model_path = Path(directory) / MODEL_NAME
            self._load(model_path)
            self.available = True
        except Exception as exc:
            logger.warning("加载指挥官识别模型失败，已停用自动识别: %s", exc)

    def _load(self, path):
        with np.load(path, allow_pickle=False) as data:
            for key, expected in (
                ("format", FORMAT), ("commanders", _NAMES), ("roi", ROI),
                ("scale_div", SCALE_DIV), ("ds_shape", DS_SHAPE),
            ):
                if not np.array_equal(data[key], expected):
                    raise ValueError(f"Invalid {key}")
            templates = data["templates"]
            masks = data["masks"]
            counts = data["mask_counts"]

        shape = (len(_NAMES), DS_SHAPE[0] * DS_SHAPE[1])
        if (templates.shape != shape or templates.dtype != np.float32
                or masks.shape != shape or masks.dtype != np.uint8
                or np.any(masks > 1) or not np.array_equal(counts, masks.sum(axis=1))
                or np.any(counts <= 0) or not np.isfinite(templates).all()
                or np.any(templates[masks == 0])
                or not np.allclose(templates.sum(axis=1), 0, atol=1e-4)
                or not np.allclose(np.linalg.norm(templates, axis=1), 1)):
            raise ValueError("Invalid commander templates or masks")
        self._templates = templates
        self._masks = masks.astype(np.float32)
        self._counts = counts.astype(np.float32)

    def reset(self):
        self._candidate = None
        self._streak = 0

    def scores(self, frame):
        """每位指挥官在 25 个偏移中的最高分，按网格顺序返回。"""
        if (not self.available or not isinstance(frame, np.ndarray)
                or frame.dtype != np.uint8 or frame.shape[1:] != (1920, 3)
                or not 1072 <= frame.shape[0] <= 1088):
            return None
        x1, y1, x2, y2 = ROI
        region = frame[y1 - _RADIUS:y2 + _RADIUS, x1 - _RADIUS:x2 + _RADIUS]
        gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        # 310 宽的 ROI 居中取 308，25 个平移窗口共用一次精确的 4× 下采样。
        small = cv2.resize(gray[:, 1:-1], None, fx=1 / SCALE_DIV, fy=1 / SCALE_DIV,
                           interpolation=cv2.INTER_AREA)
        h, w = DS_SHAPE
        patches = np.array([
            small[y:y + h, x:x + w]
            for y in _OFFSETS for x in _OFFSETS
        ], dtype=np.float32).reshape(len(_OFFSETS) ** 2, -1)
        # 模板已在掩膜内去均值，分子无需再减去各窗口均值。
        sums = patches @ self._masks.T
        energy = (patches * patches) @ self._masks.T - sums * sums / self._counts
        valid = energy >= 5.0 ** 2 * self._counts
        scores = patches @ self._templates.T
        np.divide(scores, np.sqrt(np.maximum(energy, 0)), out=scores, where=valid)
        scores[~valid] = 0
        return scores.max(axis=0)

    def match_frame(self, frame):
        scores = self.scores(frame)
        if scores is None:
            return None
        second, best = np.argsort(scores)[-2:]
        if scores[best] >= 0.80 and scores[best] - scores[second] >= 0.25:
            return _NAMES[best]
        return None

    def confirm(self, name):
        if name is None or name != self._candidate:
            self.reset()
        if name is not None:
            self._candidate = name
            self._streak += 1
        return self._candidate if self._streak >= 3 else None

    def update(self, frame):
        return self.confirm(self.match_frame(frame))
