"""Check the native candidate on complete ±1 second windows with per-state held-out banks."""

import argparse
import csv
from pathlib import Path

import cv2

from tools.supply_sampling.candidate import DEFAULT_OUTPUT, decode, fit, glyphs, read_image
from tools.supply_sampling.sample import CONTEXT, crop


def evaluate(recordings, samples, output):
    with (samples / "samples.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    examples = []
    for row in rows:
        path = row["context_png"].removesuffix("_context.png") + "_native.png"
        examples.append((row, glyphs(read_image(samples / path), int(row["width"]) / 1920)))
    results = []
    for video in sorted({row["video"] for row in rows}):
        windows = {}
        for row in rows:
            if row["video"] != video:
                continue
            train = [(r, f) for r, f in examples if r["width"] == row["width"]
                     and r["video"] != video and r["expected"] != row["expected"]]
            bank = fit(train)
            radius = round(float(row["fps"]))
            center = int(row["frame"])
            for frame_number in range(center-radius, center+radius+1):
                windows[frame_number] = (row, bank)
        cap = cv2.VideoCapture(str(recordings / video))
        try:
            for number in range(max(windows) + 1):
                if not cap.grab():
                    raise ValueError(f"Could not read {video} at frame {number}")
                if number not in windows:
                    continue
                ok, frame = cap.retrieve()
                row, bank = windows[number]
                width = int(row["width"])
                if not ok or frame.shape[:2] != (width * 9 // 16, width):
                    raise ValueError(f"Invalid frame {video} {number}")
                scale = width / 1920
                context = crop(frame, tuple(round(v * scale) for v in CONTEXT))
                actual = decode(glyphs(context, scale), bank)
                results.append(dict(video=video, id=row["id"], frame=number,
                                    expected=row["expected"], actual=actual or ""))
        finally:
            cap.release()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
    for video in sorted({r["video"] for r in results}):
        group = [r for r in results if r["video"] == video]
        correct = sum(r["expected"] == r["actual"] for r in group)
        rejected = sum(not r["actual"] for r in group)
        print(f"{video}: {correct} correct, {len(group)-correct-rejected} wrong, {rejected} rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", type=Path)
    parser.add_argument("--samples", type=Path, default=DEFAULT_OUTPUT / "capture")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT / "candidate_native" / "windows.csv")
    args = parser.parse_args()
    evaluate(args.recordings, args.samples, args.output)
