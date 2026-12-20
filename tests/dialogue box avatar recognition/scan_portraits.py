"""Scan unlabelled screenshots with the existing single-frame detector."""
import argparse
import csv
from collections import Counter
from pathlib import Path

import cv2

from build_templates import read_image
from portrait_detector import ROOT, detect_frame


def main():
    parser = argparse.ArgumentParser(description="扫描截图中的左侧对话头像框")
    parser.add_argument("path", nargs="?", type=Path, help="单张图片或目录，默认扫描 tests 下其他图片")
    parser.add_argument("--csv", type=Path, help="另存为 CSV 文件")
    args = parser.parse_args()
    source = args.path or ROOT.parent
    if not source.exists():
        parser.error(f"找不到路径 {source}")
    paths = [source] if source.is_file() else sorted(source.rglob("*"))
    counts = Counter()
    rows = []
    for path in paths:
        if args.path is None and ROOT in path.parents:
            continue
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
            continue
        try:
            frame = read_image(path)
        except (OSError, ValueError, cv2.error) as exc:
            counts["读取失败"] += 1
            print(path, exc)
            continue
        h, w = frame.shape[:2]
        if w * 9 != h * 16:
            counts["非16:9"] += 1
            continue
        if args.path is None and w < 640:
            counts["小尺寸裁片"] += 1
            continue
        result = detect_frame(frame)
        label = "有框" if result["is_present"] else "无框"
        if result["status"] == "paused":
            label = "暂停"
        counts[label] += 1
        row = (str(path), f"{w}x{h}", label, result["race"] or "-", f"{result['score']:.5f}")
        print(*row, sep="\t")
        rows.append(row)

    if args.csv:
        if args.csv.suffix.lower() != ".csv":
            parser.error("输出文件需要 .csv 后缀")
        with args.csv.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(["路径", "分辨率", "判定", "最佳匹配种族", "得分"])
            writer.writerows(rows)
    print(f"已分析 {len(rows)} 张", dict(counts))


if __name__ == "__main__":
    main()
