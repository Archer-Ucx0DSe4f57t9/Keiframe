"""Native-pixel countdown panel coordinates for the player HUD."""

from dataclasses import dataclass

import numpy as np


SIZES = {(1920, 1080): 1920, (2560, 1440): 2560, (2558, 1440): 2560,
         (3840, 2160): 3840}


@dataclass(frozen=True)
class PanelLayout:
    right_distance: int
    header: tuple
    header_search: tuple
    digits: tuple


# Rectangles relative to the cropped panel at 1920x1080.
LAYOUTS = {
    "zh": PanelLayout(198, (32, 20, 147, 34), (27, 16, 152, 37), (58, 38, 125, 60)),
    "en": PanelLayout(282, (38, 19, 230, 35), (24, 15, 248, 38), (98, 38, 178, 60)),
}


def panel_box(width, height, language="zh"):
    nominal = SIZES[(width, height)]
    scale = nominal / 1920
    # Anchor to the right edge. Even crop coordinates also work on YUV420 video.
    distance = LAYOUTS[language].right_distance
    x = width - 2 * round(distance * scale / 2)
    y = 2 * round(100 * scale / 2)
    return x, y, 2 * round((distance - 10) * scale / 2), 2 * round(76 * scale / 2)


def native_panel(frame, language="zh"):
    """Return a view of the native HUD and its nominal model width."""
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3:
        return None
    height, width, channels = frame.shape
    nominal = SIZES.get((width, height))
    if channels != 3 or nominal is None:
        return None
    x, y, w, h = panel_box(width, height, language)
    return frame[y:y + h, x:x + w], nominal
