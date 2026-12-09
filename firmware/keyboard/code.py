"""One USB data channel per Bluetooth input device."""
import gc
import json
import microcontroller
import os
import struct
import supervisor
import time
import usb_cdc

FIRMWARE = 2
# Files copied to the volume take effect on the next restart, never in the middle of a session.
supervisor.runtime.autoreload = False
# An error that escapes everything below restarts the program instead of ending it.
try:
    supervisor.set_next_code_file(None, reload_on_error=True, sticky_on_error=True, sticky_on_reload=True,
                                  sticky_on_success=True)
except Exception:
    pass

from adafruit_ble import BLERadio
from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
from adafruit_ble.services.standard.hid import DEFAULT_HID_DESCRIPTOR, HIDService

MOUSE = os.getenv("BAIRD_HID_ROLE") == "mouse"
NAME = "Bluetooth-Mouse B" if MOUSE else "Bluetooth-Keyboard B"
PROTOCOL = "baird-mouse/1" if MOUSE else "baird-keyboard/1"
ADVERTISING_INTERVAL = 0.03  # Seconds. A bonded host finds the board again quickly.
READVERTISE_MS = 120000  # An advertisement nobody answers is started again.
PAIRING_MS = 60000  # An unpaired peer may hold the link this long.
SETTLE_MS = 1500  # The host reads the services again after every reconnection.
SEND_ATTEMPTS = 3


def ms():
    return time.monotonic_ns() // 1000000


def tail(value):
    return str(value).split(".")[-1]


started = ms()
RESET = tail(microcontroller.cpu.reset_reason) + "/" + tail(supervisor.runtime.run_reason)

# This firmware owns the start of the NVM: four bytes for the switch, then the
# latest error that ended the program ("ERR", count, length, text).
OFF = b"HID0"
ON = b"HID1"
enabled = microcontroller.nvm[:4] != OFF
faults = 0
fault = ""
try:
    note = bytes(microcontroller.nvm[4:9])
    if note[:3] == b"ERR":
        faults = note[3]
        fault = bytes(microcontroller.nvm[9:9 + min(note[4], 96)]).decode()
except Exception:
    pass


def remember(error, ended=False):
    """Report the latest error in the status. One that ended the program survives the restart."""
    global faults, fault
    gc.collect()
    text = type(error).__name__ + ": " + str(error)
    fault = "".join(c if 32 <= ord(c) < 127 else "?" for c in text)[:96]
    if ended and faults < 250:  # Bounded flash wear.
        faults += 1
        try:
            microcontroller.nvm[4:9 + len(fault)] = b"ERR" + bytes((faults, len(fault))) + fault.encode()
        except Exception:
            pass


# A program that stops answering is restarted by the hardware timer.
dog = None
try:
    limit = int(os.getenv("BAIRD_WATCHDOG_S", 20))
    if limit > 0:
        from watchdog import WatchDogMode

        dog = microcontroller.watchdog
        if dog.mode != WatchDogMode.RESET:  # It keeps running across program restarts.
            dog.timeout = limit
            dog.mode = WatchDogMode.RESET
        dog.feed()
except Exception as error:
    dog = None
    remember(error)


def feed():
    if dog is not None:
        dog.feed()


radio = BLERadio()
radio.name = NAME


def drop_links():
    for link in radio.connections:
        try:
            if link is not None and link.connected:
                link.disconnect()
        except Exception:
            pass


class Steady:
    """A report device that rides out the short radio errors of a link that is renegotiating."""

    def __init__(self, device):
        self.device = device
        self.usage_page = device.usage_page
        self.usage = device.usage

    def send_report(self, report, *args):
        for attempt in range(SEND_ATTEMPTS):
            try:
                self.device.send_report(report)
                return
            except Exception:
                if not radio.connected:
                    raise
                if attempt == SEND_ATTEMPTS - 1:
                    # A link that keeps refusing reports recovers by reconnecting.
                    drop_links()
                    raise
                time.sleep(0.05)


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
    pointer = Steady(hid.devices[0])
else:
    from adafruit_hid.keyboard import Keyboard
    from keyboard_layout_win_es import KeyboardLayout

    hid = HIDService(hid_descriptor=DEFAULT_HID_DESCRIPTOR.split(b"\xc0", 1)[0] + b"\xc0")
    keyboard = Keyboard([Steady(device) for device in hid.devices if hasattr(device, "send_report")])
    layout = KeyboardLayout(keyboard)
advertisement = ProvideServicesAdvertisement(hid)
advertisement.appearance = 962 if MOUSE else 961
# The scan response carries radio.name. Keep the HID service and appearance
# in a legacy advertisement that fits even with the longer keyboard name.
port = usb_cdc.data
port.write_timeout = 0.3

was_connected = False
links = 0
drops = 0
linked_at = 0
paired_at = None
advertised_at = 0
pending = None


