"""Native-pixel panel coordinates for the Chinese player HUD."""

import numpy as np


SIZES = {(1920, 1080): 1920, (2560, 1440): 2560, (2558, 1440): 2560,
         (3840, 2160): 3840}


def panel_box(width, height):
    nominal = SIZES[(width, height)]
    scale = nominal / 1920
    # Anchor to the right edge. Even crop coordinates also work on YUV420 video.
    x = width - 2 * round(198 * scale / 2)
    y = 2 * round(100 * scale / 2)
    return x, y, 2 * round(188 * scale / 2), 2 * round(76 * scale / 2)

def native_panel(frame):
    """Return a view of the native HUD and its nominal model width."""
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3:
        return None
    height, width, channels = frame.shape
    nominal = SIZES.get((width, height))
    if channels != 3 or nominal is None:
        return None
    x, y, w, h = panel_box(width, height)
    return frame[y:y + h, x:x + w], nominal
