"""On-demand decoding of a complete live picture. No persistent stream or frame queue."""
from __future__ import annotations

import hashlib
import io
import logging
import threading
from pathlib import Path

log = logging.getLogger("baird.preview")


def warm_up():
    """Load native modules off the capture and MCP threads. Never open a device here."""
    def load():
        try:
            import cv2  # noqa: F401
            import av  # noqa: F401
        except (ImportError, OSError):
            log.debug("Native preview not available", exc_info=True)

    threading.Thread(target=load, name="baird-preview-imports", daemon=True).start()


class Picture:
    """One full-resolution frame shared by the JPEG and local OCR within a single call."""

    def __init__(self, pixels):
        self.pixels = pixels

    def digest(self):
        pixels = memoryview(self.pixels)
        return self.pixels.shape, hashlib.sha256(pixels if pixels.c_contiguous else pixels.tobytes()).digest()

    def crop(self, region):
        pixels = self.pixels
        if region:
            h, w = pixels.shape[:2]
            # Like FFmpeg's crop on a 4:2:0 source, align the crop to the chroma grid.
            fx, fy = (w, h) if region["unit"] == "fraction" else (1, 1)
            cw, ch = round(region["w"] * fx) & ~1, round(region["h"] * fy) & ~1
            x = min(round(region["x"] * fx), w - cw) & ~1
            y = min(round(region["y"] * fy), h - ch) & ~1
            if min(x, y) < 0 or min(cw, ch) < 2:
                return None
            return Picture(pixels[y:y + ch, x:x + cw])
        return self

    def jpeg(self, side, quality):
        import cv2

        try:
            return self._encode(side, quality)
        except cv2.error:
            log.debug("Using the external JPEG encoder", exc_info=True)
            return None

    def _encode(self, side, quality):
        import cv2

        pixels = self.pixels
        h, w = pixels.shape[:2]
        if max(h, w) > side:
            scale = side / max(h, w)
            w, h = max(1, int(w * scale + .5)), max(1, int(h * scale + .5))
            pixels = cv2.resize(pixels, (w, h), interpolation=cv2.INTER_AREA)
        ok, data = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, max(1, min(100, 100 - 2 * quality))])
        return (data.tobytes(), w, h) if ok else None

    def write_ocr(self, path: Path, scale: float):
        import cv2

        pixels = self.pixels
        if scale != 1:
            pixels = cv2.resize(pixels, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)
        ok, data = cv2.imencode(".bmp", pixels)
        if not ok:
            raise OSError("Could not encode the OCR picture.")
        path.write_bytes(memoryview(data))


class Still:
    """Keep the same transport bytes for both encoders until a single look finishes."""

    def __init__(self, data: bytes, frames: int):
        self.data, self.frames = data, frames
        self.frame = decode(data, frames)
        # If the CLI has to use frame zero, the OCR must follow that choice too.
        self.index = max(0, frames - 2) if self.frame is not None else None


def snapshot_png(path: Path) -> Picture | None:
    """Only for the app's freshly encoded PNG, before publishing it in the library."""
    import cv2
    import numpy as np

    try:
        pixels = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        return Picture(pixels) if pixels is not None else None
    except (cv2.error, OSError):
        return None


def decode(data: bytes, frames: int) -> Picture | None:
    """Match the CLI's penultimate frame. The final transport packet can still be in flight."""
    if frames < 2:
        return None
    try:
        import av
        import cv2  # noqa: F401 - required for both preview outputs
    except (ImportError, OSError):
        return None
    try:
        with av.open(io.BytesIO(data), format="mpegts", options={"probesize": "65536", "analyzeduration": "100000"}) as source:
            video = source.streams.video[0]
            video.thread_count = 2
            video.thread_type = "SLICE"
            for index, frame in enumerate(source.decode(video)):
                if index == frames - 2:
                    if frame.is_corrupt or frame.format.name not in ("yuv420p", "yuvj420p"):
                        return None
                    return Picture(frame.to_ndarray(format="bgr24"))
    except (av.error.FFmpegError, OSError, ValueError, IndexError, RuntimeError):
        log.debug("Using the external decoder for this picture", exc_info=True)
    return None
