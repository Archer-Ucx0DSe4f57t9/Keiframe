"""Fit a native supply text-start check and audit clean frames and simulated first-digit occlusion."""

import argparse
import hashlib
from pathlib import Path

import numpy as np

from tools.supply_sampling import candidate as c
from tools.supply_sampling.optimize_series import V2_SHA256, load_csv, metrics, split, write_csv
from tools.supply_sampling.recorded_series import SERIES
from tools.supply_sampling.sample import WIDTHS


def hide_first_digit(image, scale):
    # Fixed stripe in HUD coordinates, independent of the predicted or expected text.
    masked = image.copy()
    bg = image[round(5*scale):round(35*scale), round(110*scale):round(120*scale)]
    masked[round(5*scale):round(35*scale), round(14*scale):round(31*scale)] = np.median(
        bg.reshape(-1, 3), axis=0)
    return masked


def run(series, capture, baseline_path, output):
    if hashlib.sha256(baseline_path.read_bytes()).hexdigest() != V2_SHA256:
        raise ValueError("Frozen V2 hash mismatch")
    with np.load(baseline_path, allow_pickle=False) as resource:
        banks = resource["centroids"]
    original = load_csv(capture / "samples.csv")
    rows = load_csv(series / "states.csv")
    arrays = {p: np.load(series / p, mmap_mode="r") for p in {r["array"] for r in rows}}
    bounds = []
    for width in WIDTHS:
        origins = []
        scale = width / 1920
        for r in original:
            if int(r["width"]) == width:
                path = r["context_png"].replace("_context.png", "_native.png")
                origins.append(c.segment(c.read_image(capture / path), scale)[1])
        for r in rows:
            if int(r["width"]) == width and split(r) == "development":
                origins.append(c.segment(arrays[r["array"]][int(r["center"])], scale)[1])
        if len(origins) != 47 or None in origins:
            raise ValueError(f"Missing text-start samples for {width}")
        # Allow two canonical pixels of drift beyond the entire observed training range.
        bounds.append((min(origins)-2, max(origins)+2))
    output.mkdir(parents=True, exist_ok=True)
    model = output / "supply.npz"
    np.savez_compressed(model, format=c.ANCHORED_FORMAT, labels=c.LABELS, widths=WIDTHS,
                        centroids=banks, origin_bounds=bounds, parent=V2_SHA256)
    scores = []
    for r in rows:
        width, center = int(r["width"]), int(r["center"])
        scale, index = width / 1920, WIDTHS.index(width)
        frames = arrays[r["array"]]
        for n in range(center-8, center+9):
            scenarios = [("clean", frames[n], r["expected"])]
            if n == center and int(r["expected"].split("/")[0]) >= 10:
                scenarios.append(("first_hidden", hide_first_digit(frames[n], scale), ""))
            for scenario, image, expected in scenarios:
                features, origin = c.segment(image, scale)
                base = c.decode(features, banks[index]) or ""
                guarded = c.read_anchored(features, origin, banks[index], bounds[index]) or ""
                scores.append(dict(video=r["video"], width=width, state=r["state"], frame=n,
                                   center=int(n == center), split=split(r), scenario=scenario,
                                   label=r["expected"], expected=expected, origin=origin, v2=base, v3=guarded))
    write_csv(output / "predictions.csv", scores)
    summary = []
    for width in WIDTHS:
        for subset in ("all", "development", "dark_holdout", "bright_holdout", "bright_repeat"):
            selected = [r for r in scores if r["width"] == width and (subset == "all" or r["split"] == subset)]
            for key in ("clean_centers", "clean_frames", "first_hidden"):
                if key == "first_hidden":
                    group = [r for r in selected if r["scenario"] == key]
                else:
                    group = [r for r in selected if r["scenario"] == "clean" and
                             (key == "clean_frames" or r["center"])]
                for name in ("v2", "v3"):
                    if key == "first_hidden":
                        rejected = sum(not r[name] for r in group)
                        m = dict(total=len(group), correct=rejected, wrong=len(group)-rejected, reject=rejected)
                    else:
                        m = metrics(group, name)
                    summary.append(dict(width=width, split=subset, scenario=key, model=name, **m))
    write_csv(output / "summary.csv", summary)
    for r in summary:
        if r["split"] == "all":
            print(r)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", type=Path, default=SERIES)
    parser.add_argument("--capture", type=Path, default=c.DEFAULT_OUTPUT / "capture")
    parser.add_argument("--baseline", type=Path, default=c.DEFAULT_OUTPUT / "candidate_native" / "supply.npz")
    parser.add_argument("--output", type=Path, default=c.DEFAULT_OUTPUT / "candidate_anchored")
    args = parser.parse_args()
    run(args.series, args.capture, args.baseline, args.output)
