"""Build an explicitly labelled validation catalog from reference frames, not game data."""

import argparse
from pathlib import Path

import cv2

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.game_readers.research_queue_icons import extract_queue_icons


SAMPLES = (
    ("20261211_233616", 12, "科技实验室", ("蓝光", "橙色", "绿色", "导弹", "火焰"), (60,) * 5),
    ("20261211_233616", 26, "军械库", ("装甲",), (60,)),
    ("20261212_000905", 35, "机械研究所", ("A", "B", "C", "D"), (60, 40, 60, 60)),
    ("20261212_000905", 200, "锻炉", ("一级攻击",), (60,)),
    ("20261212_002040", 18, "锻炉", ("橙色60", "蓝色10"), (60, 10)),
    ("20261212_002040", 160, "舰队航标", ("航标甲", "航标乙"), (60, 60)),
)


def build_catalog(directory, destination):
    if destination.exists():
        raise ValueError("验收图库目标已存在，不覆盖")
    entries = []
    for clip, number, building, names, durations in SAMPLES:
        capture = cv2.VideoCapture(str(directory / f"SC2_{clip}.mp4"))
        try:
            capture.set(cv2.CAP_PROP_POS_FRAMES, number)
            ok, frame = capture.read()
        finally:
            capture.release()
        if not ok:
            raise ValueError(f"无法读取 {clip} 第 {number} 帧")
        _, slots = extract_queue_icons(frame)
        for name, seconds, slot in zip(names, durations, slots):
            if not slot.suggested:
                raise ValueError(f"验收样本不可用：{clip} / {name}")
            entries.append(ResearchEntry(building, name, seconds,
                                         cv2.imencode(".png", slot.image)[1].tobytes()))
    catalog = ResearchCatalog(destination)
    catalog.save(entries)
    return catalog


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从原始录像生成独立验收图库（非官方科技数据）")
    parser.add_argument("recordings", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build_catalog(args.recordings, args.destination)
