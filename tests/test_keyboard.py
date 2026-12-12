import json
from types import SimpleNamespace

import pytest
import serial
from serial.tools import list_ports

from baird_hoard.errors import BairdError
from baird_hoard import keyboard as link
from baird_hoard.keyboard import (BOARD, MOUSE_PROTOCOL, PROTOCOL, input_status, keyboard_request, mouse_request,
                                  restart_input, set_input_enabled)


class Device:
    """A board that answers from a script. `echo` makes it return the request id, as firmware 2 does."""

    def __init__(self, replies, echo=False):
        self.replies = iter(replies)
        self.requests = []
        self.echo = echo
        self.last_id = None
        self.flushed = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def reset_input_buffer(self):
        self.flushed += 1

    def write(self, payload):
        request = json.loads(payload)
        self.last_id = request.pop("id")
        self.requests.append(request)

    def read_until(self, terminator, size):
        reply = next(self.replies)
        if reply is None:
            return b""
        if self.echo and "id" not in reply:
            reply = {**reply, "id": self.last_id}
        return json.dumps(reply).encode() + terminator


@pytest.fixture(autouse=True)
def fresh_link(monkeypatch):
    """No memory of earlier boards, and no waiting for a link unless a test asks for it."""
    monkeypatch.setattr(link, "_seen", {})
    monkeypatch.setattr(link, "LINK_WAIT_S", 0)
    monkeypatch.setattr(link, "sleep", lambda seconds: None)
    monkeypatch.setattr(link, "_usb_failures", lambda: 0)
    monkeypatch.setattr(link, "_blocked", {})
    monkeypatch.setattr(link, "_healed", {})
    monkeypatch.setattr(link, "_port_roles", {})
    monkeypatch.setattr(link, "_quiet", {"until": 0.0})
    monkeypatch.setattr(link, "_drive_cache", {"at": None, "found": {}, "thread": None})
    monkeypatch.setattr(link, "_drives", lambda: {})


def connect(monkeypatch, replies):
    port = SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device="COM99")
    device = Device(replies)
    monkeypatch.setattr(list_ports, "comports", lambda: [port])
    monkeypatch.setattr(serial, "Serial", lambda *args, **kwargs: device)
    return device


@pytest.fixture
def reusable_board(monkeypatch):
    from unittest.mock import Mock
    from threading import Event

    status = {"protocol": PROTOCOL, "paired": True, "enabled": True}
    closed = Event()

    class Port(Device):
        is_open = True
        timeout = 1.5

        def __exit__(self, *exc):
            self.is_open = False
            closed.set()

    ports = [SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device="COM99", hwid="sample")]
    instance = Port([status, {"sent": 1}, status, {"sent": 1}])
    factory = Mock(return_value=instance)
    monkeypatch.setattr(serial, "Serial", factory)
    monkeypatch.setattr(list_ports, "comports", lambda: ports)
    try:
        yield instance, factory, ports, closed
    finally:
        link.close_ports()


def test_burst_reuses_open_port_but_probes_again(reusable_board, monkeypatch):
    device, factory, ports, closed = reusable_board
    settling = []
    monkeypatch.setattr(link, "sleep", settling.append)
    keyboard_request("a")
    keyboard_request("b")
    assert settling == [.06] and factory.call_count == 1
    assert [r["op"] for r in device.requests] == ["status", "text", "status", "text"]
    link.close_ports()
    assert closed.is_set()


def test_port_cache_observes_disabled_device_before_next_input(reusable_board):
    device, factory, _, closed = reusable_board
    keyboard_request("a")
    device.replies = iter([{"protocol": PROTOCOL, "paired": True, "enabled": False}])
    with pytest.raises(BairdError, match="desactivado"):
        keyboard_request("b")
    assert factory.call_count == 1 and device.requests[-1]["op"] == "status"
    assert device.timeout == 1.5 and closed.is_set()


