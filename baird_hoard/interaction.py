"""Short HDMI input bursts and native-resolution feedback for text, code and small controls."""
from __future__ import annotations

import base64
import hashlib
from contextlib import contextmanager
from time import monotonic, sleep
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from . import keyboard
from .agent_sources import SourceBoundArgs
from .errors import BairdError
from .preview import Picture
from .region import parse_region


class RegionArg(BaseModel):
    x: float = Field(..., ge=0, description="Left edge.")
    y: float = Field(..., ge=0, description="Top edge.")
    w: float = Field(..., gt=0, description="Width.")
    h: float = Field(..., gt=0, description="Height.")
    unit: Literal["px", "fraction"] = Field("px", description="px = pixels of the input picture (capture_status gives its size); fraction = 0..1 of the width/height.")


class InspectArgs(SourceBoundArgs):
    region: RegionArg | None = Field(None, description="Full input coordinates, independent of the last zoom.")
    text: StrictBool = Field(False, description="Include OCR and line bounds. Check punctuation on the PNG.")
    if_pixels: str = Field("", max_length=64, description="Skip the PNG only if the previous pixel signature matches.")


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delay_ms: int = Field(0, strict=True, ge=0, le=1500, description="Wait before this step.")


class _Mouse(_Step):
    action: Literal["move", "click"]
    x: float = Field(ge=0, le=1, strict=True, description="Desktop fraction, excluding black borders.")
    y: float = Field(ge=0, le=1, strict=True, description="Desktop fraction, excluding black borders.")


class _Keys(_Step):
    action: Literal["keys"]
    keys: str = Field(min_length=1, max_length=400)

    @field_validator("keys")
    @classmethod
    def validate_keys(cls, value):
        keyboard.parse_keys(value)
        return value


class _Type(_Step):
    action: Literal["text"]
    text: str = Field(min_length=1, max_length=240)

    @field_validator("text")
    @classmethod
    def printable(cls, value):
        if not value.isprintable():
            raise ValueError("Use one printable line.")
        return value


class ActArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actions: list[_Mouse | _Keys | _Type] = Field(min_length=1, max_length=8)
    region: RegionArg | None = Field(None, description="Area to observe in full input pixels. Defaults to the full frame.")
    text: StrictBool = False
    wait_ms: int = Field(800, strict=True, ge=0, le=3000, description="Time to look for visible change after input. Zero takes the next frame.")
    require_pixels: str = Field("", max_length=64, description="Abort before input if the inspected region no longer matches.")

    @model_validator(mode="after")
    def short_burst(self):
        if sum(len(a.text) for a in self.actions if isinstance(a, _Type)) > 240:
            raise ValueError("At most 240 characters per burst.")
        if sum(len(keyboard.parse_keys(a.keys)) for a in self.actions if isinstance(a, _Keys)) > 40:
            raise ValueError("At most 40 key combinations per burst.")
        return self


def _sample(svc, region, *, fresh=False):
    """Crop after conversion to RGB. Preserve odd coordinates, punctuation and single-pixel strokes."""
    picture = svc.library.native_picture(fresh=fresh)
    h, w = picture.pixels.shape[:2]
    box = parse_region(region.model_dump(), (w, h)) if region else None
    if box:
        fx, fy = (w, h) if box["unit"] == "fraction" else (1, 1)
        x, y = round(box["x"] * fx), round(box["y"] * fy)
        width, height = min(w - x, round(box["w"] * fx)), min(h - y, round(box["h"] * fy))
        if min(width, height) < 1:
            raise BairdError("invalid", "The requested area is empty.")
        picture = Picture(picture.pixels[y:y + height, x:x + width].copy())
    else:
        x, y, width, height = 0, 0, w, h
    return picture, (w, h, x, y, width, height)


def _signature(sample):
    picture, box = sample
    return hashlib.sha256(repr(box).encode() + picture.digest()[1]).hexdigest()


