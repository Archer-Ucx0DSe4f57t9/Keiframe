"""Compare small ROI translations on the labeled production-baseline crops."""

import argparse
import csv
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from src.game_readers.white_supply_recognizer import WhiteSupplyRecognizer
from tools.supply_sampling.sample import ARCHIVED_TEMPLATE_ROOT, CONTEXT, WIDTHS, classify_reading


class CropReader(WhiteSupplyRecognizer):
    """Express the original-size ROI in the coordinate system of a saved context crop."""

    def get_base_roi(self, lang, use_debug_roi=False):
        return self.crop_roi


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path, help="output directory from sample.py")
    args = parser.parse_args()
    with (args.samples / "samples.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    reader = CropReader(template_root=ARCHIVED_TEMPLATE_ROOT, debug=False)
    grid = (-4, -2, 0, 2, 4)
    summaries = []
    for width in WIDTHS:
        clips = []
        for row in rows:
            if int(row["width"]) == width:
                data = np.fromfile(args.samples / row["context_png"], dtype=np.uint8)
                clips.append((row, cv2.imdecode(data, cv2.IMREAD_COLOR)))
        if len(clips) != 18:
            raise ValueError(f"Expected 18 samples for {width}, got {len(clips)}")
        for dx in grid:
            for dy in grid:
                counts = Counter()
                for row, image in clips:
                    x, y, w, h = map(int, row["roi"].split())
                    x, y = x - CONTEXT[0] + dx, y - CONTEXT[1] + dy
                    if min(x, y) < 0 or x + w > image.shape[1] or y + h > image.shape[0]:
                        raise ValueError("ROI outside saved context")
                    reader.crop_roi = (x, y, w, h)
                    result = reader.recognize_legacy(image, lang="cn", scale_factor=1)
                    raw = result["raw"] if result else ""
                    if dx == dy == 0 and raw != row["actual"]:
                        raise ValueError(f"Zero offset did not reproduce {row['context_png']}")
                    counts[classify_reading(raw, row["expected"])] += 1
                summaries.append(dict(width=width, dx=dx, dy=dy, correct=counts["correct"],
                                      wrong=counts["wrong"], reject=counts["reject"]))
        best = max(r["correct"] for r in summaries if r["width"] == width)
        print(f"{width}: best of {len(grid) ** 2} translations = {best}/18", flush=True)
    with (args.samples / "roi_sweep.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=summaries[0].keys())
        writer.writeheader()
        writer.writerows(summaries)


if __name__ == "__main__":
    main()
