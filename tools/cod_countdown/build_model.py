"""Fit native glyph banks using only the first 24 fixed editor values."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np

from .extract import DEFAULT_RECORDINGS, SEQUENCE, clips
from .geometry import LAYOUTS
from .reader import LABELS, default_model, bright_ink, glyphs, region


def center_frame(series, tail, index):
    # Interpolate between both filename anchors so clock drift does not accumulate.
    return round(8 * (series + (index + 0.5) * (tail - series) / len(SEQUENCE)))


def fit(recordings, width, language="zh"):
    scale = width / 1920
    layout = LAYOUTS[language]
    header = None
    banks = [[] for _ in LABELS]
    centers = []
    for clip in clips(recordings, width, language):
        if language == "en" and clip.race == "Z":
            continue  # Reserve one entire recording at each width for verification.
        samples = {}
        for i, seconds in enumerate(SEQUENCE[:24]):
            text = f"{seconds // 60}:{seconds % 60:02d}"
            at = center_frame(clip.series, clip.tail, i)
            for index in (at - 4, at, at + 4):
                samples[index] = text
        for index, panel in clip.panels(samples):
            text = samples[index]
            if header is None:
                header = bright_ink(region(panel, scale, *layout.header))
            search = bright_ink(region(panel, scale, *layout.header_search))
            corr = cv2.matchTemplate(search, header, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, _) = cv2.minMaxLoc(corr)
            features, center = glyphs(panel, scale, language)
            if score < 0.85 or len(features) != len(text):
                raise ValueError(f"Check calibration: {width} {clip.race} {text}, score={score}")
            centers.append(center - x + round(layout.header[0] * scale) - round(layout.header_search[0] * scale))
            for char, feature in zip(text, features):
                bank = banks[LABELS.index(char)]
                if not bank or np.max(np.asarray(bank) @ feature) < 0.998:
                    bank.append(feature)
        print(clip.path.name, flush=True)
    if not all(banks):
        raise ValueError(f"Incomplete glyph coverage at {width}")
    return dict(header=header, features=np.concatenate(banks),
                classes=np.repeat(np.arange(len(banks)), list(map(len, banks))),
                center=np.median(centers))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", nargs="?", type=Path, default=DEFAULT_RECORDINGS)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--model", type=Path)
    args = parser.parse_args()
    target = args.model or default_model(args.language)
    payload = {"format": f"cod-{args.language}-native-v1"}
    for width in (1920, 2560, 3840):
        for key, value in fit(args.recordings, width, args.language).items():
            payload[f"{width}_{key}"] = value
    with NamedTemporaryFile(dir=target.parent, suffix=".npz", delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        np.savez_compressed(pending, **payload)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
