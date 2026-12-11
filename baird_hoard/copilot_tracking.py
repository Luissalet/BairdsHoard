"""Visual Copilot anchors, always matched against the original look, never the last hit."""

from __future__ import annotations

import cv2
import numpy as np

from .copilot_steps import _bad

WIDTH, HEIGHT = 640, 360
SCALES = (1.0, 0.8, 0.9, 1.1, 1.25)
MAX_AGE = 0.8


def reference(look: dict, rect: list[float]) -> np.ndarray:
    """Keep only the selected pixels. Zoomed looks represent part of the full picture."""
    x, y, w, h = rect
    iw, ih = look["size"]
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > iw or y + h > ih:
        raise _bad("The tracking rectangle must fit inside the look.")
    tw = round(w / iw * look["view"][2] * WIDTH)
    th = round(h / ih * look["view"][3] * HEIGHT)
    if min(tw, th) < 8:
        raise _bad("Select a larger area around the control, including its distinctive details.")
    image = cv2.imdecode(np.frombuffer(look["jpeg"], np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (ih, iw):
        raise _bad("The look could not be decoded. Look again.")
    patch = image[round(y):round(y+h), round(x):round(x+w)]
    if not patch.size:
        raise _bad("The tracking rectangle needs visible pixels.")
    target = cv2.resize(patch, (tw, th), interpolation=cv2.INTER_AREA)
    if cv2.cvtColor(target, cv2.COLOR_BGR2GRAY).std() < 12:
        raise _bad("The tracking rectangle lacks contrast. Include an icon or a label.")
    return target


def locate(frame: bytes, target: np.ndarray) -> tuple[str, list[float] | None]:
    """Suppress nearby peaks for the same object. Treat plausible alternatives as ambiguous."""
    image = np.frombuffer(frame, np.uint8).reshape(HEIGHT, WIDTH, 3)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    best = None
    for scale in SCALES:
        w, h = (round(n * scale) for n in target.shape[1::-1])
        if w > WIDTH or h > HEIGHT:
            continue
        template = cv2.resize(target, (w, h), interpolation=cv2.INTER_LINEAR)
        pattern = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(gray, pattern, cv2.TM_CCOEFF_NORMED)
        for _ in range(3):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .81:
                break
            scores[max(0, y-h//2):y+h//2+1, max(0, x-w//2):x+w//2+1] = -1
            patch = image[y:y+h, x:x+w]
            if cv2.absdiff(patch, template).mean() > 22:
                continue
            # A single changed glyph can still correlate very well across a whole button.
            delta = cv2.absdiff(gray[y:y+h, x:x+w], pattern)
            if cv2.blur(delta, (5, 5)).max() > 68:
                continue
            cx, cy = x + w/2, y + h/2
            if best and (abs(cx - best[1]) > w*.4 or abs(cy - best[2]) > h*.4):
                return "ambiguous", None
            if best is None or score > best[0]:
                best = (score, cx, cy, [x/WIDTH, y/HEIGHT, w/WIDTH, h/HEIGHT])
    if not best or best[0] < .90:
        return "missing", None
    return "following", best[3]