def test_port_cache_dropped_on_disconnection(reusable_board):
    device, factory, ports, closed = reusable_board
    keyboard_request("a")
    ports.clear()
    with pytest.raises(BairdError):
        keyboard_request("b")
    assert closed.is_set() and len(device.requests) == 2


def test_port_cache_expires_without_a_followup(reusable_board, monkeypatch):
    monkeypatch.setattr(link, "PORT_IDLE_S", .03)
    device, _, _, closed = reusable_board
    keyboard_request("a")
    assert closed.wait(2)
    assert not device.is_open


def test_expired_port_answer_does_not_repeat_input(reusable_board):
    device, factory, _, closed = reusable_board
    keyboard_request("a")
    device.replies = iter([{"protocol": PROTOCOL, "paired": True}, None])
    with pytest.raises(BairdError):
        keyboard_request("b")
    assert factory.call_count == 1 and closed.is_set() and len(device.requests) == 4


def test_send_only_to_paired_bridge(monkeypatch):
    for status in [{"protocol": "other"}, {"protocol": PROTOCOL, "paired": False}]:
        device = connect(monkeypatch, [status])
        with pytest.raises(BairdError):
            keyboard_request("ñ")
        assert device.requests == [{"op": "status"}]


def test_unicode_send_and_interrupted_reply(monkeypatch):
    status = {"protocol": PROTOCOL, "paired": True}
    device = connect(monkeypatch, [status, {"sent": 3}])
    assert keyboard_request("ñá€") == {"sent": 3}
    assert device.requests[1]["text"] == "ñá€"
    device = connect(monkeypatch, [status, {"error": "interrupted", "sent": 1}])
    with pytest.raises(BairdError):
        keyboard_request("dos")
    assert len(device.requests) == 2


def test_usb_disconnected(monkeypatch):
    monkeypatch.setattr(list_ports, "comports", lambda: [])
    assert keyboard_request() == {"usb": False, "paired": False}
    with pytest.raises(BairdError):
        keyboard_request("hola")


def test_two_roles_share_usb_profile(monkeypatch):
    keyboard = Device([{"protocol": PROTOCOL, "paired": True}])
    mouse = Device([{"protocol": MOUSE_PROTOCOL, "paired": True}, {"action": "click", "x": 32767, "y": 0}])
    devices = {"COM9": keyboard, "COM6": mouse}
    settling = []
    monkeypatch.setattr(link, "sleep", settling.append)
    ports = [SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device=name) for name in devices]
    monkeypatch.setattr(list_ports, "comports", lambda: ports)
    monkeypatch.setattr(serial, "Serial", lambda device, *args, **kwargs: devices[device])
    assert mouse_request("click", 1, 0)["action"] == "click"
    assert keyboard.requests == [{"op": "status"}]
    assert settling == [0.06]
    assert mouse.requests[-1] == {"op": "click", "protocol": MOUSE_PROTOCOL, "x": 32767, "y": 0}


def test_switch_works_without_bluetooth_and_requires_ack(monkeypatch):
    status = {"protocol": PROTOCOL, "paired": False, "enabled": True}
    device = connect(monkeypatch, [status, {**status, "enabled": False}])
    assert set_input_enabled("keyboard", False)["enabled"] is False
    assert device.requests[-1] == {"op": "set_enabled", "enabled": False, "protocol": PROTOCOL}
    connect(monkeypatch, [status, status])
    with pytest.raises(BairdError):
        set_input_enabled("keyboard", False)


def test_disabled_bridge_refuses_input_even_if_disconnect_is_pending(monkeypatch):
    device = connect(monkeypatch, [{"protocol": MOUSE_PROTOCOL, "paired": True, "enabled": False}])
    with pytest.raises(BairdError):
        mouse_request("click", .5, .5)
    assert device.requests == [{"op": "status"}]


