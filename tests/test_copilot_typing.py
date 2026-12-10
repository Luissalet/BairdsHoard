from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from baird_hoard import agent_tools
from baird_hoard.errors import BairdError
from baird_hoard.keyboard import PROTOCOL
from .test_copilot_unit import rig
from .test_keyboard import connect


@pytest.fixture
def service(rig):
    rig.show({"steps": [{"say": "Prueba", "until": "manual"}]})
    return SimpleNamespace(
        sources=SimpleNamespace(lock=RLock(), status=lambda: {"mode": "hdmi"}),
        copilot=rig,
    )


def test_agent_types_one_line(service, monkeypatch):
    seen = []

    def type_line(text, *, dispatch_guard):
        with dispatch_guard():
            seen.append(text)
        return {"sent": len(text)}

    monkeypatch.setattr(agent_tools, "keyboard_request", type_line)
    assert agent_tools.call_tool(service, "copilot_type_text", {"text": "¿Qué tal?"}) == {"sent": 9}
    assert seen == ["¿Qué tal?"]


@pytest.mark.parametrize("mode,session,enabled,caller,text", [
    ("hdmi", "active", True, "ui", "x"),
    ("monitor", "active", True, "agent", "x"),
    ("hdmi", "stopped", True, "agent", "x"),
    ("hdmi", "active", False, "agent", "x"),
    ("hdmi", "active", True, "agent", "a\nb"),
    ("hdmi", "active", True, "agent", "a\tb"),
    ("hdmi", "active", True, "agent", "x" * 241),
    ("hdmi", "active", True, "agent", ""),
])
def test_rejected_call_never_reaches_board(service, monkeypatch, mode, session, enabled, caller, text):
    service.sources.status = lambda: {"mode": mode}
    if session == "stopped":
        service.copilot.stop()
    service.copilot.settings["copilot"]["enabled"] = enabled
    monkeypatch.setattr(agent_tools, "keyboard_request", lambda *args: pytest.fail("unexpected USB access"))
    with pytest.raises((BairdError, ValidationError)):
        agent_tools.call_tool(service, "copilot_type_text", {"text": text}, caller=caller)


@pytest.mark.parametrize("restart", [False, True])
def test_stopping_during_usb_handshake_cancels_pending_line(service, monkeypatch, restart):
    device = connect(monkeypatch, [{"protocol": PROTOCOL, "paired": True, "enabled": True}])
    read_reply = device.read_until

    def stop_before_dispatch(*args):
        service.copilot.stop()
        if restart:
            service.copilot.show({"steps": [{"say": "Nueva sesión", "until": "manual"}]})
        return read_reply(*args)

    monkeypatch.setattr(device, "read_until", stop_before_dispatch)
    with pytest.raises(BairdError, match="sesión"):
        agent_tools.call_tool(service, "copilot_type_text", {"text": "Prueba"})
    assert device.requests == [{"op": "status"}]


FIELD = {"x": 40, "y": 50, "w": 160, "h": 30, "unit": "px"}


@pytest.mark.parametrize("outcome", ["image", "signal_lost", "session_stopped", "source_changed"])
def test_preview_preserves_keyboard_ack(service, monkeypatch, outcome):
    typed = []
    service.engine = SimpleNamespace(require_picture=lambda: None)

    def type_line(text, *, dispatch_guard):
        with dispatch_guard():
            typed.append(text)
        return {"sent": len(text)}

    def sample(region, max_side, *, fresh):
        assert typed == ["Hola"]
        assert region == FIELD and fresh
        if outcome == "signal_lost":
            raise BairdError("no_signal", "No frame")
        if outcome == "session_stopped":
            service.copilot.stop()
        if outcome == "source_changed":
            service.sources.status = lambda: {"mode": "hdmi", "revision": 2}
        return b"jpeg", 160, 30

    monkeypatch.setattr(agent_tools, "keyboard_request", type_line)
    service.library = SimpleNamespace(input_size=lambda: (640, 480), grab_jpeg=sample)
    result = agent_tools.call_tool(service, "copilot_type_text", {"text": "Hola", "preview_region": FIELD})
    assert result["sent"] == 4 and typed == ["Hola"]
    if outcome == "image":
        assert result["preview_size"] == [160, 30]
        assert result["_image"] == {"data": "anBlZw==", "mime": "image/jpeg"}
    else:
        assert result["preview_error"] in {"no_signal", "conflict"}
        assert "_image" not in result


def test_invalid_preview_rejected_before_typing(service, monkeypatch):
    service.library = SimpleNamespace(input_size=lambda: (640, 480))
    keyboard = Mock()
    monkeypatch.setattr(agent_tools, "keyboard_request", keyboard)
    with pytest.raises(BairdError, match="outside"):
        agent_tools.call_tool(service, "copilot_type_text", {"text": "Hola", "preview_region": {**FIELD, "x": 900}})
    keyboard.assert_not_called()


def test_agent_presses_a_shortcut_inside_the_session(service, monkeypatch):
    seen = []

    def press(keys, times, *, dispatch_guard):
        with dispatch_guard():
            seen.append((keys, times))
        return {"pressed": 2}

    monkeypatch.setattr(agent_tools, "keyboard_keys", press)
    assert agent_tools.call_tool(service, "copilot_press_keys", {"keys": "ctrl+k ctrl+s"}) == {"pressed": 2}
    assert seen == [("ctrl+k ctrl+s", 1)]


@pytest.mark.parametrize("arguments, caller", [({"keys": "ctrl+nope"}, "agent"), ({"keys": "ctrl+enter", "times": 41}, "agent"),
                                               ({"keys": "ctrl+enter"}, "ui")])
def test_refused_shortcut_never_reaches_the_board(service, monkeypatch, arguments, caller):
    monkeypatch.setattr(agent_tools, "keyboard_keys", lambda *a, **k: pytest.fail("The board was asked"))
    with pytest.raises((BairdError, ValidationError)):
        agent_tools.call_tool(service, "copilot_press_keys", arguments, caller=caller)


def test_shortcut_without_a_copilot_session_is_refused(service, monkeypatch):
    service.copilot.stop()
    monkeypatch.setattr(agent_tools, "keyboard_keys", lambda *a, **k: pytest.fail("The board was asked"))
    with pytest.raises(BairdError):
        agent_tools.call_tool(service, "copilot_press_keys", {"keys": "ctrl+enter"})
