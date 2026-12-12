import base64
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from baird_hoard import agent_tools, keyboard, preview
from baird_hoard.errors import BairdError
from .test_copilot_typing import service
from .test_copilot_unit import rig
from .test_preview import library

BOX = dict(x=17, y=11, w=357, h=93)
MOVE = dict(action="move", x=.5, y=.25)
KEY = dict(action="keys", keys="ctrl+l")
TYPE = dict(action="text", text="sum += i * 2")


@pytest.fixture
def desktop(service, monkeypatch):
    s = service
    s.sources.status = lambda: {"mode": "hdmi", "monitor": None}
    s.engine = SimpleNamespace(require_picture=lambda: None, request=nullcontext, wait_for_picture=lambda: None,
                               uses_hdmi_helper=False)
    s.mouse_routines = SimpleNamespace(status=lambda: {"run": {"state": "idle"}})
    s.pixels = np.full((300, 610, 3), 24, np.uint8)
    for i, line in enumerate(["if (l != 1 && O == 0) {", "    a[i] += x.y; // :: <>", "}"]):
        cv2.putText(s.pixels, line, (25, 30 + 18*i), cv2.FONT_HERSHEY_SIMPLEX, .38, (70, 235, 190), 1)
    s.library = SimpleNamespace(native_picture=lambda **kw: preview.Picture(s.pixels.copy()), input_size=lambda: (610, 300))
    s.inputs = []

    def send(*args, dispatch_guard):
        with dispatch_guard():
            s.inputs.append(args)

    monkeypatch.setattr(keyboard, "keyboard_keys", send)
    monkeypatch.setattr(keyboard, "keyboard_request", send)
    monkeypatch.setattr(keyboard, "mouse_request", send)
    return s


def inspect(s, **kwargs):
    return agent_tools.call_tool(s, "copilot_inspect", kwargs)


def act(s, actions, **kwargs):
    return agent_tools.call_tool(s, "copilot_act", {"actions": actions, **kwargs})


def decode(out):
    assert out["_image"]["mime"] == "image/png"
    return cv2.imdecode(np.frombuffer(base64.b64decode(out["_image"]["data"]), np.uint8), 1)


def test_png_exact_code_odd_origin_changed_pixel_and_no_coordinate_side_effect(desktop):
    s = desktop
    first = inspect(s, region=BOX)
    assert first["region"] == [17, 11, 357, 93] and first["picture"] == [610, 300]
    assert np.array_equal(decode(first), s.pixels[11:104, 17:374])
    same = inspect(s, region=BOX, if_pixels=first["pixels"])
    assert same["same_image"] and "_image" not in same
    s.pixels[103, 373, 1] += 1
    second = inspect(s, region=BOX, if_pixels=first["pixels"])
    assert np.array_equal(decode(second), s.pixels[11:104, 17:374])
    assert not s.copilot._looks


def test_identical_background_at_other_coordinates_is_a_new_region(desktop):
    first = inspect(desktop, region=dict(BOX, y=160))
    assert "_image" in inspect(desktop, region=dict(BOX, y=161), if_pixels=first["pixels"])


def test_png_works_even_with_ocr_disabled(desktop):
    desktop.copilot.reader.works = False
    out = inspect(desktop, region=BOX, text=True)
    assert np.array_equal(decode(out), desktop.pixels[11:104, 17:374])
    assert out["text_error"]


def test_real_transport_and_external_decoder_both_give_full_frames(library, monkeypatch):
    frame = library.native_picture()
    assert frame.pixels.shape == (180, 320, 3)
    monkeypatch.setattr(preview, "decode", lambda *args: None)
    fallback = library.native_picture()
    assert np.mean(cv2.absdiff(frame.pixels, fallback.pixels)) < 6
    monkeypatch.setattr(library.buffer, "next_still", lambda **kwargs: (b"", 0))
    with pytest.raises(BairdError, match="No picture"):
        library.native_picture(fresh=True)


