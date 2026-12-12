"""A bounded Windows browser action. Every write is tied to one active HDMI session."""
from __future__ import annotations

import base64
import logging
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from . import keyboard
from .errors import BairdError
from .preview import Picture


class BrowserSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=80, description="Plain search words separated by spaces. No URLs or commands.")
    submit: StrictBool = Field(False, description="Press Enter only after exact visual verification. Otherwise leave a draft.")
    taskbar_slot: int | None = Field(None, strict=True, ge=1, le=9, description=(
        "Known browser position on the Windows taskbar. Opens a new window. Omit only with the browser already focused."))

    @field_validator("query")
    @classmethod
    def words(cls, text):
        if not re.fullmatch(r"[a-zA-Z0-9áéíóúüñÁÉÍÓÚÜÑ]+(?: [a-zA-Z0-9áéíóúüñÁÉÍÓÚÜÑ]+)*", text):
            raise ValueError("Usa palabras separadas por espacios.")
        return text


@contextmanager
def input_target(svc):
    with svc.sources.lock, svc.copilot.input_session() as session:
        source = svc.sources.status()
        if source["mode"] != "hdmi":
            raise BairdError("source_mismatch", "Selecciona la fuente HDMI en Baird.", status=409)
        yield session, source.get("revision")


def _bar(pixels, *, maximized):
    """The long focus ring of an empty address bar. Reject a filled bar and ambiguous matches."""
    import cv2

    h, w = pixels.shape[:2]
    gray = cv2.cvtColor(pixels[:h // 6] if maximized else pixels, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 120)
    choices = []
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, width, height = cv2.boundingRect(c)
        if not (20 <= height <= h * .085 and width > max(w * (.46 if maximized else .18), height * 8)):
            continue
        if not height * .7 < y or (maximized and y > height * 2.2):
            continue
        if cv2.contourArea(c) < width * height * .8:
            continue
        # Ignore the search icon, insertion caret and the buttons at the far end.
        body = gray[y + height // 5:y + height * 4 // 5, x + int(height * 1.55):x + width - 3 * height]
        if body.size and body.std() < 7 and abs(body.astype("float32") - body.mean()).max() < 65:
            choices.append((x, y, width, height))
    if choices and all(abs(a[1] - choices[0][1]) < 6 for a in choices):
        return max(choices, key=lambda a: a[2])


def _new_tab(lines):
    return any(re.search(r"\b(new tab|nueva pestaña|pestaña nueva)\b", s, re.I) for s in lines)


def _line(text):
    return " ".join(text.split())


class _Search:
    def __init__(self, svc, args, target):
        self.svc, self.args, self.target = svc, args, target
        self.started = monotonic()
        self.frame = None
        self.observed = None
        self.out = {"state": "starting", "typed": False, "submitted": False, "timings_ms": {}}

    @contextmanager
    def guard(self):
        with input_target(self.svc) as current:
            if current != self.target:
                raise BairdError("conflict", "La sesión o la fuente ha cambiado.")
            self.svc.engine.require_picture()
            yield

    @contextmanager
    def dispatch(self):
        with self.guard():
            if monotonic() - self.started > 16 or (self.observed is not None and monotonic() - self.observed > 1.5):
                raise BairdError("conflict", "La comprobación visual ha caducado.")
            yield

    def mark(self, stage):
        self.out["state"] = stage
        self.out["timings_ms"][stage] = round(1000 * (monotonic() - self.started))

    def keys(self, keys):
        keyboard.keyboard_keys(keys, dispatch_guard=self.dispatch)

    def capture(self):
        import cv2
        import numpy as np

        with self.guard():
            pass
        now = monotonic()
        jpeg, _, _ = self.svc.library.grab_jpeg(max_side=4096, fresh=True)
        pixels = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if pixels is None:
            raise BairdError("no_signal", "No se pudo leer la imagen HDMI.")
        with self.guard():
            self.frame, self.observed = pixels, now
        return pixels

    def read(self, area, scale=2):
        cp = self.svc.copilot
        cp.work_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cp.work_dir) as folder:
            path = Path(folder) / "view.bmp"
            Picture(area).write_ocr(path, scale)
            lines = cp.reader.read(path, cp.settings["copilot"]["ocr_lang"])["lines"]
            return [_line(line[4]) for line in lines]

    def wait(self, check, seconds):
        deadline = monotonic() + seconds
        while monotonic() < deadline:
            value = check(self.capture())
            if value and monotonic() <= deadline and monotonic() - self.observed < 1:
                return value
        return None

    def tab(self, pixels, maximized=True):
        bar = _bar(pixels, maximized=maximized)
        if bar:
            x, y, width, height = bar
            titles = pixels[max(0, y - int(1.35 * height)):y, max(0, x - 5 * height):x + width]
            if _new_tab(self.read(titles)):
                return bar

    def draft(self, pixels):
        x, y, w, h = self.bounds
        if pixels.shape != self.dimensions:
            return False
        if not _new_tab(self.read(pixels[:y, :x + w])):
            return False
        # A suggestion row below the address field is never evidence of what was typed.
        field = pixels[y + 3:y + h - 3, x + int(h * 1.15):x + w - 3 * h]
        return self.read(field, 3) == [self.args.query]

    def page(self, pixels):
        x, y, w, h = self.bounds
        if pixels.shape != self.dimensions or _new_tab(self.read(pixels[:y, :x + w])):
            return False
        header = pixels[y + 2 * h:y + 7 * h, :x + w]
        return any(self.args.query.casefold() == line.casefold() for line in self.read(header))

    def run(self):
        if self.args.taskbar_slot:
            self.keys(f"win+shift+{self.args.taskbar_slot}")
            self.mark("window_requested")
            if not self.wait(lambda p: self.tab(p, maximized=False), 5):
                return self.finish("window_unverified")
            self.keys("win+up")
        else:
            self.keys("win+up ctrl+t")
        self.mark("tab_requested")
        self.bounds = self.wait(self.tab, 5)
        if not self.bounds:
            return self.finish("tab_unverified")
        self.dimensions = self.frame.shape
        self.mark("tab_verified")
        self.out["typed"] = None
        keyboard.keyboard_request(self.args.query, dispatch_guard=self.dispatch)
        self.out["typed"] = True
        self.mark("typed")
        if not self.wait(self.draft, 3):
            return self.finish("draft_unverified")
        self.mark("draft_verified")
        if not self.args.submit:
            return self.finish("draft_ready")
        self.out["submitted"] = None
        self.keys("enter")
        self.out["submitted"] = True
        self.mark("submitted")
        return self.finish("page_visible" if self.wait(self.page, 5) else "page_unverified")

    def finish(self, state):
        self.mark(state)
        if state.endswith("_unverified"):
            self.out["hint"] = "Inspect the picture. Do not retry input automatically."
        rendered = Picture(self.frame).jpeg(1024, 4)
        with self.guard():
            if rendered:
                self.out["_image"] = {"data": base64.b64encode(rendered[0]).decode("ascii"), "mime": "image/jpeg"}
            return self.out


def browser_search(svc, args):
    with keyboard.input_sequence():
        with input_target(svc) as target:
            svc.engine.require_picture()
        if not svc.copilot.reader.available():
            raise BairdError("unavailable", "Se necesita OCR local para verificar la búsqueda.")
        if svc.mouse_routines.status()["run"]["state"] in ("running", "stopping"):
            raise BairdError("busy", "Hay una macro en curso.")
        search = _Search(svc, args, target)
        try:
            return search.run()
        except Exception as exc:
            # Even when the board reply or final capture is lost, never invite a duplicate send.
            logging.getLogger(__name__).debug("Browser control interrupted", exc_info=True)
            search.out.pop("_image", None)
            return {**search.out, "interrupted": getattr(exc, "code", "failed"),
                    "hint": "Check the live screen before any further input. Never repeat an uncertain submission."}