def _render(svc, sample, text, previous=""):
    import cv2

    picture, (w, h, x, y, width, height) = sample
    signature = _signature(sample)
    out = {"picture": [w, h], "region": [x, y, width, height], "pixels": signature}
    if previous == signature:
        out["same_image"] = True
    else:
        ok, data = cv2.imencode(".png", picture.pixels, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            raise BairdError("failed", "Could not encode the native preview.")
        out["_image"] = {"data": base64.b64encode(data).decode("ascii"), "mime": "image/png"}
    if text:
        # Use the same decoded frame for both outputs. A failed OCR never suppresses the PNG.
        lines = svc.copilot._read_text(picture=picture)
        if lines is None:
            out["text_error"] = svc.copilot.text_error or "OCR unavailable"
        else:
            out["lines"] = [line[:5] for line in lines["lines"]]
    return out


def inspect_screen(svc, args):
    svc.copilot._require_enabled()
    with svc.engine.request():
        svc.engine.wait_for_picture()
        return _render(svc, _sample(svc, args.region), args.text, args.if_pixels)


def _send(step, guard):
    if isinstance(step, _Mouse):
        keyboard.mouse_request(step.action, step.x, step.y, dispatch_guard=guard)
    elif isinstance(step, _Keys):
        keyboard.keyboard_keys(step.keys, dispatch_guard=guard)
    else:
        keyboard.keyboard_request(step.text, dispatch_guard=guard)


def _feedback(svc, args, before, guard):
    import cv2

    deadline = monotonic() + args.wait_ms / 1000
    changed_at = None
    while True:
        with guard():
            pass
        sample = _sample(svc, args.region, fresh=True)
        if sample[1] != before[1]:
            raise BairdError("conflict", "The input dimensions changed.")
        if not args.wait_ms:
            return sample, None
        # A visual cue, not proof of success. Never discard even a one-pixel difference in the PNG.
        delta = cv2.absdiff(before[0].pixels, sample[0].pixels)
        now = monotonic()
        if changed_at is None and cv2.norm(delta, cv2.NORM_INF) >= 48:
            changed_at = now
        if now >= deadline or (changed_at is not None and now - changed_at >= .10):
            return sample, changed_at is not None


def act(svc, args):
    with keyboard.input_sequence(), svc.engine.request():
        with keyboard.input_target(svc) as target:
            svc.engine.require_picture()
        if svc.mouse_routines.status()["run"]["state"] in ("running", "stopping"):
            raise BairdError("busy", "Hay una macro en curso.")
        before = _sample(svc, args.region)
        if args.require_pixels and _signature(before) != args.require_pixels:
            raise BairdError("conflict", "The inspected pixels changed. Check the screen again.")
        started = monotonic()

        @contextmanager
        def guard():
            with keyboard.input_target(svc) as current:
                if target != current or svc.library.input_size() != before[1][:2]:
                    raise BairdError("conflict", "The HDMI source, size or session changed.")
                svc.engine.require_picture()
                if monotonic() - started > 20:
                    raise BairdError("conflict", "Input sequence expired.")
                yield

        out = {"completed": 0, "total": len(args.actions), "ack_ms": []}

        @contextmanager
        def dispatch():
            # The first board may have taken seconds to reconnect. Revalidate after that wait,
            # outside the source/session locks so that stopping the session stays responsive.
            if not out["completed"] and args.require_pixels:
                if _signature(_sample(svc, args.region)) != args.require_pixels:
                    raise BairdError("conflict", "The inspected pixels changed before dispatch.")
            with guard():
                yield

        try:
            for index, step in enumerate(args.actions, 1):
                if step.delay_ms:
                    sleep(step.delay_ms / 1000)
                with guard():
                    pass
                out["unconfirmed"] = index
                _send(step, dispatch)
                del out["unconfirmed"]
                out["completed"] = index
                out["ack_ms"].append(round(1000 * (monotonic() - started)))
            sample, changed = _feedback(svc, args, before, guard)
            rendered = _render(svc, sample, args.text)
            with guard():
                return {**out, **rendered, "change_seen": changed,
                        "elapsed_ms": round(1000 * (monotonic() - started))}
        except Exception as exc:
            # Even a failed preview must preserve the board acknowledgements.
            return {**out, "interrupted": getattr(exc, "code", "failed"),
                    "hint": "Inspect the screen before continuing. Never replay a partial or uncertain sequence."}