def test_legacy_firmware_switch_is_unavailable(monkeypatch):
    device = connect(monkeypatch, [{"protocol": PROTOCOL, "paired": False}])
    with pytest.raises(BairdError):
        set_input_enabled("keyboard", False)
    assert device.requests == [{"op": "status"}]


def test_combined_indicator_read_probes_each_board_once(monkeypatch):
    status = {"protocol": PROTOCOL, "paired": False, "enabled": False}
    device = connect(monkeypatch, [status])
    assert input_status() == {
        "keyboard": {**status, "usb": True, "port": "COM99"},
        "mouse": {"usb": False, "paired": False},
    }
    assert device.requests == [{"op": "status"}]


def test_answer_to_an_earlier_request_is_skipped(monkeypatch):
    status = {"protocol": MOUSE_PROTOCOL, "paired": True, "ready": True, "firmware": 2}
    device = connect(monkeypatch, [{"action": "move", "x": 1, "y": 1, "id": -1}, status,
                                   {"action": "click", "x": 0, "y": 32767}])
    device.echo = True
    assert mouse_request("click", 0, 1) == {"action": "click", "x": 0, "y": 32767}
    assert [request["op"] for request in device.requests] == ["status", "click"]
    assert device.flushed == 2


def test_write_waits_for_a_link_that_is_coming_back(monkeypatch):
    monkeypatch.setattr(link, "LINK_WAIT_S", 5)
    away = {"protocol": PROTOCOL, "paired": False, "ready": False, "enabled": True}
    settling = {**away, "paired": True}
    back = {**settling, "ready": True}
    device = connect(monkeypatch, [away, away, settling, back, {"sent": 2}])
    assert keyboard_request("ok") == {"sent": 2}
    assert [request["op"] for request in device.requests] == ["status"] * 4 + ["text"]


def test_write_gives_up_when_the_link_stays_away(monkeypatch):
    clock = iter(range(100))
    monkeypatch.setattr(link, "LINK_WAIT_S", 3)
    monkeypatch.setattr(link, "monotonic", lambda: next(clock))
    away = {"protocol": PROTOCOL, "paired": False, "enabled": True}
    device = connect(monkeypatch, [away] * 10)
    with pytest.raises(BairdError, match="Sin enlace Bluetooth"):
        keyboard_request("ok")
    assert all(request == {"op": "status"} for request in device.requests) and 2 <= len(device.requests) <= 4


def test_silent_board_is_asked_again_before_a_read_reports_it(monkeypatch):
    status = {"protocol": PROTOCOL, "paired": True}
    device = connect(monkeypatch, [None, status])
    assert input_status()["keyboard"] == {**status, "usb": True, "port": "COM99"}
    device = connect(monkeypatch, [None, None])
    assert input_status()["keyboard"] == {"error": "Una placa USB no responde."}
    assert len(device.requests) == 2


def test_write_waits_for_a_board_that_is_restarting(monkeypatch):
    monkeypatch.setattr(link, "LINK_WAIT_S", 5)
    status = {"protocol": MOUSE_PROTOCOL, "paired": True}
    device = connect(monkeypatch, [None, None, status, {"action": "move", "x": 0, "y": 0}])
    assert mouse_request("move", 0, 0)["action"] == "move"
    assert [request["op"] for request in device.requests] == ["status"] * 3 + ["move"]


def test_move_is_repeated_after_a_radio_error_and_click_is_not(monkeypatch):
    monkeypatch.setattr(link, "LINK_WAIT_S", 5)
    status = {"protocol": MOUSE_PROTOCOL, "paired": True}
    device = connect(monkeypatch, [status, {"error": "interrupted"}, status, {"action": "move", "x": 0, "y": 0}])
    assert mouse_request("move", 0, 0)["action"] == "move"
    assert [request["op"] for request in device.requests] == ["status", "move", "status", "move"]
    device = connect(monkeypatch, [status, {"error": "interrupted"}, status])
    with pytest.raises(BairdError, match="sin confirmar"):
        mouse_request("click", 0, 0)
    assert [request["op"] for request in device.requests] == ["status", "click"]


