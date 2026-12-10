"""Run the board program against a simulated radio, USB port and clock."""
import json
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "firmware" / "keyboard" / "code.py"
KEYBOARD = "baird-keyboard/1"
MOUSE = "baird-mouse/1"


class Done(BaseException):
    """The simulated session is over."""


class Restart(BaseException):
    """The program asked the supervisor to run it again."""


class RadioError(Exception):
    """Stands for the radio stack's own exception type, unrelated to OSError or RuntimeError."""


class Link:
    def __init__(self, board, paired=True):
        self.board, self.paired, self.connected = board, paired, True

    def disconnect(self):
        self.connected = False
        self.board.links.remove(self)


class Dog:
    """Like the real timer, it cannot be configured again once it resets the board."""

    def __init__(self, board):
        self.__dict__.update(board=board, mode=None, timeout=None)

    def __setattr__(self, name, value):
        if self.mode == "RESET":
            raise OSError(1)
        self.__dict__[name] = value

    def feed(self):
        self.board.feeds += 1


class Runtime:
    autoreload = True
    run_reason = "supervisor.RunReason.STARTUP"

    def __init__(self, board):
        self.board = board

    @property
    def usb_connected(self):
        return self.board.mounted


class Board:
    def __init__(self, role="mouse", nvm=None):
        self.role, self.clock, self.until = role, 0.0, 0.0
        self.nvm = nvm if nvm is not None else bytearray(b"\xff" * 256)
        self.links, self.events, self.replies, self.reports = [], [], [], []
        self.advertising, self.advertised, self.advertise_errors, self.send_errors = False, [], 0, 0
        self.incoming, self.usb, self.feeds, self.typed = bytearray(), True, 0, []
        self.pressed, self.press_errors = [], 0
        self.reloads, self.resets, self.next_code = 0, 0, None
        self.dog = Dog(self)
        self.mounted = True
        self.note = None
        self.runtime = Runtime(self)

    # --- what the test does to the board ---
    def at(self, second, action):
        self.events.append((second * 1000, action))
        self.events.sort(key=lambda event: event[0])

    def ask(self, second, **packet):
        self.at(second, lambda: self.incoming.extend(json.dumps(packet).encode() + b"\n"))

    def link(self, second, paired=True):
        def connect():
            self.advertising = False
            self.links.append(Link(self, paired))
        self.at(second, connect)

    def drop(self, second):
        self.at(second, lambda: [link.disconnect() for link in list(self.links)])

    def run(self, seconds):
        """Execute the program until the simulated clock passes `seconds` or it restarts."""
        self.until = seconds * 1000
        modules = self._modules()
        saved = {name: sys.modules.get(name) for name in modules}
        clock, sleep, getenv = time.monotonic_ns, time.sleep, __import__("os").getenv
        sys.modules.update(modules)
        time.monotonic_ns = lambda: int(self.clock * 1000000)
        time.sleep = self._sleep
        __import__("os").getenv = self._getenv
        try:
            exec(compile(SOURCE.read_text(encoding="utf-8"), str(SOURCE), "exec"), {"__name__": "__main__", "open": self._open})
        except Done:
            return "running"
        except Restart:
            return "restarted"
        finally:
            time.monotonic_ns, time.sleep, __import__("os").getenv = clock, sleep, getenv
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        return "ended"

    # --- the simulated machine ---
    def _open(self, path, mode="r"):
        if path != "/baird-restart.txt" or self.note is None:
            raise OSError(2)
        return __import__("io").BytesIO(self.note)

    def _getenv(self, key, default=None):
        return self.role if key == "BAIRD_HID_ROLE" else default

    def _sleep(self, seconds):
        self.clock += seconds * 1000
        while self.events and self.events[0][0] <= self.clock:
            self.events.pop(0)[1]()
        if self.clock > self.until:
            raise Done()

    def _reload(self):
        self.reloads += 1
        raise Restart()

    def _reset(self):
        self.resets += 1
        raise Restart()

    def _send(self, report):
        if self.send_errors:
            self.send_errors -= 1
            raise RadioError("Unknown system firmware error: 0008")
        self.reports.append(bytes(report))

    def _start_advertising(self, advertisement, interval=0.1):
        if self.advertise_errors:
            self.advertise_errors -= 1
            raise RadioError("Already advertising.")
        self.advertising = True
        self.advertised.append((self.clock, interval))

    def _modules(self):
        board = self

        class Port:
            write_timeout = None
            connected = property(lambda self: board.usb)
            in_waiting = property(lambda self: len(board.incoming))

            def read(self, size):
                data = bytes(board.incoming[:size])
                del board.incoming[:size]
                return data

            def reset_input_buffer(self):
                board.incoming.clear()

            def write(self, data):
                board.replies.append(json.loads(data))

        class Radio:
            name = ""
            connected = property(lambda self: bool(board.links))
            advertising = property(lambda self: board.advertising)
            connections = property(lambda self: tuple(board.links))
            start_advertising = staticmethod(board._start_advertising)

            def stop_advertising(self):
                board.advertising = False

        class Service:
            def __init__(self, hid_descriptor=None):
                self.devices = [SimpleNamespace(usage_page=1, usage=6, send_report=board._send), SimpleNamespace(usage_page=1, usage=6)]

        class Keyboard:
            def __init__(self, devices):
                self.device = devices[0]
                assert len(devices) == 1

            def press(self, *codes):
                if board.press_errors:
                    board.press_errors -= 1
                    raise RadioError("Unknown system firmware error: 0008")
                board.pressed.append((board.clock, codes))

            def release_all(self):
                self.device.send_report(b"\0" * 8)

        class Layout:
            COMBINED_KEYS = {}

            def __init__(self, keyboard):
                self.keyboard = keyboard

            def keycodes(self, char):
                if char == "₿":
                    raise ValueError(char)
                return (0xE1, 0x24) if char == "/" else (4,)

            def write(self, char):
                self.keyboard.device.send_report(char.encode().ljust(8, b"\0")[:8])
                board.typed.append(char)

        def module(name, **members):
            made = ModuleType(name)
            made.__dict__.update(members)
            return made

        return {
            "microcontroller": module("microcontroller", nvm=self.nvm, watchdog=self.dog, reset=self._reset,
                                      cpu=SimpleNamespace(reset_reason="microcontroller.ResetReason.POWER_ON")),
            "supervisor": module("supervisor", runtime=self.runtime, reload=self._reload,
                                 set_next_code_file=lambda name, **options: setattr(self, "next_code", options)),
            "usb_cdc": module("usb_cdc", data=Port()),
            "watchdog": module("watchdog", WatchDogMode=SimpleNamespace(RESET="RESET")),
            "adafruit_ble": module("adafruit_ble", BLERadio=Radio),
            "adafruit_ble.advertising": module("adafruit_ble.advertising"),
            "adafruit_ble.advertising.standard": module("adafruit_ble.advertising.standard",
                                                        ProvideServicesAdvertisement=lambda service: SimpleNamespace()),
            "adafruit_ble.services": module("adafruit_ble.services"),
            "adafruit_ble.services.standard": module("adafruit_ble.services.standard"),
            "adafruit_ble.services.standard.hid": module("adafruit_ble.services.standard.hid", HIDService=Service,
                                                         DEFAULT_HID_DESCRIPTOR=b"\x05\x01\xc0\x05\x0c\xc0"),
            "adafruit_hid": module("adafruit_hid"),
            "adafruit_hid.keyboard": module("adafruit_hid.keyboard", Keyboard=Keyboard),
            "adafruit_hid.keycode": module("adafruit_hid.keycode", Keycode=SimpleNamespace(
                CONTROL=0xE0, SHIFT=0xE1, ENTER=0x28, K=0x0E, S=0x16, F5=0x3E, modifier_bit=lambda code: 0)),
            "keyboard_layout_win_es": module("keyboard_layout_win_es", KeyboardLayout=Layout),
        }


