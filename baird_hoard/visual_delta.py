"""Local changes between two views in the same pixel space."""
from unicodedata import normalize
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .errors import BairdError


def compare_frames(before: bytes, after: bytes, highlight: bool) -> tuple[dict, bytes]:
    old, new = [cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) for data in (before, after)]
    if old is None or new is None or old.shape != new.shape:
        raise BairdError("conflict", "La vista ha cambiado de tamaño. Fija otra referencia.")
    # Blur single-pixel compression noise, but keep changes in colour as well as brightness.
    diff = cv2.absdiff(cv2.GaussianBlur(old, (3, 3), 0), cv2.GaussianBlur(new, (3, 3), 0))
    mask = (diff.max(axis=2) > 24).astype(np.uint8)
    height, width = mask.shape
    grouped = cv2.dilate(mask, np.ones((9, 15), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(grouped)
    counts = np.bincount(labels[mask > 0], minlength=len(stats))
    boxes = []
    for i, (x, y, w, h, _) in enumerate(stats[1:].tolist(), 1):
        if counts[i] >= 12:
            boxes.append({"box": [x, y, w, h], "pixels": int(counts[i])})
    boxes.sort(key=lambda box: -box["pixels"])
    ratio = sum(b["pixels"] for b in boxes) / (height * width)
    out = {"changed": bool(boxes), "percent": round(100 * ratio, 3), "count": len(boxes),
           "regions": boxes[:12], "space": [width, height]}
    if highlight and boxes:
        for region in out["regions"]:
            x, y, w, h = region["box"]
            cv2.rectangle(new, (x, y), (x + w - 1, y + h - 1), (0, 175, 255), 2)
        after = cv2.imencode(".jpg", new, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    return out, after


def compare_text(reader, lang, folder, before, after, expected):
    """Read the actual pair being compared, even if the live screen has moved on."""
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        def lines(name, data):
            path = Path(temp) / name
            path.write_bytes(data)
            return [row[4] for row in reader.read(path, lang)["lines"] if row[4].strip()]

        old, new = lines("before.jpg", before), lines("after.jpg", after)
    result = {"appeared": list((Counter(new) - Counter(old)).elements()),
              "disappeared": list((Counter(old) - Counter(new)).elements())}
    if expected:
        def folded(line):
            return " ".join(normalize("NFKC", line).casefold().split())

        result["expected"] = expected
        result["visible"] = any(folded(expected) == folded(line) for line in new)
        result["was_visible"] = any(folded(expected) == folded(line) for line in old)
    return result
