"""The low-latency path must return the same live picture and respect capture permissions."""
import base64
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from baird_hoard import preview
from baird_hoard.config import DEFAULT_COPILOT
from baird_hoard.copilot import Copilot, changed, spread
from baird_hoard.errors import BairdError
from baird_hoard.media import Library
from baird_hoard.tsbuf import TsBuffer
from .conftest import FFMPEG


@pytest.fixture
def library(ts_bytes):
    buf = TsBuffer()
    buf.feed(ts_bytes)
    lib = Library.__new__(Library)
    lib.ffmpeg = FFMPEG
    lib.buffer = buf
    lib.engine = SimpleNamespace(
        request=nullcontext, wait_for_picture=lambda: None, local_source=lambda: None,
        require_local_policy=lambda _: None, media_publication=lambda _: nullcontext(),
        snapshot=lambda: {"input": {"width": 320, "height": 180}},
    )
    lib.capture_publication = lambda **kwargs: nullcontext()
    return lib


def pixels(jpeg):
    return cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)


def test_native_preview_matches_external_image_and_avoids_processes(library, monkeypatch):
    assert library.live_picture().frame is not None
    region = {"x": .25, "y": .25, "w": .5, "h": .5, "unit": "fraction"}
    with monkeypatch.context() as m:
        m.setattr(library, "_run", lambda *a, **k: pytest.fail("unexpected process"))
        fast, w, h = library.grab_jpeg(region)
        assert (w, h) == (160, 90)
        result = library.snapshot("png", region, model_max_side=128, save=False)
        assert not result["path"] and not result["name"]
        assert (result["width"], result["height"]) == (w, h)
        assert result["_image"]["mime"] == "image/jpeg"
        assert library.grab_jpeg(max_side=160)[1:] == (160, 90)
    monkeypatch.setattr(preview, "decode", lambda *_: None)
    fallback, fw, fh = library.grab_jpeg(region)
    assert (fw, fh) == (w, h)
    assert cv2.absdiff(pixels(fast), pixels(fallback)).mean() < 9


@pytest.mark.parametrize("fmt", ["yuv444p", "yuv420p"])
def test_ocr_and_jpeg_share_one_read_even_on_decoder_or_encoder_fallback(library, monkeypatch, tmp_path, fmt):
    def signal(color):
        data = subprocess.check_output([
            FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            f"color={color}:s=320x180:r=8:d=1,format={fmt}", "-c:v", "libx264",
            "-preset", "ultrafast", "-f", "mpegts", "pipe:1"])
        buf = TsBuffer()
        buf.feed(data)
        return buf.latest()

    red, blue = signal("red"), signal("blue")
    reads, ocr = [], []

    def latest():
        reads.append(1)
        return red if len(reads) == 1 else blue

    def read(path, lang):
        ocr.append(pixels(path.read_bytes()))
        return {"w": 640, "h": 360, "lines": []}

    assert (preview.decode(*red) is None) == (fmt == "yuv444p")
    monkeypatch.setattr(library.buffer, "latest", latest)
    monkeypatch.setattr(preview.Picture, "jpeg", lambda *args: None)
    cp = Copilot(engine=library.engine, library=library, settings={"copilot": dict(DEFAULT_COPILOT)},
                 reader=SimpleNamespace(read=read), ffmpeg=None, work_dir=tmp_path, background=False)
    out = cp.look(text=True)
    jpeg = pixels(base64.b64decode(out["_image"]["data"]))
    assert len(reads) == 1 and len(ocr) == 1
    assert jpeg[0, 0, 2] > 240 and ocr[0][0, 0, 2] > 240


def test_preview_does_not_read_old_picture_after_reset_or_fresh_timeout(library, monkeypatch):
    assert library.grab_jpeg()[1:] == (320, 180)
    monkeypatch.setattr(library.buffer, "next_still", lambda **kwargs: (b"", 0))
    with pytest.raises(BairdError) as error:
        library.grab_jpeg(fresh=True)
    assert error.value.code == "no_signal"
    library.buffer.reset()
    with pytest.raises(BairdError):
        library.grab_jpeg()
    assert preview.decode(b"invalid", 5) is None


def test_revocation_before_return_blocks_the_image(library):
    checks = []

    def authorize(_):
        if checks:
            raise BairdError("privacy_blocked", "Blocked")
        checks.append(True)

    library.engine.require_local_policy = authorize
    with pytest.raises(BairdError, match="Blocked"):
        library.grab_jpeg()


def test_motion_threshold_and_region_bounds_match_the_pixel_rule():
    a = bytes([0] * 24)
    b = bytearray(a)
    b[0], b[10], b[23] = 16, 17, 255
    assert spread(a, bytes(b), size=(6, 4)) == (2/24, [4/6, 1/4, 2/6, 3/4])
    assert changed(a, bytes(b), [.5, 0, .5, .5], (6, 4)) == 1/6
    assert changed(a, bytes(b)) == 2/24
