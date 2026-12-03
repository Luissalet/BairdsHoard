import json
from types import SimpleNamespace

import pytest
import serial
from serial.tools import list_ports

from baird_hoard.errors import BairdError
from baird_hoard.keyboard import BOARD, PROTOCOL, keyboard_request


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
