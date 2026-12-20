"""Generate reusable gradient templates from ref/."""
import cv2
import numpy as np

from portrait_detector import BOX, BUNDLE, PAD, RACES, ROOT, features, normalize


def read_image(path):
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Cannot decode {path}")
    return image


def ring_mask():
    x, y, r, b = BOX
    mask = np.zeros((b-y, r-x), np.uint8)
    # Exclude the entire portrait plus a guard for blur and Sobel support.
    top, bottom = 329-y, 656-y
    mask[:top] = 1
    mask[bottom:] = 2
    mask[top:bottom, :20-x] = 3
    mask[top:bottom, 238-x:] = 4
    return mask


def main():
    mask = ring_mask()
    templates = {}
    for stem, race in RACES.items():
        frame = normalize(read_image(ROOT / "ref" / f"{stem}.png"))
        target = features(frame)[PAD:-PAD, PAD:-PAD].copy()
        target[mask == 0] = 0
        templates[race] = target
    np.savez_compressed(BUNDLE, mask=mask, **templates)
    print(BUNDLE, mask.shape, list(templates))


if __name__ == "__main__":
    main()
