"""Offline entry point using the production Chinese HUD reader."""
import argparse
from importlib import import_module
from pathlib import Path

import cv2
import numpy as np

runtime = import_module("src.map_handlers.Cradle of Death.reader")
MODEL = Path(__file__).with_name("countdown_zh.npz")
LABELS = runtime.LABELS
WARMUP_SECONDS = runtime.WARMUP_SECONDS
bright_ink = runtime.bright_ink
glyphs = runtime.glyphs
region = runtime.region


class CountdownReader(runtime.CountdownReader):
    def __init__(self, model_path=MODEL):
        super().__init__(model_path)


def main():
    parser = argparse.ArgumentParser(description="Read one post-startup SC2 client screenshot")
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    frame = cv2.imdecode(np.fromfile(args.image, dtype=np.uint8), cv2.IMREAD_COLOR)
    result = CountdownReader().read_frame(frame)
    print("unknown" if result is None else result)


if __name__ == "__main__":
    main()
