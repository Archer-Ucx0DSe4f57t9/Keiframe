"""Replay the annotated editor clips and check stable windows, red panels and tail."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np

from .build_model import center_frame
from .extract import DEFAULT_RECORDINGS, SEQUENCE, clips
from .geometry import LAYOUTS, panel_box
from .reader import CountdownReader, region


def red_fill(panel, scale):
    # Independent annotation cue: flat interior beside the digits. The reader
    # itself checks the colored outer border and the language-specific title.
    b, g, r = np.median(region(panel, scale, 40, 46, 56, 53), axis=(0, 1))
    return r > 24 and r - max(b, g) > 18 and abs(g - b) < 6


def tail_boundaries(changes, tail):
    # The editor jumps from 29:59 to 1:35, then ticks once per second.
    # Locate each change independently of the reader and its predictions.
    start = max(range(tail * 8 - 12, tail * 8 + 13), key=changes.__getitem__)
    ticks = [start]
    for step in range(1, 6):
        expected = start + 8 * step
        ticks.append(max(range(expected - 2, expected + 3), key=changes.__getitem__))
    return ticks


def verify_clip(reader, width, clip):
    x, y, w, h = panel_box(clip.width, clip.height, clip.language)
    frame = np.zeros((clip.height, clip.width, 3), np.uint8)
    reader.reset()
    readings = []
    red = []
    checks = Counter()
    errors = []
    changes = {}
    previous_line = None
    tail_digits = (61, 38, 120, 60) if clip.language == "zh" else LAYOUTS["en"].digits

    def check(group, index, expected):
        checks[group] += 1
        if readings[index] != expected:
            errors.append((group, index, expected, readings[index]))

    for index, panel in clip.panels():
        frame[y:y+h, x:x+w] = panel
        readings.append(reader.update(frame, index / 8))
        red.append(red_fill(panel, width / 1920))
        if index < (clip.appearance + 10) * 8:
            check("startup", index, None)
        if index >= clip.series * 8 and red[-1]:
            check("red", index, None)
        if index >= clip.tail * 8 - 13:
            line = region(panel, width / 1920, *tail_digits).min(axis=2).astype(np.int16)
            if previous_line is not None:
                changes[index] = np.abs(line - previous_line).mean()
            previous_line = line

    for i, seconds in enumerate(SEQUENCE):
        group = "fit" if i < 24 else "holdout"
        center = center_frame(clip.series, clip.tail, i)
        for index in range(center - 6, center + 7):
            expected = None if red[index] else seconds
            check(group + "_window", index, expected)
        check(group + ("_red" if red[center] else "_normal"), center,
              None if red[center] else seconds)

    ticks = tail_boundaries(changes, clip.tail)
    first_red = next(i for i in range(ticks[-1], len(red)) if red[i])
    for i, (start, end) in enumerate(zip(ticks, ticks[1:] + [first_red])):
        for index in range(start, end):
            check("tail_normal", index, 95 - i)
    for index in range(first_red, len(red)):
        check("tail_after_red", index, None)
    return checks, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", nargs="?", type=Path, default=DEFAULT_RECORDINGS)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    args = parser.parse_args()
    reader = CountdownReader(language=args.language)
    totals = Counter()
    failed = False
    for width in (1920, 2560, 3840):
        for clip in clips(args.recordings, width, args.language):
            checks, errors = verify_clip(reader, width, clip)
            print(width, clip.race, dict(checks), "errors", len(errors), errors[:5], flush=True)
            totals.update(checks)
            failed |= bool(errors)
    print("Total:", dict(totals))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
