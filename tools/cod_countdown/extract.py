"""Stream native HUD panels directly from the annotated MP4 recordings."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .geometry import SIZES, panel_box


DEFAULT_RECORDINGS = Path(__file__).resolve().parents[3] / "sc2-capture-tool" / "recordings"
NAME = re.compile(r"CODtime(1920|2560|3840)_([PTZ])_@(\d+)@(\d+)@(\d+)")
SEQUENCE = (98, 124, 193, 265, 336, 407, 472, 489, 590, 141, 230, 284, 355,
            366, 488, 540, 600, 671, 742, 813, 884, 966, 1199, 1500,
            90, 188, 416, 427, 599, 601, 1200, 1799)


@dataclass(frozen=True)
class Clip:
    path: Path
    race: str
    appearance: int
    series: int
    tail: int
    width: int
    height: int
    frame_count: int

    def panels(self, indices=None):
        x, y, w, h = panel_box(self.width, self.height)
        filters = []
        if indices is None:
            indices = range(self.frame_count)
        else:
            indices = sorted(set(indices))
            if not indices or indices[0] < 0 or indices[-1] >= self.frame_count:
                raise ValueError(f"Sample frames outside recording: {self.path.name}")
            selection = "+".join(f"eq(n,{index})" for index in indices)
            filters.append(f"select='{selection}'")
        filters.append(f"crop={w}:{h}:{x}:{y}")
        command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.path),
                   "-map", "0:v:0", "-vf", ",".join(filters), "-fps_mode", "passthrough",
                   "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
        with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
            try:
                for index in indices:
                    raw = process.stdout.read(h * w * 3)
                    if len(raw) != h * w * 3:
                        raise ValueError(f"Incomplete frame {index}: {self.path.name}")
                    yield index, np.frombuffer(raw, np.uint8).reshape(h, w, 3)
                if process.stdout.read(1):
                    raise ValueError(f"Extra decoded frames: {self.path.name}")
                if process.wait() != 0:
                    raise subprocess.CalledProcessError(process.returncode, command)
            finally:
                if process.poll() is None:
                    process.kill()


def clips(recordings, width):
    paths = sorted(p for p in recordings.glob(f"CODtime{width}_*.mp4") if NAME.fullmatch(p.stem))
    if [NAME.fullmatch(p.stem)[2] for p in paths] != list("PTZ"):
        raise ValueError(f"Expected one P, T and Z recording at {width} in {recordings}")
    for path in paths:
        probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                         "-show_streams", "-of", "json", str(path)])
        stream = json.loads(probe)["streams"][0]
        w, h = stream["width"], stream["height"]
        if SIZES.get((w, h)) != width or stream["avg_frame_rate"] != "8/1":
            raise ValueError(f"Unexpected video size or sampling rate: {path.name}")
        _, race, appearance, series, tail = NAME.fullmatch(path.stem).groups()
        yield Clip(path, race, int(appearance), int(series), int(tail), w, h,
                   int(stream["nb_frames"]))


if __name__ == "__main__":
    # Retain the old extraction command as a direct MP4-to-model entry point.
    from .build_model import main

    main()