def test_status_reports_health_and_echoes_the_request_id():
    board = Board("keyboard")
    board.link(1)
    board.ask(4, op="status", id=7)
    board.at(5, lambda: board.incoming.extend(b"M105\n"))
    assert board.run(6) == "running"
    status, noise = board.replies
    assert status["id"] == 7 and status["protocol"] == KEYBOARD and status["firmware"] == 5
    assert status["paired"] and status["ready"] and status["links"] == 1 and status["drops"] == 0
    assert status["uptime_s"] == 4 and status["reset"] == "POWER_ON/STARTUP" and status["faults"] == 0
    assert noise == {"error": "interrupted"}
    assert board.runtime.autoreload is False and board.next_code["reload_on_error"] is True


def test_link_is_ready_only_after_the_host_has_settled():
    board = Board()
    board.link(1)
    board.ask(1.5, op="status")
    board.ask(3, op="status")
    board.run(4)
    assert [(reply["paired"], reply["ready"]) for reply in board.replies] == [(True, False), (True, True)]


def test_advertises_again_after_every_drop_and_while_nobody_answers():
    board = Board()
    board.link(2)
    board.drop(10)
    board.ask(11, op="status")
    board.run(135)
    starts = [round(at / 1000) for at, interval in board.advertised]
    assert starts == [0, 10, 130]
    assert {interval for at, interval in board.advertised} == {0.03}
    assert board.replies[0]["drops"] == 1 and board.replies[0]["advertising"] is True


