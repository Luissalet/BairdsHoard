import json
from types import SimpleNamespace

import pytest
import serial
from serial.tools import list_ports

from baird_hoard.errors import BairdError
from baird_hoard.keyboard import BOARD, MOUSE_PROTOCOL, PROTOCOL, input_status, keyboard_request, mouse_request, set_input_enabled


class Device:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def write(self, payload):
        self.requests.append(json.loads(payload))

    def read_until(self, terminator, size):
        return json.dumps(next(self.replies)).encode() + terminator


def connect(monkeypatch, replies):
    port = SimpleNamespace(vid=BOARD[0], pid=BOARD[1], device="COM99")
    device = Device(replies)
    monkeypatch.setattr(list_ports, "comports", lambda: [port])
    monkeypatch.setattr(serial, "Serial", lambda *args, **kwargs: device)
    return device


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
    monkeypatch.setattr("baird_hoard.keyboard.sleep", settling.append)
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
