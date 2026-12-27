"""Left dialogue frame recognition on shared SC2 screenshots."""
from dataclasses import dataclass
from pathlib import Path
import threading
import time

import cv2
import numpy as np

from src.utils.fileutil import get_resources_dir
from src.utils.logging_util import get_logger

logger = get_logger(__name__)
RACES = ("terran", "protoss", "zerg")
BOX = (6, 307, 252, 675)
PAD = 5
SIDES = ("top", "bottom", "left", "right")
HIGH, LOW = 0.45, 0.30


def normalize(bgr_img):
    if (not isinstance(bgr_img, np.ndarray) or bgr_img.ndim != 3
            or bgr_img.shape[2] != 3 or bgr_img.dtype != np.uint8):
        return None
    h, w = bgr_img.shape[:2]
    if not h or w * 9 != h * 16:
        return None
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


def load_templates():
    directory = get_resources_dir("templates", "dialogue_portrait")
    if not directory:
        raise FileNotFoundError("dialogue_portrait")
    with np.load(Path(directory) / "portrait_templates.npz", allow_pickle=False) as data:
        # Each mask label is a solid rectangle. Slice it to avoid masked
        # normalized correlation's zero-variance NaNs and weight sides equally.
        mask = data["mask"]
        if mask.shape != (368, 246):
            raise ValueError("Invalid mask size")
        strips = []
        for label in range(1, 5):
            x, y, w, h = cv2.boundingRect((mask == label).astype(np.uint8))
            if not w or not h:
                raise ValueError("Missing ring side")
            strips.append((slice(y, y+h), slice(x, x+w)))
        result = {}
        for race in RACES:
            target = data[race]
            if target.shape != mask.shape or target.dtype != np.float32 or not np.isfinite(target).all():
                raise ValueError(f"Invalid {race} template")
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


class DialoguePortraitDetector:
    def __init__(self):
        try:
            self.templates = load_templates()
        except Exception as exc:
            logger.warning("对话头像模板加载失败，跳过头像识别: %s", exc)
            self.templates = {}

    @property
    def available(self):
        return bool(self.templates)

    def detect_frame(self, bgr_img):
        frame = normalize(bgr_img)
        if frame is None or not self.available:
            status = "unsupported_geometry" if frame is None else "unavailable"
            return dict(status=status, score=0.0, race=None, is_present=False, matches={})
        paused, gate = menu_gate(frame)
        if paused:
            return dict(status="paused", score=0.0, race=None, is_present=False,
                        gate=gate, matches={})
        edge = features(frame)
        matches = {race: match(edge, strips) for race, strips in self.templates.items()}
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
        if result["status"] != "active":
            return None
        score = result["score"]
        change = score <= self.t_low if self.is_present else score >= self.t_high
        self.count = self.count + 1 if change else 0
        if self.count < (self.k_off if self.is_present else self.k_on):
            return None
        self.count = 0
        self.is_present = not self.is_present
        return "on" if self.is_present else "off"

@dataclass(frozen=True)
class PortraitSample:
    second: int
    present: bool
    event: str | None = None


class PortraitMonitor:
    """One worker writes samples. The GUI only reads immutable snapshots."""

    def __init__(self, state, start_second, end_second):
        self.state = state
        self.start_second = start_second
        self.end_second = end_second
        self.detector = None
        self.machine = PortraitStateMachine()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._closed = False
        self.reset()

    def start_window(self, start_second, end_second):
        """Reuse loaded templates, but never carry dialogue state across windows."""
        if (start_second, end_second) != (self.start_second, self.end_second):
            self.reset()
            self.start_second, self.end_second = start_second, end_second
        self.start()

    def start(self):
        if self._thread or self._closed or self.state.app_closing:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="DialoguePortrait", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None

    def reset(self):
        self.stop()
        self.machine.reset()
        self._last_capture = None
        self._last_second = None
        self._advanced_at = None
        with self._lock:
            self._samples = []
            self._unavailable = None

    def shutdown(self):
        self._closed = True
        self.reset()

    def snapshot(self):
        with self._lock:
            return tuple(self._samples), self._unavailable

    def _disable(self, reason):
        with self._lock:
            self._unavailable = reason

    def _run(self):
        try:
            if self.detector is None:
                self.detector = DialoguePortraitDetector()
            if not self.detector.available:
                self._disable("unavailable")
                return
            while not self.state.app_closing and not self._stop.is_set():
                self._process_once()
                if self._unavailable or self._stop.wait(0.05):
                    break
        except Exception:
            logger.warning("头像采样失败，本轮跳过", exc_info=True)
            self._disable("failed")

    def _process_once(self):
        state = self.state
        if self._closed or state.app_closing or self._unavailable:
            return
        with state.screenshot_lock:
            stamp = state.screenshot_captured_at
            second = state.screenshot_game_second
            if (not stamp or stamp == self._last_capture or time.perf_counter() - stamp > 0.75
                    or second is None or state.latest_screenshot is None):
                return
            if second > self.end_second:
                self._stop.set()
                return
            if second < self.start_second:
                return
            native = getattr(state, "latest_screenshot_native_shape", None)
            frame = state.latest_screenshot.copy()
        # Width normalization can round a near-16:9 client to exactly 1080 rows.
        if native and native[1] * 9 != native[0] * 16:
            self._disable("unsupported_geometry")
            return
        self.process_frame(frame, stamp, second)

    def process_frame(self, frame, captured_at, game_second):
        if (self._closed or self.state.app_closing or self._unavailable
                or game_second is None or not self.start_second <= game_second <= self.end_second
                or captured_at is None or self._last_capture is not None and captured_at <= self._last_capture):
            return
        self._last_capture = captured_at
        if self._last_second is None or game_second > self._last_second:
            self._last_second = game_second
            self._advanced_at = captured_at
        elif game_second < self._last_second or captured_at - self._advanced_at > 1.25:
            return

        if self.detector is None:
            self.detector = DialoguePortraitDetector()
        result = self.detector.detect_frame(frame)
        if result["status"] == "paused":
            return
        if result["status"] != "active":
            self._disable(result["status"])
            return
        event = self.machine.update(result)
        sample = PortraitSample(game_second, self.machine.is_present, event)
        with self._lock:
            self._samples.append(sample)
        return sample
