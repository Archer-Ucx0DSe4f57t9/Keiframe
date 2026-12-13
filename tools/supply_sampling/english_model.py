"""Fit the English native model on bright development states; audit the frozen output."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np

from src.game_readers.supply_centroid import (
    ANCHORED_FORMAT, CONTEXT, LABELS, WIDTHS, NativeSupplyCrop, NativeSupplyModel, segment,
)
from tools.supply_sampling.anchor_trial import hide_first_digit
from tools.supply_sampling.candidate import fit
from tools.supply_sampling.optimize_series import load_csv, split, write_csv
from tools.supply_sampling.recorded_series import SEQUENCE, SERIES


def build(series, output):
    rows = load_csv(series / "states.csv")
    arrays = {name: np.load(series / name, mmap_mode="r") for name in {r["array"] for r in rows}}
    banks, bounds = [], []
    for width in WIDTHS:
        examples, origins = [], []
        for background in ("bright", "dark"):
            group = [row for row in rows if int(row["width"]) == width and row["background"] == background]
            if ([row["expected"] for row in group] != SEQUENCE or
                    any(row["video"] != f"supply{background.title()}{width}.mp4" for row in group)):
                raise ValueError(f"Incomplete or unexpected English series: {background} {width}")
            for row in group:
                if split(row) != "development":
                    continue
                image = arrays[row["array"]][int(row["center"])]
                features, origin = segment(image, width / 1920)
                examples.append((dict(row, context_png=f"{row['video']} state {row['state']}"), features))
                origins.append(origin)
        banks.append(fit(examples))
        bounds.append((min(origins) - 2, max(origins) + 2))

    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "supply_en_v3.npz"
    np.savez_compressed(model_path, format=ANCHORED_FORMAT, labels=LABELS, widths=WIDTHS,
                        centroids=banks, origin_bounds=bounds, min_score=0.88, min_margin=0.02)
    model = NativeSupplyModel(model_path)
    predictions = []
    for row in rows:
        width, center = int(row["width"]), int(row["center"])
        roi = tuple(round(value * width / 1920) for value in CONTEXT)
        for frame in range(center - 8, center + 9):
            image = arrays[row["array"]][frame]
            samples = [("clean", image, row["expected"])]
            if frame == center and int(row["expected"].split("/")[0]) >= 10:
                samples.append(("first_hidden", hide_first_digit(image, width / 1920), ""))
            for scenario, pixels, expected in samples:
                result = model.read(NativeSupplyCrop(pixels, roi, width))
                actual = result[0] if result else ""
                status = "correct" if actual == expected else "wrong" if actual else "reject"
                predictions.append(dict(video=row["video"], state=row["state"], frame=frame,
                                        center=int(frame == center), split=split(row), scenario=scenario,
                                        expected=expected, actual=actual, status=status))
    write_csv(output / "predictions.csv", predictions)
    for name in sorted(arrays):
        bg, width = Path(name).stem.split("_")
        subset = [row for row in predictions if row["video"] == f"supply{bg.title()}{width}.mp4"]
        print(name, Counter((row["scenario"], row["status"]) for row in subset))
    if any(row["status"] != "correct" for row in predictions):
        raise ValueError("Recording audit failed; inspect predictions.csv before promoting the model")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", type=Path, default=SERIES.parent / "english70")
    parser.add_argument("--output", type=Path, default=SERIES.parent / "english_model")
    args = parser.parse_args()
    build(args.series, args.output)
