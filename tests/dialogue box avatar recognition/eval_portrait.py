"""Evaluate all labelled stills and fail if any image is misclassified."""
from build_templates import read_image
from portrait_detector import ROOT, detect_frame


def main():
    errors = 0
    for group in ("pos", "neg"):
        scores = []
        for path in sorted((ROOT / group).rglob("*")):
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
                continue
            frame = read_image(path)
            result = detect_frame(frame)
            score = result["score"]
            scores.append(score)
            wrong = result["is_present"] != (group == "pos")
            errors += wrong
            print(path.relative_to(ROOT), frame.shape[1], result["race"],
                  f"{score:.5f}", result["status"], result["is_present"],
                  "ERROR" if wrong else "")
        print(group, len(scores), f"{min(scores):.5f}..{max(scores):.5f}")
    print("errors", errors)
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