def paired_peer():
    for peer in radio.connections:
        if peer is not None and peer.paired:
            return peer
    return None


def care(now):
    """Keep the radio in the state the switch asks for."""
    global was_connected, links, drops, linked_at, paired_at, advertised_at
    connected = radio.connected
    if connected != was_connected:
        was_connected = connected
        if connected:
            links += 1
            linked_at = now
        else:
            drops += 1
            paired_at = None
    if not enabled:
        if radio.advertising:
            radio.stop_advertising()
        if connected:
            drop_links()
    elif connected:
        if paired_peer() is None:
            paired_at = None
            if now - linked_at > PAIRING_MS:
                # A peer that never pairs keeps the bonded host out.
                drop_links()
                linked_at = now
        elif paired_at is None:
            paired_at = now
    elif not radio.advertising or now - advertised_at > READVERTISE_MS:
        radio.stop_advertising()
        radio.start_advertising(advertisement, interval=ADVERTISING_INTERVAL)
        advertised_at = now


def status():
    now = ms()
    paired = paired_peer() is not None
    return {"protocol": PROTOCOL, "name": NAME, "firmware": FIRMWARE, "enabled": enabled, "paired": paired,
            "ready": paired and paired_at is not None and now - paired_at >= SETTLE_MS,
            "connected": radio.connected, "advertising": radio.advertising, "uptime_s": (now - started) // 1000,
            "links": links, "drops": drops, "faults": faults, "fault": fault, "reset": RESET,
            "watchdog": dog is not None}


def handle(packet):
    global enabled, pending
    op = packet.get("op")
    if op == "status":
        return status()
    if packet.get("protocol") != PROTOCOL:
        return {"error": "protocol"}
    if op == "set_enabled":
        choice = packet.get("enabled")
        if type(choice) is not bool:
            return {"error": "invalid"}
        if enabled != choice:
            microcontroller.nvm[:4] = ON if choice else OFF
            enabled = choice
        care(ms())
        return status()
    if op == "restart":
        pending = "reset" if packet.get("mode") == "reset" else "reload"
        return {"restarting": pending}
    if op == "fault":
        # Maintenance check of the two recovery paths.
        kind = packet.get("kind")
        if kind not in ("error", "hang") or (kind == "hang" and dog is None):
            return {"error": "invalid"}
        pending = kind
        return {"fault": kind}
    if not enabled:
        return {"error": "disabled"}
    peer = paired_peer()
    if peer is None:
        return {"error": "offline", "sent": 0}
    if MOUSE:
        x, y = packet.get("x"), packet.get("y")
        if op not in ("move", "click") or not all(type(v) is int and 0 <= v <= 32767 for v in (x, y)):
            return {"error": "invalid"}
        released = struct.pack("<BHH", 0, x, y)
        pointer.send_report(released)
        if op == "click":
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
        return {"action": op, "x": x, "y": y}
    if op != "text":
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
            feed()
            if not peer.connected or not port.connected:
                return {"error": "interrupted", "sent": sent}
            layout.write(char)
            sent += 1
        return {"sent": sent}
    except Exception as error:
        remember(error)
        return {"error": "interrupted", "sent": sent}
    finally:
        try:
            if peer.connected:
                keyboard.release_all()
        except Exception as error:
            remember(error)


def act():
    """Carry out the restart or the fault that the last reply announced."""
    global pending
    kind, pending = pending, None
    time.sleep(0.1)  # The reply leaves first.
    if kind == "reload":
        supervisor.reload()
    elif kind == "reset":
        microcontroller.reset()
    elif kind == "error":
        raise RuntimeError("requested fault")
    else:
        while True:  # Only the hardware timer ends this.
            pass


def serve():
    frame = bytearray()
    overflow = False
    care_at = 0
    while True:
        feed()
        now = ms()
        if now >= care_at:
            care_at = now + 100
            try:
                care(now)
            except Exception as error:
                remember(error)
                care_at = now + 1000
        if not port.connected:
            frame = bytearray()
            overflow = False
            port.reset_input_buffer()
        elif port.in_waiting:
            for byte in port.read(min(128, port.in_waiting)):
                if byte != 10:
                    if len(frame) < 2048:
                        frame.append(byte)
                    else:
                        overflow = True
                    continue
                packet = None
                try:
                    if overflow:
                        reply = {"error": "length"}
                    else:
                        packet = json.loads(frame.decode())
                        reply = handle(packet)
                except Exception as error:
                    remember(error)
                    reply = {"error": "interrupted"}
                frame = bytearray()
                overflow = False
                if type(packet) is dict and "id" in packet:
                    reply["id"] = packet["id"]
                port.write((json.dumps(reply) + "\n").encode())
                if pending is not None:
                    act()
        time.sleep(0.005)


try:
    serve()
except Exception as error:
    # Nothing leaves the board deaf: note what happened and start again.
    remember(error, True)
    supervisor.reload()
    time.sleep(2)
    microcontroller.reset()