def test_state_changes_reach_the_log_once(monkeypatch, caplog):
    caplog.set_level("INFO", logger="baird.input")
    up = {"protocol": PROTOCOL, "paired": True, "connected": True, "firmware": 2, "drops": 0, "uptime_s": 10}
    for status in (up, {**up, "uptime_s": 15}, {**up, "paired": False, "connected": False, "drops": 1, "uptime_s": 20}):
        connect(monkeypatch, [status])
        input_status()
    keyboard = [record for record in caplog.records if record.getMessage().startswith("keyboard board")]
    assert [record.levelname for record in keyboard] == ["INFO", "WARNING"]
    assert '"drops": 1' in keyboard[1].getMessage() and '"uptime_s": 20' in keyboard[1].getMessage()


def test_read_during_a_long_write_returns_the_last_state(monkeypatch):
    status = {"protocol": PROTOCOL, "paired": True}
    connect(monkeypatch, [status])
    known = input_status()
    assert link._lock.acquire(timeout=1)
    try:
        monkeypatch.setattr(link, "_lock", SimpleNamespace(acquire=lambda timeout: False, release=lambda: None))
        assert input_status() == {role: {**state, "busy": True} for role, state in known.items()}
        with pytest.raises(BairdError, match="usando"):
            keyboard_request("a")
    finally:
        monkeypatch.undo()
        link._lock.release()


def test_restart_needs_firmware_that_knows_it(monkeypatch):
    status = {"protocol": MOUSE_PROTOCOL, "paired": True}
    device = connect(monkeypatch, [status, {"restarting": "reset"}])
    assert restart_input("mouse") == {"restarting": "reset", "usb": True, "port": "COM99"}
    assert device.requests[-1] == {"op": "restart", "mode": "reset", "protocol": MOUSE_PROTOCOL}
    connect(monkeypatch, [status, {"error": "protocol"}])
    with pytest.raises(BairdError, match="firmware"):
        restart_input("mouse")


def test_powered_board_whose_usb_does_not_answer_is_reported_as_stuck(monkeypatch):
    monkeypatch.setattr(list_ports, "comports", lambda: [])
    monkeypatch.setattr(link, "_usb_failures", lambda: 2)
    assert input_status() == {"mouse": {"usb": False, "paired": False, "stuck": True},
                              "keyboard": {"usb": False, "paired": False, "stuck": True}}
    with pytest.raises(BairdError, match="tiene corriente"):
        mouse_request("move", 0, 0)
    with pytest.raises(BairdError, match="tiene corriente"):
        restart_input("keyboard")
    connect(monkeypatch, [{"protocol": PROTOCOL, "paired": True}])
    states = input_status()
    assert "stuck" not in states["keyboard"] and states["mouse"]["stuck"] is True


def blocked_keyboard(monkeypatch, tmp_path):
    """A mouse board that answers and a keyboard board whose port never opens."""
    from threading import Event
    release = Event()
    mouse = Device([{"protocol": MOUSE_PROTOCOL, "paired": True, "enabled": True}] * 9, echo=True)
    ports = [SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device=name) for name in ("COM1", "COM2")]
    monkeypatch.setattr(list_ports, "comports", lambda: ports)

    def open_port(device, *args, **kwargs):
        if device == "COM1":
            return mouse
        release.wait(20)
        raise OSError("The device has gone")  # What a blocked call returns once the board leaves.

    monkeypatch.setattr(serial, "Serial", open_port)
    monkeypatch.setattr(link, "OPEN_WAIT_S", 0.05)
    monkeypatch.setattr(link, "_drives", lambda: {"keyboard": tmp_path})
    return mouse, release


