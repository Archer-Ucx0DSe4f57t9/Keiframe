"""Offline discovery of stable queue icons across one commander's recordings."""

from dataclasses import dataclass, field
import math
from pathlib import Path

import cv2
import numpy as np

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.game_readers.ppocr_opencv_provider import OpenCVDNNPPOCRv5Provider
from src.game_readers.research_queue_icons import extract_queue_icons, normalize_client, queue_offset
from src.game_readers.research_queue_reader import (
    ResearchQueueReader, _features, _title, similar_title,
)
from src.utils.logging_util import get_logger


logger = get_logger(__name__)
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".avi", ".mov")
MAX_ICON_ERROR = 10


@dataclass
class Candidate:
    image: np.ndarray
    panel: np.ndarray
    path: Path
    frame: int
    slot: int
    feature: np.ndarray
    known: ResearchEntry | None
    suggestion: str | None = None


@dataclass
class BuildingGroup:
    name: str
    title: bytes
    icons: list[Candidate] = field(default_factory=list)
    review: bool = False


def _distance(left, right):
    return cv2.norm(left, right, cv2.NORM_L1) / left.size


def _same_icon(image, feature, other):
    error = _distance(feature, other.feature)
    if error <= MAX_ICON_ERROR:
        return True
    # Waiting slots round to slightly different x coordinates at 1920 width.
    return error <= 23 and any(
        _distance(_features(np.roll(image, dx, axis=1)), other.feature) <= MAX_ICON_ERROR
        for dx in (-1, 1)
    )


def _trim_line(line):
    columns = np.flatnonzero(line.max(axis=(0, 2)) > 85)
    if not len(columns):
        return None
    return line[:, max(0, columns[0] - 5):columns[-1] + 6]


class QueueScanner:
    def __init__(self, entries, ocr):
        self.reader = ResearchQueueReader(entries)
        self.ocr = ocr
        self.groups = []
        self.warnings = []
        self.status_cache = []
        self.previous = None

    def _recognize(self, line):
        line = _trim_line(line)
        if self.ocr is None or line is None:
            return ""
        try:
            return self.ocr.recognize(line)[0].strip()
        except (cv2.error, RuntimeError, ValueError) as error:
            logger.warning("科技录像 OCR 失败：%s", error)
            self.ocr = None
            self.warnings.append("OCR 读取失败，后续建筑请按面板复核。")
            return ""

    def _status(self, frame):
        line = frame[949:973, 886:1034]
        signature = np.packbits(line.max(axis=2) > 75).tobytes()
        for known, status in self.status_cache:
            if signature == known or similar_title(signature, known):
                return status
        text = self._recognize(line).lower().replace(" ", "")
        if any(word in text for word in ("折跃", "训练", "生产", "孵化", "变形",
                                         "warping", "training", "morphing")):
            status = "production"
        elif any(word in text for word in ("研发", "研究", "research")):
            status = "research"
        else:
            status = "review"
        self.status_cache.append((signature, status))
        return status

    def _group(self, title, frame):
        for group in self.groups:
            if similar_title(group.title, title):
                return group
        name = self._recognize(frame[889:918, 800:1087])
        if name:
            for group in self.groups:
                if group.name == name:
                    return group
        group = BuildingGroup(name, title)
        self.groups.append(group)
        return group

    def observe(self, frame, path, number):
        previous, self.previous = self.previous, None
        frame = normalize_client(frame)
        offset = queue_offset(frame)
        if offset is None:
            return
        # The lower HUD has a dark grey title background (peak channel ~22).
        hud = frame[offset:]
        threshold = 40 if offset else 20
        if np.mean(hud[884:926, 824:1060].max(axis=2) > threshold) > 0.30:
            return
        title = _title(hud)
        if not title:
            return
        status = self._status(hud)
        if status == "production":
            return
        panel, icons = extract_queue_icons(frame)
        features = {i: _features(icon.image) for i, icon in enumerate(icons) if icon.suggested}
        self.previous = title, features
        if previous is None or not similar_title(previous[0], title):
            return
        for slot, feature in features.items():
            if slot not in previous[1] or _distance(previous[1][slot], feature) > MAX_ICON_ERROR:
                continue
            group = self._group(title, hud)
            group.review |= status == "review"
            if any(_same_icon(icons[slot].image, feature, other) for other in group.icons):
                continue
            # Match each slot independently, including queues with an unknown head.
            image = icons[slot].image
            known = self.match(image, group.name)
            group.icons.append(Candidate(image, panel, path, number, slot, feature, known))

    def match(self, image, building):
        return self.reader._match(image, building.strip() or None)

    def scan_video(self, path, progress, cancelled):
        self.previous = None
        capture = cv2.VideoCapture(str(path))
        try:
            fps = capture.get(cv2.CAP_PROP_FPS)
            count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
            total = int(count) if math.isfinite(count) and count > 0 else 0
            stride = max(1, round(fps / 8)) if math.isfinite(fps) else 1
            number = 0
            while not cancelled() and capture.grab():
                if number % stride == 0:
                    ok, frame = capture.retrieve()
                    if not ok:
                        raise ValueError(f"第 {number} 帧解码失败")
                    self.observe(frame, path, number)
                    if number % (stride * 4) == 0:
                        progress(number, total)
                number += 1
            if not cancelled():
                if not number:
                    raise ValueError("无法打开或没有可读帧")
                if number + 1 < total:
                    raise ValueError(f"解码提前结束（{number}/{total} 帧）")
        finally:
            capture.release()
            self.previous = None


def scan_recordings(paths, catalog_path, progress, cancelled):
    entries = ResearchCatalog.read_entries(catalog_path)
    try:
        ocr = OpenCVDNNPPOCRv5Provider()
    except (OSError, RuntimeError, ValueError, cv2.error) as error:
        logger.warning("科技录像 OCR 不可用：%s", error)
        ocr = None
    scanner = QueueScanner(entries, ocr)
    if ocr is None:
        scanner.warnings.append("OCR 不可用，请按面板填写建筑并排除生产队列。")
    for index, path in enumerate(paths):
        if cancelled():
            break
        try:
            scanner.scan_video(path, lambda n, total: progress(index, n, total), cancelled)
        except (ValueError, OSError, cv2.error) as error:
            scanner.warnings.append(f"{path.name} · {error}")
    scanner.ocr = None
    return scanner
