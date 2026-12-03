from threading import RLock
from types import SimpleNamespace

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
