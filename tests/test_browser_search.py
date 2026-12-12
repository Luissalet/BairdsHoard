from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from baird_hoard import agent_tools, browser_search as browser, keyboard
from baird_hoard.errors import BairdError
from .test_copilot_typing import service
from .test_copilot_unit import rig

TOOL = "copilot_browser_search"
WORDS = "capital de italia"


@pytest.fixture
def device(service, monkeypatch):
    calls = []

    def write(value, *, dispatch_guard):
        with dispatch_guard():
            calls.append(value)

    monkeypatch.setattr(keyboard, "keyboard_keys", write)
    monkeypatch.setattr(keyboard, "keyboard_request", write)
    service.engine = SimpleNamespace(require_picture=lambda: None)
    service.mouse_routines = SimpleNamespace(status=lambda: {"run": {"state": "idle"}})
    frame = np.full((720, 1280, 3), 235, np.uint8)
    cv2.rectangle(frame, (145, 39), (1100, 69), (10, 10, 10), 2)
    jpeg = cv2.imencode(".jpg", frame)[1].tobytes()
    service.library = SimpleNamespace(grab_jpeg=lambda *, max_side, fresh: (jpeg, 1280, 720))
    service.calls = calls
    service.frame = frame
    return service


def invoke(svc, **opts):
    return agent_tools.call_tool(svc, TOOL, {"query": WORDS, **opts})


@pytest.mark.parametrize("slot,submit", [(None, False), (2, True)])
def test_verified_draft_and_submission(device, monkeypatch, slot, submit):
    values = ([["New Tab"]] if slot else []) + [
        ["Nueva pestaña"], ["Nueva pestaña"], ["capital de"], ["Nueva pestaña"], [WORDS],
        ["resultados"], [WORDS],
    ]
    monkeypatch.setattr(browser._Search, "read", lambda *args: values.pop(0))
    out = invoke(device, taskbar_slot=slot, submit=submit)
    assert out["state"] == ("page_visible" if submit else "draft_ready"), out.get("interrupted")
    assert out["typed"] and out["submitted"] is submit
    assert out["_image"]["mime"] == "image/jpeg"
    assert device.calls == (["win+shift+2", "win+up"] if slot else ["win+up ctrl+t"]) + [WORDS] + (["enter"] if submit else [])


def test_wrong_or_missing_draft_does_not_send_enter(device, monkeypatch):
    monkeypatch.setattr(browser._Search, "read", lambda self, img, scale=2: ["New Tab"] if scale == 2 else [WORDS + "x"])
    monkeypatch.setattr(browser._Search, "wait", lambda self, check, seconds: check(self.capture()))
    out = invoke(device, submit=True)
    assert out["state"] == "draft_unverified" and out["submitted"] is False
    assert device.calls == ["win+up ctrl+t", WORDS]


def test_unrecognized_tab_stops_before_typing(device, monkeypatch):
    monkeypatch.setattr(browser._Search, "read", lambda *args: ["unrelated"])
    monkeypatch.setattr(browser._Search, "wait", lambda self, check, seconds: check(self.capture()))
    out = invoke(device, submit=True)
    assert out["state"] == "tab_unverified"
    assert device.calls == ["win+up ctrl+t"]


def test_rejects_nonempty_or_absent_focus_ring(device):
    frame = device.frame
    assert browser._bar(frame, maximized=True)
    cv2.putText(frame, "text", (220, 60), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 0, 0))
    assert not browser._bar(frame, maximized=True)
    assert not browser._bar(frame * 0, maximized=True)


def test_short_draft_is_not_empty_and_tab_title_must_match(device):
    frame = device.frame
    cv2.putText(frame, "x", (185, 60), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 0, 0))
    assert not browser._bar(frame, maximized=True)
    assert not browser._new_tab(["How to open a new tab in Chrome"])
    assert browser._new_tab(["NewTab"])
    assert browser._new_tab(["NuevaPestaña"])
    assert not browser._new_tab(["NewTable"])


def test_thin_rounded_focus_ring_after_jpeg_compression():
    image = pytest.importorskip("PIL.Image")
    draw = pytest.importorskip("PIL.ImageDraw")
    frame = image.new("RGB", (1920, 1080), "black")
    pen = draw.Draw(frame)
    pen.rectangle((96, 0, 1824, 1080), fill="white")
    pen.rectangle((96, 43, 1824, 96), fill="#faf6ff")
    pen.rounded_rectangle((271, 51, 1569, 91), radius=20, width=2, outline="#554567")

    def decode():
        jpg = cv2.imencode(".jpg", np.array(frame)[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])[1]
        return cv2.imdecode(jpg, cv2.IMREAD_COLOR)

    assert browser._bar(decode(), maximized=True)
    pen.text((330, 63), "x", fill="black")
    assert not browser._bar(decode(), maximized=True)


