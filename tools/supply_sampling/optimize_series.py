"""Select a native supply model on bright development states, then score the fixed holdout."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from tools.supply_sampling import candidate as c
from tools.supply_sampling.recorded_series import SERIES
from tools.supply_sampling.sample import WIDTHS


V2_SHA256 = "e8f23000459f58773bf317a9ce16181d35f5277ac071af6a947a4f635ca407fe"


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def split(row):
    if row["background"] == "dark":
        return "dark_holdout"
    index = int(row["state"]) - 1
    slot = index % 14
    if slot < 10:
        return "development" if slot % 2 == 0 else "bright_holdout"
    return "development" if index < 14 else "bright_repeat"


def metrics(rows, column):
    correct = sum(r[column] == r["expected"] for r in rows)
    reject = sum(r[column] == "" for r in rows)
    return dict(total=len(rows), correct=correct, wrong=len(rows)-correct-reject, reject=reject)


def true_margin(features, value, bank):
    if len(features) != len(value):
        return -1.0
    margins = []
    for feature, char in zip(features, value):
        scores = c.glyph_scores(feature, bank)
        index = c.LABELS.index(char)
        margins.append(float(scores[index] - np.delete(scores, index).max()))
    return min(margins)


def select_bank(old, dev, baseline, width):
    # Equal representation of distinct strings; 4 repeated regression strings enter once.
    # Leave the whole development string out of adaptation during model selection.
    scored = []
    for row, features in dev:
        train = old + [(r, f) for r, f in dev if r["expected"] != row["expected"]]
        refit = c.fit(train)
        record = dict(width=width, state=row["state"], expected=row["expected"])
        for name, bank in (("v2", baseline), ("refit", refit)):
            record[name] = c.decode(features, bank) or ""
            record[name+"_margin"] = true_margin(features, row["expected"], bank)
        scored.append(record)
    def rank(name):
        m = metrics(scored, name)
        q10 = np.quantile([r[name+"_margin"] for r in scored], .10)
        return -m["wrong"], -m["reject"], float(q10)
    final = c.fit(old + dev)
    # Protect correct original-capture readings, even if the development margin improves.
    regresses = any(c.decode(f, baseline) == r["expected"] and c.decode(f, final) != r["expected"]
                    for r, f in old)
    choice = "refit" if not regresses and rank("refit") > rank("v2") else "v2"
    return (final if choice == "refit" else baseline), choice, scored


def run(series, capture, baseline_path, output):
    if hashlib.sha256(baseline_path.read_bytes()).hexdigest() != V2_SHA256:
        raise ValueError("Frozen V2 hash mismatch")
    with np.load(baseline_path, allow_pickle=False) as resource:
        baseline = resource["centroids"]
    rows = load_csv(series / "states.csv")
    arrays = {key: np.load(series / key, mmap_mode="r") for key in {r["array"] for r in rows}}
    source = load_csv(capture / "samples.csv")
    banks, dev_scores, choices = [], [], {}
    for i, width in enumerate(WIDTHS):
        old, dev = [], []
        for r in source:
            if int(r["width"]) == width:
                p = capture / r["context_png"].replace("_context.png", "_native.png")
                old.append((r, c.glyphs(c.read_image(p), width/1920)))
        for r in rows:
            if int(r["width"]) == width and split(r) == "development":
                image = arrays[r["array"]][int(r["center"])]
                features = c.glyphs(image, width/1920)
                if len(features) != len(r["expected"]):
                    raise ValueError(f"Check training crop segmentation: {r}")
                dev.append((r, features))
        if len(dev) != 29 or len(old) != 18:
            raise ValueError(f"Incomplete {width} training data")
        bank, choices[width], scored = select_bank(old, dev, baseline[i], width)
        banks.append(bank)
        dev_scores.extend(scored)
    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "supply.npz"
    np.savez_compressed(model_path, format=c.NATIVE_FORMAT, labels=c.LABELS, widths=WIDTHS,
                        centroids=banks, selection=[choices[w] for w in WIDTHS], parent=V2_SHA256)
    write_csv(output / "development.csv", dev_scores)
    # Candidate is fixed before reading any held-out crop for scoring.
    with np.load(model_path, allow_pickle=False) as resource:
        banks = resource["centroids"]
    centers, windows = [], []
    for r in rows:
        width, center, state = int(r["width"]), int(r["center"]), int(r["state"])
        index = WIDTHS.index(width)
        if center-8 < int(r["start"]) or center+8 >= int(r["end"]):
            raise ValueError(f"Unstable timing for {r['video']}, state {state}")
        for n in range(center-8, center+9):
            features = c.glyphs(arrays[r["array"]][n], width/1920)
            result = dict(video=r["video"], width=width, state=state, frame=n,
                          split=split(r), kind="regular" if (state-1)%14 < 10 else "repeat",
                          expected=r["expected"], v2=c.decode(features, baseline[index]) or "",
                          candidate=c.decode(features, banks[index]) or "")
            windows.append(result)
            if n == center:
                centers.append(result)
    write_csv(output / "centers.csv", centers)
    write_csv(output / "windows.csv", windows)
    summary = []
    for scope, group in (("centers", centers), ("windows", windows)):
        for key in ("development", "bright_holdout", "bright_repeat", "dark_holdout", "all"):
            for width in WIDTHS:
                subset = [r for r in group if r["width"] == width and (key == "all" or r["split"] == key)]
                for version in ("v2", "candidate"):
                    summary.append(dict(scope=scope, split=key, width=width, model=version,
                                        **metrics(subset, version)))
    write_csv(output / "summary.csv", summary)
    print(json.dumps(choices))
    for row in summary:
        if row["scope"] == "centers" and row["split"] in ("all", "dark_holdout"):
            print(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", type=Path, default=SERIES)
    parser.add_argument("--capture", type=Path, default=c.DEFAULT_OUTPUT / "capture")
    parser.add_argument("--baseline", type=Path, default=c.DEFAULT_OUTPUT / "candidate_native" / "supply.npz")
    parser.add_argument("--output", type=Path, default=c.DEFAULT_OUTPUT / "series_candidate")
    args = parser.parse_args()
    run(args.series, args.capture, args.baseline, args.output)