def test_radio_error_while_advertising_is_reported_and_retried():
    board = Board()
    board.advertise_errors = 2
    board.ask(1.5, op="status")
    board.ask(4, op="status")
    assert board.run(5) == "running"
    first, second = board.replies
    assert first["advertising"] is False and first["fault"] == "RadioError: Already advertising."
    assert second["advertising"] is True and second["faults"] == 0


def test_click_rides_out_short_radio_errors():
    board = Board()
    board.link(1)
    board.at(3, lambda: setattr(board, "send_errors", 2))
    board.ask(3.1, op="click", protocol=MOUSE, x=10, y=20, id="a")
    board.run(5)
    assert board.replies == [{"action": "click", "x": 10, "y": 20, "id": "a"}]
    assert [report[0] for report in board.reports] == [0, 1, 0]


def test_link_that_keeps_refusing_reports_is_dropped_and_the_board_stays_alive():
    board = Board()
    board.link(1)
    board.at(3, lambda: setattr(board, "send_errors", 3))
    board.ask(3.1, op="move", protocol=MOUSE, x=1, y=1)
    board.ask(4, op="status")
    board.link(5)
    board.ask(8, op="move", protocol=MOUSE, x=2, y=2)
    assert board.run(9) == "running"
    failed, status, moved = board.replies
    assert failed == {"error": "interrupted"}
    assert status["connected"] is False and status["advertising"] is True and status["drops"] == 1
    assert status["fault"] == "RadioError: Unknown system firmware error: 0008"
    assert moved == {"action": "move", "x": 2, "y": 2}


def test_error_that_ends_the_program_is_kept_and_the_program_restarts():
    board = Board()
    board.ask(1, op="fault", protocol=MOUSE)
    assert board.run(5) == "restarted"
    assert board.replies == [{"fault": "error"}] and board.reloads == 1
    again = Board(nvm=board.nvm)
    again.ask(1, op="status")
    again.ask(2, op="forget", protocol=MOUSE)
    again.run(3)
    assert again.replies[0]["faults"] == 1 and again.replies[0]["fault"] == "RuntimeError: requested fault"
    assert bytes(again.nvm[:4]) != b"HID0"
    assert (again.replies[1]["faults"], again.replies[1]["fault"]) == (0, "")
    clean = Board(nvm=again.nvm)
    clean.ask(1, op="status")
    clean.run(2)
    assert (clean.replies[0]["faults"], clean.replies[0]["fault"]) == (0, "")


def test_unpaired_peer_does_not_keep_the_bonded_host_out():
    board = Board()
    board.link(1, paired=False)
    board.ask(30, op="status")
    board.ask(70, op="status")
    board.run(71)
    waiting, freed = board.replies
    assert waiting["connected"] is True and waiting["paired"] is False
    assert freed["connected"] is False and freed["advertising"] is True