def test_port_that_never_opens_does_not_hold_up_the_other_board(monkeypatch, tmp_path):
    mouse, release = blocked_keyboard(monkeypatch, tmp_path)
    try:
        states = input_status()
        assert states["mouse"]["paired"] is True
        assert states["keyboard"] == {"usb": True, "paired": False, "stuck": True, "deaf": True, "port": "COM2"}
        assert input_status()["mouse"]["paired"] is True  # The blocked port is not tried again while it is blocked.
        assert len(link._blocked) == 1 and not (tmp_path / link.NOTE).exists()
        with pytest.raises(BairdError) as failure:
            keyboard_request("hola")
        assert failure.value.code == "unavailable" and "Reconectar" in failure.value.message
    finally:
        release.set()


def test_blocked_board_is_restarted_through_its_drive_once_per_period(monkeypatch, tmp_path):
    mouse, release = blocked_keyboard(monkeypatch, tmp_path)
    clock = [100.0]
    monkeypatch.setattr(link, "monotonic", lambda: clock[0])
    try:
        input_status()
        assert not (tmp_path / link.NOTE).exists()  # It may be a board that is starting.
        clock[0] += link.HEAL_AFTER_S + 1
        input_status()
        first = (tmp_path / link.NOTE).read_text()
        assert first.isdigit() and not link._blocked  # The port of the restarted board is tried again.
        clock[0] += 5
        input_status()
        assert (tmp_path / link.NOTE).read_text() == first
        assert restart_input("keyboard") == {"restarting": "reset", "through": "drive"}  # The button always asks.
        assert (tmp_path / link.NOTE).read_text() != first
    finally:
        release.set()


def test_restart_without_serial_port_or_drive_reports_the_failure(monkeypatch):
    monkeypatch.setattr(list_ports, "comports", lambda: [])
    with pytest.raises(BairdError) as failure:
        restart_input("mouse")
    assert failure.value.code == "no_device"


def two_boards(monkeypatch, mouse_replies, keyboard_replies):
    devices = {"COM1": Device(mouse_replies, echo=True), "COM2": Device(keyboard_replies, echo=True)}
    ports = [SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device=name) for name in devices]
    monkeypatch.setattr(list_ports, "comports", lambda: ports)
    monkeypatch.setattr(serial, "Serial", lambda device, *args, **kwargs: devices[device])
    return devices


def test_both_boards_restart_in_one_pass_and_are_left_alone_while_they_start(monkeypatch):
    mouse = {"protocol": MOUSE_PROTOCOL, "paired": True, "enabled": True}
    keyboard = {"protocol": PROTOCOL, "paired": True, "enabled": True}
    devices = two_boards(monkeypatch, [mouse, mouse, {"restarting": "reset"}], [keyboard, keyboard, {"restarting": "reset"}])
    clock = [50.0]
    monkeypatch.setattr(link, "monotonic", lambda: clock[0])
    assert input_status()["keyboard"]["paired"] is True
    outcomes = link.restart_inputs()
    assert outcomes["mouse"]["restarting"] == outcomes["keyboard"]["restarting"] == "reset"
    assert [d.requests[-1]["op"] for d in devices.values()] == ["restart", "restart"]
    asked = [len(d.requests) for d in devices.values()]
    clock[0] += link.QUIET_S - 1
    assert input_status()["mouse"]["busy"] is True  # The last state stands. No port is opened.
    assert [len(d.requests) for d in devices.values()] == asked


