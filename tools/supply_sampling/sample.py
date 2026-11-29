"""Extract labeled crops from the six Chinese supply recordings."""

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

from src.game_readers.supply_centroid import CONTEXT, WIDTHS

EXPECTED = ("123/145", "145/167", "167/189", "189/190", "90/123",
            "0/10", "7/200", "88/99", "200/200")
# Centers in video seconds, chosen from a visual timeline of the supplied recordings.
# The @ filename suffix is only an approximate onset, not the sampling clock.
CENTERS = (5, 10, 15, 20, 25, 30.5, 35.5, 40.5, 46)
SOURCES = (("Dark", "1"), ("White", "2s"))
ARCHIVED_TEMPLATE_ROOT = str(Path(__file__).resolve().parents[2] / "archived" / "resources"
                             / "templates" / "white_supply")


def crop(image, box):
    x, y, w, h = box
    return image[y:y + h, x:x + w]


def save_png(path, pixels):
    ok, data = cv2.imencode(".png", pixels)
    if not ok:
        raise RuntimeError(f"PNG encode failed: {path}")
    path.write_bytes(data.tobytes())


def classify_reading(raw, expected):
    if not raw:
        return "reject"
    return "correct" if raw == expected else "wrong"


def audit_clip(path, width, folder, reader):
    folder.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(path))
    try:
        shape = tuple(int(capture.get(prop)) for prop in
                      (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
        fps = capture.get(cv2.CAP_PROP_FPS)
        if shape != (width, width * 9 // 16) or fps <= 0:
            raise ValueError(f"Invalid video or unexpected dimensions: {path} {shape} {fps}")
        native_box = tuple(round(v * width / 1920) for v in CONTEXT)
        targets = {round((center + delta) * fps): (idx, delta)
                   for idx, center in enumerate(CENTERS) for delta in (-0.5, 0, 0.5)}
        rows, tiles = [], {}
        for frame_number in range(max(targets) + 1):
            if not capture.grab():
                raise ValueError(f"Video ended before frame {frame_number}: {path}")
            if frame_number not in targets:
                continue
            ok, native = capture.retrieve()
            if not ok:
                raise ValueError(f"Could not decode {path} at frame {frame_number}")
            idx, delta = targets[frame_number]
            frame = cv2.resize(native, (1920, 1080), interpolation=cv2.INTER_AREA) if width != 1920 else native
            context = crop(frame, CONTEXT)
            tiles[idx, delta] = context.copy()
            if delta:
                continue
            prefix = f"{idx + 1:02d}"
            save_png(folder / f"{prefix}_native.png", crop(native, native_box))
            save_png(folder / f"{prefix}_context.png", context)
            rows.append(dict(video=path.name, width=width, id=prefix, frame=frame_number,
                             fps=fps, seconds=frame_number / fps, expected=EXPECTED[idx],
                             native_box=" ".join(map(str, native_box)),
                             context_png=f"{folder.name}/{prefix}_context.png"))
            if reader is not None:
                roi = reader.get_base_roi("cn")
                result = reader.recognize_legacy(frame, lang="cn", scale_factor=1, save_debug=False)
                raw = result["raw"] if result else ""
                rows[-1].update(actual=raw, outcome=classify_reading(raw, EXPECTED[idx]),
                                score=result["score"] if result else "", roi=" ".join(map(str, roi)))
                save_png(folder / f"{prefix}_mask.png", reader.make_white_text_mask(crop(frame, roi)))
        return rows, tiles
    finally:
        capture.release()


def contact_sheet(columns, delta):
    cell_w, cell_h = 250, 96
    sheet = np.zeros((36 + cell_h * len(EXPECTED), cell_w * len(columns), 3), np.uint8)
    for col, (name, rows, tiles) in enumerate(columns):
        x = col * cell_w
        cv2.putText(sheet, name, (x + 4, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
        for idx, row in enumerate(rows):
            y = 36 + idx * cell_h
            tile = cv2.resize(tiles[idx, delta], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
            h, w = tile.shape[:2]
            sheet[y:y + h, x:x + w] = tile
            label = f"{row['id']}  {row['seconds'] + delta:g}s  GT {row['expected']}"
            cv2.putText(sheet, label, (x + 4, y + h + 16), cv2.FONT_HERSHEY_SIMPLEX,
                        0.45, (215, 215, 215), 1)
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--baseline", action="store_true", help="also run the historical recognizer")
    args = parser.parse_args()
    if args.output is None:
        args.output = Path(__file__).with_name("output")
        if not args.baseline:
            args.output /= "capture"
    clips = [(args.recordings / f"supply{bg}_{width}@{offset}.mp4", width, f"{bg}_{width}")
             for bg, offset in SOURCES for width in WIDTHS]
    for path, _, _ in clips:
        if not path.is_file():
            parser.error(f"Missing recording: {path}")
    reader = None
    if args.baseline:
        from src.game_readers.white_supply_recognizer import WhiteSupplyRecognizer
        reader = WhiteSupplyRecognizer(template_root=ARCHIVED_TEMPLATE_ROOT, debug=False)
    columns = []
    for path, width, name in clips:
        rows, tiles = audit_clip(path, width, args.output / name, reader)
        columns.append((name, rows, tiles))
        print(f"{name}: {len(rows)} labeled crops", flush=True)
    with (args.output / "samples.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns[0][1][0].keys())
        writer.writeheader()
        for _, rows, _ in columns:
            writer.writerows(rows)
    for delta, name in ((-0.5, "before"), (0, "centers"), (0.5, "after")):
        save_png(args.output / f"{name}.png", contact_sheet(columns, delta))


if __name__ == "__main__":
    main()
