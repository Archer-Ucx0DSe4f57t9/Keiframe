"""Offline Chinese supply candidate. Build from string labels or read a new SC2 frame."""

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

from src.game_readers.supply_centroid import (
    ANCHORED_FORMAT, CONTEXT, FEATURE_SHAPE, LABELS, MIN_MARGIN, MIN_SCORE, WIDTHS,
    NativeSupplyCrop, NativeSupplyModel, decode_anchored, decode_scored, glyph_scores, segment,
)
from tools.supply_sampling.sample import crop


FORMAT = "supply-white-centroid-v1"
NATIVE_FORMAT = "supply-native-centroid-v2"
DEFAULT_OUTPUT = Path(__file__).with_name("output")
DEFAULT_MODEL = DEFAULT_OUTPUT / "candidate" / "supply.npz"


def read_image(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Invalid image: {path}")
    return image


def glyphs(context, scale=1.0):
    return segment(context, scale)[0]


def read_anchored(features, origin, bank, bounds):
    reading = decode_anchored(features, origin, bank, bounds)
    return reading[0] if reading is not None else None


def fit(examples):
    groups = {char: [] for char in LABELS}
    for row, features in examples:
        expected = row["expected"]
        if len(features) != len(expected):
            raise ValueError(f"Ambiguous segmentation: {row['context_png']} expected {expected}")
        for char, feature in zip(expected, features):
            groups[char].append(feature)
    centroids = []
    for char, features in groups.items():
        if not features:
            raise ValueError(f"No training examples for {char}")
        mean = np.mean(features, axis=0)
        centroids.append(mean / np.linalg.norm(mean))
    return np.stack(centroids)


def decode(features, centroids):
    reading = decode_scored(features, centroids)
    return reading[0] if reading is not None else None


def build(samples, model_path, native=False):
    examples = []
    with (samples / "samples.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            filename = row["context_png"]
            scale = 1
            if native:
                filename = filename.removesuffix("_context.png") + "_native.png"
                scale = int(row["width"]) / 1920
            examples.append((row, glyphs(read_image(samples / filename), scale)))
    banks, report = [], []
    for width in WIDTHS:
        group = [(row, features) for row, features in examples if int(row["width"]) == width]
        banks.append(fit(group))
        for row, features in group:
            # Exclude both the test video and every occurrence of its complete string.
            train = [(other, glyph_list) for other, glyph_list in group
                     if other["video"] != row["video"] and other["expected"] != row["expected"]]
            actual = decode(features, fit(train))
            report.append(dict(width=width, video=row["video"], id=row["id"],
                               expected=row["expected"], actual=actual or "",
                               correct=actual == row["expected"]))
    model_path.parent.mkdir(parents=True, exist_ok=True)
    with model_path.open("wb") as stream:
        np.savez_compressed(stream, format=NATIVE_FORMAT if native else FORMAT,
                            labels=LABELS, widths=WIDTHS, centroids=banks)
    with model_path.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=report[0].keys())
        writer.writeheader()
        writer.writerows(report)
    for width in WIDTHS:
        rows = [r for r in report if r["width"] == width]
        print(f"{width}: {sum(r['correct'] for r in rows)}/{len(rows)} held out")


def predict(frame, model_path):
    height, width = frame.shape[:2]
    if width not in WIDTHS or height != width * 9 // 16:
        raise ValueError(f"Unsupported client dimensions: {width}x{height}")
    with np.load(model_path, allow_pickle=False) as resource:
        version = str(resource["format"])
        if (version not in (FORMAT, NATIVE_FORMAT, ANCHORED_FORMAT) or str(resource["labels"]) != LABELS or
                tuple(resource["widths"]) != WIDTHS):
            raise ValueError("Incompatible supply model")
        if version != ANCHORED_FORMAT:
            bank = resource["centroids"][WIDTHS.index(width)]
    if version == ANCHORED_FORMAT:
        reading = NativeSupplyModel(model_path).read(NativeSupplyCrop.from_frame(frame))
        return reading[0] if reading else None
    if version == NATIVE_FORMAT:
        scale = width / 1920
        native_box = tuple(round(v * scale) for v in CONTEXT)
        features, _ = segment(crop(frame, native_box), scale)
        return decode(features, bank)
    canonical = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA) if width != 1920 else frame
    return decode(glyphs(crop(canonical, CONTEXT)), bank)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    builder = commands.add_parser("build")
    builder.add_argument("--samples", type=Path, default=DEFAULT_OUTPUT / "capture")
    builder.add_argument("--native", action="store_true", help="extract strokes before downsampling")
    reader = commands.add_parser("read")
    reader.add_argument("image", type=Path)
    builder.add_argument("--model", type=Path)
    reader.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    if args.action == "build":
        model = DEFAULT_OUTPUT / "candidate_native" / "supply.npz" if args.native else DEFAULT_MODEL
        build(args.samples, args.model or model, args.native)
    else:
        print(predict(read_image(args.image), args.model) or "unknown")


if __name__ == "__main__":
    main()
