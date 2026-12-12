"""16:9 单选建筑面板的离线录入裁片，不负责判断科技或跟踪对局。"""

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class QueueIcon:
    image: np.ndarray
    suggested: bool


def normalize_client(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("需要完整的彩色游戏客户端截图")
    height, width = frame.shape[:2]
    if width * 9 != height * 16:
        raise ValueError("首版仅支持完整的 16:9 客户端截图，不支持黑边或局部裁片")
    if (width, height) == (1920, 1080):
        return frame
    return cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)


def has_queue_frame(normalized):
    strip = normalized[:, 836:875].max(axis=2)
    return (np.mean(strip[[931, 985, 990]] > 70) > 0.85
            and np.mean(strip[[929, 988]] < 35) > 0.8)


def extract_queue_icons(frame):
    normalized = normalize_client(frame)
    anchors = ((833, 935), (833, 994), (892, 994), (952, 994), (1011, 994))
    queue_present = has_queue_frame(normalized)
    icons = []
    for left, top in anchors:
        crop = normalized[top:top + 48, left:left + 48].copy()
        intensity = crop.max(axis=2)
        bands = np.concatenate((intensity[2:11, 3:-3], intensity[-11:-2, 3:-3]))
        icons.append(QueueIcon(crop, bool(queue_present and np.mean(bands > 35) > 0.12)))
    return normalized[875:1056, 385:1075].copy(), icons