def test_lost_focus_never_submits_even_if_text_still_matches(device, monkeypatch):
    monkeypatch.setattr(browser._Search, "read", lambda self, img, scale=2: ["New Tab"] if scale == 2 else [WORDS])
    monkeypatch.setattr(browser._Search, "wait", lambda self, check, seconds: check(self.capture()))
    focused = device.library.grab_jpeg(max_side=4096, fresh=True)
    blank = cv2.imencode(".jpg", np.full_like(device.frame, 235))[1].tobytes()
    device.library.grab_jpeg = Mock(side_effect=[focused, (blank, 1280, 720)])
    out = invoke(device, submit=True)
    assert out["state"] == "draft_unverified" and out["submitted"] is False
    assert device.calls == ["win+up ctrl+t", WORDS]


def test_suggestions_require_a_blink_at_the_end_of_an_unchanged_draft(device, monkeypatch):
    run = browser._Search(device, browser.BrowserSearchArgs(query=WORDS), None)
    run.bounds = (271, 51, 1299, 41)
    run.dimensions = (1080, 1920, 3)
    monkeypatch.setattr(run, "read", lambda img, scale=2: ["New Tab"] if scale == 2 else [WORDS])
    draft = np.full(run.dimensions, 245, np.uint8)
    draft[65:77, 425:431] = 30
    blink = draft.copy()
    blink[61:81, 433:435] = 30
    run.observed = 1
    assert not run.draft(draft)
    assert not run.draft(draft)
    run.observed = 1.4
    assert run.draft(blink)
    draft[65:77, 404:410] = 30
    assert not run.draft(draft)


@pytest.mark.parametrize("bad", [{"query": "a\nb"}, {"query": "https://example.org"}, {"query": "a+b"},
                                 {"submit": "yes"}, {"taskbar_slot": 0}, {"taskbar_slot": True}, {"extra": True}])
def test_plain_words_and_explicit_boolean_only(device, bad):
    with pytest.raises(ValidationError):
        invoke(device, **bad)
    assert not device.calls


@pytest.mark.parametrize("case", ["web", "monitor", "stopped", "busy", "offline"])
def test_no_input_without_active_verified_target(device, case):
    if case == "monitor":
        device.sources.status = lambda: {"mode": "monitor"}
    elif case == "stopped":
        device.copilot.stop()
    elif case == "busy":
        device.mouse_routines.status = lambda: {"run": {"state": "running"}}
    elif case == "offline":
        device.engine.require_picture = Mock(side_effect=BairdError("no_signal", "no signal"))
    with pytest.raises(BairdError):
        agent_tools.call_tool(device, TOOL, {"query": WORDS}, caller="ui" if case == "web" else "agent")
    assert not device.calls


def test_changed_session_while_reading_does_not_send_enter(device, monkeypatch):
    def read(self, area, scale=2):
        if scale == 3:
            device.copilot.stop()
            return [WORDS]
        return ["New Tab"]

    monkeypatch.setattr(browser._Search, "read", read)
    out = invoke(device, submit=True)
    assert out["interrupted"] == "conflict" and "_image" not in out
    assert device.calls == ["win+up ctrl+t", WORDS]


def test_result_failure_does_not_lose_ack_or_repeat_input(device, monkeypatch):
    monkeypatch.setattr(browser._Search, "read", lambda self, img, scale=2: ["New Tab"] if scale == 2 else [WORDS])
    monkeypatch.setattr(browser._Search, "page", Mock(side_effect=BairdError("no_signal", "offline")))
    out = invoke(device, submit=True)
    assert out["submitted"] is True and out["interrupted"] == "no_signal"
    assert device.calls.count("enter") == 1


def test_other_thread_cannot_interleave_keys():
    refused = []

    def send():
        try:
            keyboard.keyboard_keys("enter")
        except BairdError as exc:
            refused.append(exc.code)

    with keyboard.input_sequence():
        worker = Thread(target=send)
        worker.start()
        worker.join(timeout=3)
    assert refused == ["busy"]
