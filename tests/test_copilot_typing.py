from threading import RLock
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from baird_hoard import agent_tools
from baird_hoard.errors import BairdError


@pytest.fixture
def service():
    return SimpleNamespace(
        settings={"copilot": {"enabled": True}},
        sources=SimpleNamespace(lock=RLock(), status=lambda: {"mode": "hdmi"}),
        copilot=SimpleNamespace(status=lambda: {"session": "active"}),
    )


def test_agent_types_one_line(service, monkeypatch):
    seen = []

    def type_line(text):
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
    service.copilot.status = lambda: {"session": session}
    service.settings["copilot"]["enabled"] = enabled
    monkeypatch.setattr(agent_tools, "keyboard_request", lambda *args: pytest.fail("unexpected USB access"))
    with pytest.raises((BairdError, ValidationError)):
        agent_tools.call_tool(service, "copilot_type_text", {"text": text}, caller=caller)
