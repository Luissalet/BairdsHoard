"""USB data channel to a paired Bluetooth keyboard with the Windows Spanish layout."""
import json
import time
import usb_cdc
from adafruit_ble import BLERadio
from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
from adafruit_ble.services.standard.hid import DEFAULT_HID_DESCRIPTOR, HIDService
from adafruit_hid.keyboard import Keyboard
from keyboard_layout_win_es import KeyboardLayout

NAME = "Bluetooth-Mouse B"
PROTOCOL = "baird-keyboard/1"
radio = BLERadio()
radio.name = NAME
# The first top-level collection in this library descriptor is the keyboard.
hid = HIDService(hid_descriptor=DEFAULT_HID_DESCRIPTOR.split(b"\xc0", 1)[0] + b"\xc0")
keyboard = Keyboard(hid.devices)
layout = KeyboardLayout(keyboard)
advertisement = ProvideServicesAdvertisement(hid)
advertisement.appearance = 961
advertisement.complete_name = NAME
port = usb_cdc.data
port.write_timeout = 0.3


def paired_peer():
    for peer in radio.connections:
        if peer.paired:
            return peer
    return None


def handle(packet):
    peer = paired_peer()
    if packet.get("op") == "status":
        return {"protocol": PROTOCOL, "name": NAME, "paired": peer is not None}
    if packet.get("op") != "text" or packet.get("protocol") != PROTOCOL:
        return {"error": "protocol"}
    if peer is None:
        return {"error": "offline", "sent": 0}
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
while True:
    if not radio.connected and not radio.advertising:
        radio.start_advertising(advertisement)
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
