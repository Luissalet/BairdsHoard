"""One USB data channel per Bluetooth input device."""
import json
import microcontroller
import os
import struct
import time
import usb_cdc
from adafruit_ble import BLERadio
from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
from adafruit_ble.services.standard.hid import DEFAULT_HID_DESCRIPTOR, HIDService
MOUSE = os.getenv("BAIRD_HID_ROLE") == "mouse"
NAME = "Bluetooth-Mouse B" if MOUSE else "Bluetooth-Keyboard B"
PROTOCOL = "baird-mouse/1" if MOUSE else "baird-keyboard/1"
radio = BLERadio()
radio.name = NAME
if MOUSE:
    # Generic Desktop Mouse / Pointer. Two buttons, six padding bits, then two
    # absolute 16-bit screen coordinates with a logical range of 0..32767.
    descriptor = (
        b"\x05\x01\x09\x02\xa1\x01\x85\x02\x09\x01\xa1\x00"
        b"\x05\x09\x19\x01\x29\x02\x15\x00\x25\x01\x75\x01\x95\x02\x81\x02"
        b"\x75\x06\x95\x01\x81\x03\x05\x01\x09\x30\x09\x31\x15\x00"
        b"\x26\xff\x7f\x75\x10\x95\x02\x81\x02\xc0\xc0"
    )
    hid = HIDService(hid_descriptor=descriptor)
    pointer = hid.devices[0]
else:
    from adafruit_hid.keyboard import Keyboard
    from keyboard_layout_win_es import KeyboardLayout

    hid = HIDService(hid_descriptor=DEFAULT_HID_DESCRIPTOR.split(b"\xc0", 1)[0] + b"\xc0")
    keyboard = Keyboard(hid.devices)
    layout = KeyboardLayout(keyboard)
advertisement = ProvideServicesAdvertisement(hid)
advertisement.appearance = 962 if MOUSE else 961
# The scan response carries radio.name. Keep the HID service and appearance
# in a legacy advertisement that fits even with the longer keyboard name.
port = usb_cdc.data
port.write_timeout = 0.3
# This firmware owns the first four NVM bytes; erased boards start enabled.
OFF = b"HID0"
ON = b"HID1"
enabled = microcontroller.nvm[:4] != OFF


def paired_peer():
    for peer in radio.connections:
        if peer.paired:
            return peer
    return None


def status():
    return {"protocol": PROTOCOL, "name": NAME, "enabled": enabled, "paired": paired_peer() is not None,
            "connected": radio.connected, "advertising": radio.advertising}


def handle(packet):
    global enabled
    if packet.get("op") == "status":
        return status()
    if packet.get("protocol") != PROTOCOL:
        return {"error": "protocol"}
    if packet.get("op") == "set_enabled":
        choice = packet.get("enabled")
        if type(choice) is not bool:
            return {"error": "invalid"}
        if enabled != choice:
            microcontroller.nvm[:4] = ON if choice else OFF
            enabled = choice
        if not enabled:
            if radio.advertising:
                radio.stop_advertising()
            for connection in radio.connections:
                if connection.connected:
                    connection.disconnect()
        elif not radio.connected and not radio.advertising:
            radio.start_advertising(advertisement)
        return status()
    if not enabled:
        return {"error": "disabled"}
    peer = paired_peer()
    if peer is None:
        return {"error": "offline", "sent": 0}
    if MOUSE:
        action = packet.get("op")
        x, y = packet.get("x"), packet.get("y")
        if action not in ("move", "click") or not all(type(v) is int and 0 <= v <= 32767 for v in (x, y)):
            return {"error": "invalid"}
        released = struct.pack("<BHH", 0, x, y)
        pointer.send_report(released)
        if action == "click":
            time.sleep(0.04)
            if not peer.connected:
                return {"error": "interrupted"}
            try:
                pointer.send_report(struct.pack("<BHH", 1, x, y))
                time.sleep(0.05)
            finally:
                if peer.connected:
                    pointer.send_report(released)
        if not peer.connected:
            return {"error": "interrupted"}
        return {"action": action, "x": x, "y": y}
    if packet.get("op") != "text":
        return {"error": "protocol"}
    text = packet.get("text")
    if not isinstance(text, str) or not 1 <= len(text) <= 240:
        return {"error": "length", "sent": 0}
    for char in text:
        if ord(char) < 32 or ord(char) == 127:
            return {"error": "character", "sent": 0}
        if ord(char) not in layout.COMBINED_KEYS:
            try:
                layout.keycodes(char)
            except (ValueError, IndexError):
                return {"error": "character", "sent": 0}
    sent = 0
    try:
        for char in text:
            if not peer.connected or not port.connected:
                return {"error": "interrupted", "sent": sent}
            layout.write(char)
            sent += 1
        return {"sent": sent}
    finally:
        if peer.connected:
            keyboard.release_all()


frame = bytearray()
overflow = False
was_connected = True
while True:
    connected = radio.connected
    if enabled and not connected and (was_connected or not radio.advertising):
        radio.start_advertising(advertisement)
    was_connected = connected
    if not port.connected:
        frame = bytearray()
        overflow = False
        port.reset_input_buffer()
    elif port.in_waiting:
        for byte in port.read(min(128, port.in_waiting)):
            if byte == 10:
                try:
                    reply = {"error": "length"} if overflow else handle(json.loads(frame.decode()))
                except (ValueError, AttributeError, OSError, RuntimeError, TypeError):
                    reply = {"error": "interrupted"}
                frame = bytearray()
                overflow = False
                port.write((json.dumps(reply) + "\n").encode())
            elif len(frame) < 2048:
                frame.append(byte)
            else:
                overflow = True
    time.sleep(0.005)