def test_switch_off_stops_the_radio_and_survives_a_restart():
    board = Board("keyboard")
    board.link(1)
    board.ask(2, op="set_enabled", protocol=KEYBOARD, enabled=False)
    board.ask(3, op="text", protocol=KEYBOARD, text="a")
    board.run(4)
    off, refused = board.replies
    assert off["enabled"] is False and off["connected"] is False and off["advertising"] is False
    assert refused == {"error": "disabled"}
    again = Board("keyboard", nvm=board.nvm)
    again.ask(2, op="set_enabled", protocol=KEYBOARD, enabled=True)
    again.run(3)
    assert again.advertised and round(again.advertised[0][0]) == 2000 and again.replies[0]["advertising"] is True


def test_typing_reports_how_far_it_got_when_the_radio_fails():
    board = Board("keyboard")
    board.link(1)
    board.ask(3, op="text", protocol=KEYBOARD, text="hola", id=1)
    board.at(3.5, lambda: None)
    board.run(4)
    assert board.replies == [{"sent": 4, "id": 1}] and board.typed == list("hola")

    board = Board("keyboard")
    board.link(1)
    original = board._send

    def fail_from_the_third(report):
        if len(board.typed) == 2:
            raise RadioError("Unknown system firmware error: 0008")
        original(report)
    board._send = fail_from_the_third
    board.ask(3, op="text", protocol=KEYBOARD, text="hola")
    board.ask(4, op="status")
    assert board.run(5) == "running"
    assert board.replies[0] == {"error": "interrupted", "sent": 2}
    assert board.replies[1]["connected"] is False


def test_hardware_timer_is_never_started_and_a_running_one_is_fed():
    board = Board("keyboard")
    board.ask(1, op="status")
    board.run(2)
    assert board.dog.mode is None and board.feeds == 0 and board.replies[0]["watchdog"] is False

    running = Board("keyboard")
    running.dog.timeout, running.dog.mode = 20, "RESET"
    running.link(1)
    running.ask(3, op="text", protocol=KEYBOARD, text="abcdefgh")
    running.ask(3.5, op="status")
    running.run(4)
    assert running.replies[1]["watchdog"] is True and running.feeds > 500


def test_restart_on_request():
    board = Board()
    board.ask(1, op="restart", protocol=MOUSE)
    assert board.run(3) == "restarted" and board.replies == [{"restarting": "reload"}] and board.reloads == 1
    assert board.resets == 0
    board = Board()
    board.ask(1, op="restart", protocol=MOUSE, mode="reset")
    assert board.run(3) == "restarted" and board.replies == [{"restarting": "reset"}] and board.resets == 1
    board = Board()
    board.ask(1, op="restart", protocol=KEYBOARD)
    assert board.run(3) == "running" and board.replies == [{"error": "protocol"}]


def test_board_without_usb_restarts_itself_and_waits_longer_each_time():
    board = Board("keyboard")
    board.mounted = False
    assert board.run(19) == "running" and board.resets == 0 and not board.advertised
    board = Board("keyboard")
    board.mounted = False
    assert board.run(22) == "restarted" and board.resets == 1
    assert bytes(board.nvm[112:115]) == b"U\x01\x01"

    second = Board("keyboard", nvm=board.nvm)
    second.mounted = False
    assert second.run(59) == "running"
    second = Board("keyboard", nvm=board.nvm)
    second.mounted = False
    assert second.run(62) == "restarted" and bytes(second.nvm[112:115]) == b"U\x02\x02"


def test_usb_lost_while_running_restarts_the_board_and_a_working_port_clears_the_count():
    def board_losing_usb_at_30s(tries):
        board = Board(nvm=bytearray(b"\xff" * 112 + bytes((ord("U"), tries, 2)) + b"\xff" * 141))
        board.at(30, lambda: setattr(board, "mounted", False))
        return board

    board = board_losing_usb_at_30s(2)
    board.ask(5, op="status")
    board.ask(20, op="status")
    assert board.run(29) == "running"
    assert [reply["usb_resets"] for reply in board.replies] == [2, 2]
    assert bytes(board.nvm[112:115]) == b"U\x00\x02"

    board = board_losing_usb_at_30s(0)
    assert board.run(49) == "running" and board.resets == 0
    board = board_losing_usb_at_30s(0)
    assert board.run(52) == "restarted" and board.resets == 1 and bytes(board.nvm[112:115]) == b"U\x01\x03"


