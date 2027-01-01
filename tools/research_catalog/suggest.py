"""Offline matching against commander-specific upgrade table descriptors."""

from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

import cv2
import numpy as np

from src.utils.logging_util import get_logger


logger = get_logger(__name__)


def _normalize(values):
    centered = values.astype(np.float32)
    centered -= centered.mean(axis=-1, keepdims=True)
    return centered / np.maximum(1, np.linalg.norm(centered, axis=-1, keepdims=True))


@lru_cache(maxsize=18)
def _references(commander):
    try:
        with np.load(Path(__file__).with_name("research_features.npz")) as data:
            keys = [key for key in data.files if key.startswith(commander + "|")]
            if keys:
                names = [key.split("|", 1)[1] for key in keys]
                return names, _normalize(np.stack([data[key] for key in keys]).reshape(len(keys), 2, 256))
    except (OSError, ValueError, BadZipFile, KeyError) as error:
        logger.warning("无法读取科技图标特征：%s", error)
    return [], None


def suggestions(commander, images):
    """Return only the strongest unambiguous row per tech, indexed like images."""
    names, references = _references(commander)
    if not names:
        return {}
    best = {}
    for index, image in images:
        gray = cv2.cvtColor(image[4:-4, 4:-4], cv2.COLOR_BGR2GRAY)
        feature = cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA)
        scores = (references @ _normalize(feature.ravel())).max(axis=1)
        winner = int(scores.argmax())
        score = scores[winner]
        runner_up = np.partition(scores, -2)[-2] if len(scores) > 1 else 0
        name = names[winner]
        if score >= 0.80 and score - runner_up >= 0.10 and score > best.get(name, (0,))[0]:
            best[name] = score, index
    return {index: name for name, (_, index) in best.items()}
