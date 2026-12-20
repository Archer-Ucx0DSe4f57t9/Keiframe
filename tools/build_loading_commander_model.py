"""从仓库根目录执行 python -m tools.build_loading_commander_model。"""

from pathlib import Path

import cv2
import numpy as np

from src.game_readers.commander_catalog import COMMANDERS
from src.game_readers.loading_commander_recognizer import (
    DS_SHAPE, FORMAT, MODEL_NAME, ROI, SCALE_DIV,
)
from src.utils.fileutil import get_project_root


def project(path):
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.shape != (1200, 1200, 4) or image.dtype != np.uint8:
        raise ValueError(f"Invalid portrait: {path}")
    projected = cv2.resize(image, (1237, 1237), interpolation=cv2.INTER_LINEAR)
    x, y = -377, 5
    x1, y1, x2, y2 = ROI
    crop = projected[y1 - y:y2 - y, x1 - x:x2 - x]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    opaque = cv2.erode(cv2.compare(crop[:, :, 3], 255, cv2.CMP_EQ), kernel)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGRA2GRAY)
    # 与运行时一致，左右各舍弃一个像素，使每格精确覆盖 4×4。
    size = DS_SHAPE[::-1]
    mask = (cv2.resize(opaque[:, 1:-1], size, interpolation=cv2.INTER_AREA) == 255).ravel()
    values = cv2.resize(gray[:, 1:-1], size, interpolation=cv2.INTER_AREA).ravel().astype(np.float64)
    if not mask.any() or values[mask].std() < 1:
        raise ValueError(f"Empty or flat template: {path}")
    values = (values - values[mask].mean()) * mask
    return (values / np.linalg.norm(values)).astype(np.float32), mask.astype(np.uint8)


def main():
    root = Path(get_project_root())
    source = root / "tests" / "LOADING" / "Ui_loading_coop_hero_Png"
    templates, masks = zip(*(project(source / item.portrait_filename) for item in COMMANDERS))
    target = root / "resources" / "templates" / "loading_commanders" / MODEL_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        target, format=FORMAT, commanders=[item.canonical_en for item in COMMANDERS],
        roi=ROI, scale_div=SCALE_DIV, ds_shape=DS_SHAPE, templates=templates,
        masks=masks, mask_counts=np.sum(masks, axis=1),
    )


if __name__ == "__main__":
    main()