def test_blocked_port_is_charged_to_the_board_that_last_answered_there(monkeypatch, tmp_path):
    from threading import Event
    release = Event()
    mouse = {"protocol": MOUSE_PROTOCOL, "paired": True, "enabled": True}
    keyboard = {"protocol": PROTOCOL, "paired": True, "enabled": True}
    devices = two_boards(monkeypatch, [mouse], [keyboard])
    assert input_status()["mouse"]["port"] == "COM1"

    def open_port(device, *args, **kwargs):  # The mouse port blocks while the keyboard board is away, restarting.
        release.wait(20)
        raise OSError("The device has gone")

    monkeypatch.setattr(serial, "Serial", open_port)
    monkeypatch.setattr(list_ports, "comports", lambda: [SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device="COM1")])
    monkeypatch.setattr(link, "OPEN_WAIT_S", 0.05)
    monkeypatch.setattr(link, "_drives", lambda: {"mouse": tmp_path, "keyboard": tmp_path})
    try:
        states = input_status()
        assert states["mouse"].get("deaf") is True and states["mouse"]["port"] == "COM1"
        assert states["keyboard"] == {"usb": False, "paired": False}
    finally:
        release.set()


@pytest.mark.parametrize("keys, combos", [
    ("ctrl+enter", [["CONTROL", "ENTER"]]),
    ("Ctrl+K Ctrl+S", [["CONTROL", "k"], ["CONTROL", "s"]]),
    ("ctrl+shift+P, alt+tab", [["CONTROL", "SHIFT", "p"], ["ALT", "TAB"]]),
    ("ctrl++", [["CONTROL", "+"]]), ("+", [["+"]]), ("ctrl+plus", [["CONTROL", "+"]]),
    ("win", [["GUI"]]), ("f5", [["F5"]]), ("ctrl+/", [["CONTROL", "/"]]), ("supr", [["DELETE"]]),
    ("altgr+2", [["RIGHT_ALT", "2"]]), ("ctrl+ctrl+s", [["CONTROL", "s"]]),
])
def test_shortcuts_are_read_the_way_people_write_them(keys, combos):
    assert link.parse_keys(keys) == combos


@pytest.mark.parametrize("keys", ["", "  ", "ctrl+", "ctrl+nope", "+".join("abcdefghi"), None, " ".join(["a"] * 41)])
def test_unreadable_shortcuts_never_reach_the_board(monkeypatch, keys):
    connect(monkeypatch, [])
    with pytest.raises(BairdError) as failure:
        link.keyboard_keys(keys)
    assert failure.value.code == "invalid"


def keyboard_board(monkeypatch, replies, firmware=5):
    status = {"protocol": PROTOCOL, "paired": True, "enabled": True, "firmware": firmware}
    port = SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device="COM99")
    device = Device([status] + replies, echo=True)
    monkeypatch.setattr(list_ports, "comports", lambda: [port])
    monkeypatch.setattr(serial, "Serial", lambda *args, **kwargs: device)
    return device


def test_shortcut_is_sent_once_with_its_repetitions(monkeypatch):
    device = keyboard_board(monkeypatch, [{"pressed": 3}])
    assert link.keyboard_keys("down", times=3) == {"pressed": 3, "keys": ["DOWN_ARROW"], "times": 3}
    assert device.requests[-1] == {"op": "keys", "combos": [["DOWN_ARROW"]] * 3, "protocol": PROTOCOL}
    with pytest.raises(BairdError):
        link.keyboard_keys("down", times=41)


def test_shortcut_needs_a_board_program_that_presses_keys(monkeypatch):
    device = keyboard_board(monkeypatch, [], firmware=4)
    with pytest.raises(BairdError) as failure:
        link.keyboard_keys("ctrl+enter")
    assert failure.value.code == "unavailable" and "firmware" in failure.value.message
    assert [request["op"] for request in device.requests] == ["status"]


@pytest.mark.parametrize("reply, code", [({"error": "key", "pressed": 0}, "invalid"), ({"error": "interrupted", "pressed": 1}, "failed"),
                                         ({"pressed": 1}, "failed")])
def test_shortcut_that_the_board_does_not_confirm_is_never_repeated(monkeypatch, reply, code):
    device = keyboard_board(monkeypatch, [reply])
    with pytest.raises(BairdError) as failure:
        link.keyboard_keys("ctrl+k ctrl+s")
    assert failure.value.code == code
    assert [request["op"] for request in device.requests] == ["status", "keys"]
