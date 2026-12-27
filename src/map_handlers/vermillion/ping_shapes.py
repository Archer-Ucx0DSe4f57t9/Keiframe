"""Compatibility adapter for offline callers using the previous tuple API."""

from src.game_readers.minimap_red_dot_detector import RedDotFrameAnalyzer


def minimap_bounds(geometry):
    return geometry.left, geometry.top, geometry.width, geometry.height


class PingShapes:
    def __init__(self, geometry):
        self.bounds = minimap_bounds(geometry)
        self._analyzer = RedDotFrameAnalyzer()

    def frame(self, image):
        return self._analyzer.analyze_diamonds(image, self.bounds)

    def analyze(self, image):
        frame = self.frame(image)
        return frame.mask, frame.pulses, frame.cores