def test_long_outage_keeps_restarting_hourly_without_wearing_the_memory():
    nvm = bytearray(b"\xff" * 112 + b"U\x05\x05" + b"\xff" * 141)
    board = Board(nvm=nvm)
    board.mounted = False
    assert board.run(3599) == "running"
    board = Board(nvm=nvm)
    board.mounted = False
    assert board.run(3602) == "restarted" and bytes(nvm[112:115]) == b"U\x05\x05"


def test_forget_clears_the_usb_restart_count():
    board = Board(nvm=bytearray(b"\xff" * 112 + b"U\x00\x07" + b"\xff" * 141))
    board.ask(1, op="forget", protocol=MOUSE)
    board.run(2)
    assert board.replies[0]["usb_resets"] == 0 and bytes(board.nvm[112:115]) == b"U\x00\x00"


def test_new_note_on_the_drive_restarts_the_board_and_an_old_one_does_not():
    board = Board("keyboard")
    board.note = b"1"
    board.at(30, lambda: setattr(board, "note", b"2"))
    assert board.run(29) == "running" and board.resets == 0  # The note that was there at the start asks for nothing.
    board = Board("keyboard")
    board.at(30, lambda: setattr(board, "note", b"2"))
    assert board.run(40) == "restarted"
    assert board.resets == 1 and 30 <= board.clock / 1000 <= 32.5
    assert board.run(60) == "running" and board.resets == 1  # After the restart the same note is old.


def test_key_combinations_are_pressed_together_and_released_one_after_another():
    board = Board("keyboard")
    board.link(1)
    board.ask(4, op="keys", protocol=KEYBOARD, id=1, combos=[["CONTROL", "F5"], ["CONTROL", "ENTER"]], hold_ms=50, gap_ms=100)
    board.ask(5, op="keys", protocol=KEYBOARD, id=2, combos=[["CONTROL", "SHIFT", "/"]])
    assert board.run(6) == "running"
    assert board.replies == [{"pressed": 2, "id": 1}, {"pressed": 1, "id": 2}]
    assert [codes for _, codes in board.pressed] == [(0xE0, 0x3E), (0xE0, 0x28), (0xE0, 0xE1, 0x24)]  # Shift is not doubled.
    first, second = board.pressed[0][0], board.pressed[1][0]
    assert 140 <= second - first <= 170  # Held 50 ms, then 100 ms before the next one.
    assert board.reports.count(b"\0" * 8) == 3  # Every combination ends with all keys released.


@pytest.mark.parametrize("combos, error", [
    ([["CONTROL", "NOPE"]], "key"), ([["CONTROL", "modifier_bit"]], "key"), ([["CONTROL", "₿"]], "character"),
    ([[]], "invalid"), ([], "invalid"), ("CONTROL", "invalid"), ([["K"] * 9], "invalid"),
])
def test_unknown_keys_press_nothing(combos, error):
    board = Board("keyboard")
    board.link(1)
    board.ask(4, op="keys", protocol=KEYBOARD, combos=combos)
    assert board.run(5) == "running"
    assert board.replies == [{"error": error, "pressed": 0}] and board.pressed == []


def test_radio_error_during_a_combination_reports_how_far_it_got_and_releases_the_keys():
    board = Board("keyboard")
    board.link(1)
    board.press_errors = 1
    board.ask(4, op="keys", protocol=KEYBOARD, combos=[["CONTROL", "S"], ["ENTER"]])
    assert board.run(5) == "running"
    assert board.replies == [{"error": "interrupted", "pressed": 0}]
    assert board.reports[-1] == b"\0" * 8


def test_the_mouse_board_presses_no_keys():
    board = Board("mouse")
    board.link(1)
    board.ask(4, op="keys", protocol=MOUSE, combos=[["ENTER"]])
    assert board.run(5) == "running"
    assert board.replies == [{"error": "invalid"}] and board.pressed == []
