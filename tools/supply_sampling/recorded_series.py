"""Extract the 70-state supply recordings and align transitions using only HUD pixels."""

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

from tools.supply_sampling.candidate import DEFAULT_OUTPUT
from tools.supply_sampling.sample import CONTEXT, WIDTHS, crop, save_png


BLOCKS = (
    "0/11 1/10 2/19 4/20 7/17 8/18 9/19 5/100 7/150 9/200",
    "11/14 12/15 13/15 16/23 17/23 18/23 19/23 20/23 21/23 22/23",
    "60/80 66/86 68/88 69/89 71/77 77/87 78/88 80/88 81/100 88/98",
    "97/100 98/100 99/100 100/101 101/110 109/111 110/119 111/117 118/128 119/129",
    "148/150 149/150 150/151 160/179 168/179 178/180 186/190 188/191 198/200 199/200",
)
REGRESSION = ("100/200", "106/160", "160/200", "200/200")
SEQUENCE = [value for block in BLOCKS for value in (*block.split(), *REGRESSION)]
SERIES = DEFAULT_OUTPUT / "series70"


def extract(path, width, target):
    cap = cv2.VideoCapture(str(path))
    try:
        w, h, fps, count = [cap.get(prop) for prop in (cv2.CAP_PROP_FRAME_WIDTH,
                            cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS, cv2.CAP_PROP_FRAME_COUNT)]
        if (w, h, fps) != (width, width * 9 // 16, 8):
            raise ValueError(f"Unexpected video properties: {path} {(w, h, fps)}")
        box = tuple(round(v * width / 1920) for v in CONTEXT)
        temp = target.with_suffix(".partial.npy")
        frames = np.lib.format.open_memmap(temp, mode="w+", dtype=np.uint8,
                                           shape=(int(count), box[3], box[2], 3))
        for i in range(len(frames)):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Truncated {path} at frame {i}")
            frames[i] = crop(frame, box)
        del frames
        temp.replace(target)
    finally:
        cap.release()


def transition_frames(frames, onset, period=41):
    # A fixed camera lets us measure changes in the text. Estimate all 70 starts
    # jointly, allowing timing jitter and an unconstrained video tail.
    previous = None
    changes = np.zeros(len(frames), np.float64)
    for i, frame in enumerate(frames):
        canonical = cv2.resize(frame, (122, 37), interpolation=cv2.INTER_AREA)
        low = canonical[6:34, 15:116].min(axis=2)
        mask = cv2.morphologyEx(low, cv2.MORPH_TOPHAT, np.ones((5, 5), np.uint8))
        if previous is not None:
            changes[i] = cv2.absdiff(mask, previous).sum()
        previous = mask
    strength = np.log1p(changes)
    scores = np.full(len(frames), -np.inf)
    first = slice(max(1, (onset-2)*8), (onset+3)*8)
    scores[first] = strength[first]
    steps = np.arange(round(period * 32/41), round(period * 50/41) + 1)
    parents = []
    for _ in SEQUENCE[1:]:
        trials = np.full((len(steps), len(scores)), -np.inf)
        for k, step in enumerate(steps):
            trials[k, step:] = scores[:-step] - 0.02 * abs(step-period)
        idx = trials.argmax(axis=0)
        parents.append(steps[idx])
        scores = trials.max(axis=0) + strength
    last = int(np.argmax(scores[:-12]))
    starts = [last]
    for parent in reversed(parents):
        starts.append(starts[-1] - int(parent[starts[-1]]))
    return starts[::-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", type=Path)
    parser.add_argument("--english", action="store_true", help="3-second English recordings")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    args.output = args.output or (SERIES.parent / "english70" if args.english else SERIES)
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    sheets = [np.zeros((14*48+25, 7*130, 3), np.uint8) for _ in BLOCKS]
    for col, (bg, width) in enumerate((b, w) for b in ("bright", "dark") for w in WIDTHS):
        onset = 2 if (bg, width) == ("bright", 3840) else 1
        video = f"Supply_{bg}_{width}@{onset}.mp4"
        period = 41
        if args.english:
            onset, period = 0, 24
            video = f"supply{bg.title()}{width}.mp4"
        array = args.output / f"{bg}_{width}.npy"
        extract(args.recordings / video, width, array)
        frames = np.load(array, mmap_mode="r")
        starts = transition_frames(frames, onset, period)
        for i, (start, value) in enumerate(zip(starts, SEQUENCE)):
            end = starts[i+1] if i+1 < len(starts) else min(len(frames), start+period)
            center = (start+end)//2
            rows.append(dict(video=video, background=bg, width=width, array=array.name,
                             state=i+1, expected=value, start=start, end=end, center=center))
            sheet = sheets[i//14]
            x, y = 125+col*130, 26+(i%14)*48
            cv2.putText(sheet, f"{i+1:02} {value}", (1, y+24), 0, .49, (220,220,220), 1)
            cv2.putText(sheet, f"{bg} {width}", (x, 18), 0, .46, (220,220,220), 1)
            sheet[y:y+37, x:x+122] = cv2.resize(frames[center], (122,37), interpolation=cv2.INTER_AREA)
        print(video, 'first/last start (seconds)', starts[0]/8, starts[-1]/8, flush=True)
    for i, sheet in enumerate(sheets):
        save_png(args.output / f"block_{i+1}.png", sheet)
    with (args.output / "states.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