def test_compound_control_one_ack_per_action_and_native_feedback(desktop):
    s = desktop
    out = act(s, [MOVE, KEY, TYPE], wait_ms=0, region=BOX)
    assert s.inputs == [("move", .5, .25), ("ctrl+l",), ("sum += i * 2",)]
    assert out["completed"] == out["total"] == len(out["ack_ms"]) == 3
    assert np.array_equal(decode(out), s.pixels[11:104, 17:374])


@pytest.mark.parametrize("bad", [{"action": "keys", "keys": "ctrl+nonexistent"}, {"action": "move", "x": -1, "y": 2},
                                 {"action": "text", "text": "a\nb"}, {"action": "text", "text": "x"*241},
                                 {"action": "text", "text": "hello", "enter": True}])
def test_preflight_validates_entire_sequence(desktop, bad):
    with pytest.raises((BairdError, ValidationError)):
        act(desktop, [MOVE, bad])
    assert not desktop.inputs


def test_mismatched_image_and_invalid_region_block_input(desktop):
    signature = inspect(desktop, region=BOX)["pixels"]
    desktop.pixels[42, 42, 0] += 1
    with pytest.raises(BairdError):
        act(desktop, [MOVE], require_pixels=signature, region=BOX)
    with pytest.raises(BairdError):
        act(desktop, [MOVE], region=dict(BOX, x=1000))
    assert not desktop.inputs


def test_change_during_first_delay_blocks_dispatch(desktop, monkeypatch):
    signature = inspect(desktop, region=BOX)["pixels"]

    def change(_):
        desktop.pixels[42, 42, 0] += 1

    monkeypatch.setattr("baird_hoard.interaction.sleep", change)
    result = act(desktop, [dict(KEY, delay_ms=100), TYPE], require_pixels=signature, region=BOX)
    assert result["interrupted"] == "conflict" and not desktop.inputs


def test_preview_failure_preserves_completed_writes(desktop):
    desktop.library.native_picture = Mock(side_effect=[preview.Picture(desktop.pixels), BairdError("no_signal", "lost")])
    out = act(desktop, [KEY, TYPE])
    assert out["completed"] == 2 and out["interrupted"] == "no_signal" and "_image" not in out
    assert len(desktop.inputs) == 2


def test_user_stop_between_steps_blocks_remaining_input(desktop, monkeypatch):
    def send(keys, dispatch_guard):
        with dispatch_guard():
            desktop.inputs.append(keys)
        desktop.copilot.stop()

    monkeypatch.setattr(keyboard, "keyboard_keys", send)
    result = act(desktop, [KEY, TYPE])
    assert result["completed"] == 1 and result["interrupted"] == "conflict"
    assert desktop.inputs == ["ctrl+l"] and "_image" not in result


def test_unknown_delivery_is_never_replayed(desktop, monkeypatch):
    failure = Mock(side_effect=BairdError("failed", "lost"))
    monkeypatch.setattr(keyboard, "keyboard_request", failure)
    result = act(desktop, [KEY, TYPE, MOVE])
    assert result["unconfirmed"] == 2 and result["completed"] == 1 and failure.call_count == 1


def test_ui_bridge_cannot_inject_actions(desktop):
    with pytest.raises(BairdError):
        agent_tools.call_tool(desktop, "copilot_act", {"actions": [KEY]}, caller="ui")
    assert not desktop.inputs


def test_feedback_waits_for_change_and_keeps_final_pixels(desktop, monkeypatch):
    times = iter([1., 1., 1.15, 1.27])
    monkeypatch.setattr("baird_hoard.interaction.monotonic", lambda: next(times, 1.3))
    frames = [preview.Picture(desktop.pixels.copy()) for i in range(3)]
    frames[1].pixels[20, 20, 0] = 255
    frames[2].pixels[20, 20, 0] = 180
    desktop.library.native_picture = Mock(side_effect=frames)
    from baird_hoard.interaction import _feedback, ActArgs
    result, changed = _feedback(desktop, ActArgs(actions=[MOVE]), (frames[0], (610, 300, 0, 0, 610, 300)), nullcontext)
    assert changed and result[0].pixels[20, 20, 0] == 180
