"""Identify the keyboard bridge by its USB profile and firmware handshake."""
import json
import logging
import os
import re
import sys
from contextlib import ExitStack, contextmanager, nullcontext
from itertools import count
from pathlib import Path
from threading import Lock, Thread, Timer, get_ident
from time import monotonic, sleep, time_ns

from .errors import BairdError

PROTOCOL = "baird-keyboard/1"
MOUSE_PROTOCOL = "baird-mouse/1"
BOARD = (0x239A, 0x80B4)
ROLES = {"mouse": MOUSE_PROTOCOL, "keyboard": PROTOCOL}
LINK_WAIT_S = 6.0  # A Bluetooth link that has just dropped is usually back within this time.
OPEN_WAIT_S = 2.5  # A port that takes longer to open has stopped answering its driver.
DRIVE_WAIT_S = 4.0
HEAL_AFTER_S = 10.0  # A port blocked for this long is not a board that is just starting.
HEAL_EVERY_S = 90.0
HEAL_RETRY_S = 5.0  # A restart that could not be asked for is tried again this soon.
DRIVES_FOR_S = 5.0  # The drives are looked up at most this often.
QUIET_S = 10.0  # After a restart nobody opens a port: a board that is starting can block its neighbour's.
NOTE = "baird-restart.txt"  # A board restarts when the content of this file on its drive changes.
log = logging.getLogger("baird.input")
_lock = Lock()
PORT_IDLE_S = 2.0
_idle_ports = None
_sequence_owner = None
_ids = count(1)
_seen = {}
_blocked = {}  # Port name -> (thread still waiting for the driver, since when).
_healed = {}  # Role -> when Baird may next ask that board to restart through its drive.
_port_roles = {}  # Port name -> role of the board that last answered there.
_drive_cache = {"at": None, "found": {}, "thread": None}
_quiet = {"until": 0.0}
_WATCHED = ("usb", "stuck", "deaf", "port", "error", "firmware", "enabled", "connected", "paired", "drops", "faults", "fault",
            "reset", "usb_resets")


class _Retry(Exception):
    """Nothing was dispatched and the cause may pass: scan the boards again."""


class _Blocked(OSError):
    """The system call did not return in time. Its thread stays behind until the device goes away."""

    def __init__(self, thread):
        super().__init__("blocked")
        self.thread = thread


def _bounded(call, wait, late=None):
    """Run a system call that may never return. The caller goes on after `wait` seconds either way."""
    box, gone, guard = [], [], Lock()

    def run():
        try:
            outcome = (call(), None)
        except Exception as exc:
            outcome = (None, exc)
        with guard:
            if not gone:
                box.append(outcome)
                return
        if late is not None and outcome[1] is None:
            late(outcome[0])

    thread = Thread(target=run, daemon=True, name="baird-board")
    thread.start()
    thread.join(wait)
    with guard:
        if not box:
            gone.append(True)
            raise _Blocked(thread)
    value, error = box[0]
    if error is not None:
        raise error
    return value


def _open(serial, device):
    """Open a board. A port whose driver has stopped answering never holds up the other board."""
    waiting = _blocked.get(device)
    if waiting is not None:
        if waiting[0].is_alive():
            raise _Blocked(waiting[0])
        del _blocked[device]
    try:
        return _bounded(lambda: serial.Serial(device, 115200, timeout=1.5, write_timeout=2), OPEN_WAIT_S,
                        lambda port: port.close())
    except _Blocked as exc:
        _blocked[device] = (exc.thread, monotonic())
        log.warning("%s does not open: its driver has stopped answering", device)
        raise


def _exchange(port, packet, dispatch_guard=nullcontext):
    request = next(_ids)
    frame = json.dumps({**packet, "id": request}, ensure_ascii=False).encode("utf-8") + b"\n"
    port.reset_input_buffer()  # An answer nobody waited for must not pass for this one.
    with dispatch_guard():
        port.write(frame)
    for _ in range(4):
        reply = port.read_until(b"\n", 1024)
        if not reply.endswith(b"\n"):
            raise ValueError("Incomplete keyboard response")
        message = json.loads(reply)
        if not isinstance(message, dict):
            raise ValueError("Invalid keyboard response")
        if message.pop("id", request) == request:  # Firmware 1 sends no id.
            return message
    raise ValueError("Unrelated keyboard response")


def keyboard_request(text=None, *, dispatch_guard=nullcontext):
    packet = {"op": "text", "text": text} if text is not None else None
    return _request(PROTOCOL, packet, dispatch_guard)


KEYS_FIRMWARE = 5  # The first board program that presses key combinations.
MAX_COMBOS = 40
_MODIFIERS = {"ctrl": "CONTROL", "control": "CONTROL", "shift": "SHIFT", "mayus": "SHIFT", "alt": "ALT",
              "altgr": "RIGHT_ALT", "win": "GUI", "windows": "GUI", "gui": "GUI", "cmd": "GUI", "meta": "GUI",
              "super": "GUI", "rctrl": "RIGHT_CONTROL", "rshift": "RIGHT_SHIFT"}
_KEYS = {"enter": "ENTER", "return": "ENTER", "intro": "ENTER", "esc": "ESCAPE", "escape": "ESCAPE", "tab": "TAB",
         "space": "SPACE", "espacio": "SPACE", "backspace": "BACKSPACE", "retroceso": "BACKSPACE", "delete": "DELETE",
         "del": "DELETE", "supr": "DELETE", "insert": "INSERT", "ins": "INSERT", "home": "HOME", "inicio": "HOME",
         "end": "END", "fin": "END", "pageup": "PAGE_UP", "pgup": "PAGE_UP", "repag": "PAGE_UP",
         "pagedown": "PAGE_DOWN", "pgdn": "PAGE_DOWN", "avpag": "PAGE_DOWN", "up": "UP_ARROW", "arriba": "UP_ARROW",
         "down": "DOWN_ARROW", "abajo": "DOWN_ARROW", "left": "LEFT_ARROW", "izquierda": "LEFT_ARROW",
         "right": "RIGHT_ARROW", "derecha": "RIGHT_ARROW", "capslock": "CAPS_LOCK", "bloqmayus": "CAPS_LOCK",
         "printscreen": "PRINT_SCREEN", "prtsc": "PRINT_SCREEN", "imprpant": "PRINT_SCREEN", "menu": "APPLICATION",
         "apps": "APPLICATION", "pause": "PAUSE", "scrolllock": "SCROLL_LOCK", "numlock": "KEYPAD_NUMLOCK",
         "plus": "+", "mas": "+", "minus": "-", "menos": "-", "comma": ",", "coma": ",", "period": ".", "punto": ".",
         **{f"f{number}": f"F{number}" for number in range(1, 25)}}


def parse_keys(keys):
    """Turn "ctrl+k ctrl+s" into the combinations the board presses, each as the names its program knows."""
    if not isinstance(keys, str) or not keys.strip() or len(keys) > 400:
        raise BairdError("invalid", "Escribe un atajo como ctrl+enter, o varios separados por espacios: ctrl+k ctrl+s.")
    combos = []
    for written in re.split(r"[\s,]+", keys.strip()):
        names, wanted = [], True
        for token in re.findall(r"[^+]+|\+", written):
            if not wanted:
                wanted = True  # The plus sign between two keys.
                continue
            wanted = False  # Where a key is expected, a plus sign is the plus key: "ctrl++".
            low = token.lower()
            name = _MODIFIERS.get(low) or _KEYS.get(low) or (low if len(token) == 1 and token.isprintable() else None)
            if name is None:
                raise BairdError("invalid", f"No conozco la tecla «{token}». Usa nombres como ctrl, shift, alt, win, "
                                            "enter, esc, tab, space, supr, inicio, fin, up, down, left, right, f1-f12 "
                                            "o un carácter.")
            if name not in names:
                names.append(name)
        if wanted or not 1 <= len(names) <= 8:
            raise BairdError("invalid", f"«{written}» no es un atajo: une entre una y ocho teclas con +, como ctrl+shift+p.")
        combos.append(names)
    if not 1 <= len(combos) <= MAX_COMBOS:
        raise BairdError("invalid", f"Envía entre 1 y {MAX_COMBOS} atajos por llamada.")
    return combos


def keyboard_keys(keys, times=1, *, dispatch_guard=nullcontext):
    """Press key combinations on the destination computer: "ctrl+enter", or a sequence like "ctrl+k ctrl+s"."""
    combos = parse_keys(keys)
    if not isinstance(times, int) or isinstance(times, bool) or not 1 <= times <= MAX_COMBOS or len(combos) * times > MAX_COMBOS:
        raise BairdError("invalid", f"Entre atajos y repeticiones, como mucho {MAX_COMBOS} pulsaciones por llamada.")
    reply = _request(PROTOCOL, {"op": "keys", "combos": combos * times}, dispatch_guard)
    return {**reply, "keys": ["+".join(combo) for combo in combos], "times": times}


def input_status():
    return _request(None, None)


def set_input_enabled(role, enabled):
    return _request(ROLES[role], {"op": "set_enabled", "enabled": enabled})


def restart_input(role):
    """Restart the whole board. Its USB port and its Bluetooth link return within a few seconds."""
    outcome = restart_inputs([role])[role]
    if isinstance(outcome, BairdError):
        raise outcome
    return outcome


def restart_inputs(roles=tuple(ROLES)):
    """Restart several boards in one pass, so no port is opened while a neighbour is starting."""
    outcomes = _request(None, {"op": "restart", "mode": "reset", "roles": list(roles)})
    for role, outcome in outcomes.items():
        # A board that cannot be asked over its serial port is asked through its drive.
        if isinstance(outcome, BairdError) and outcome.code in ("unavailable", "no_device") and _restart_by_drive(role):
            outcomes[role] = {"restarting": "reset", "through": "drive"}
    return outcomes


def _restart_all(packet, found, silent, deadline, states):
    outcomes = {}
    for role in packet["roles"]:
        try:
            if silent and not found[ROLES[role]]:
                raise BairdError("unavailable", "Una placa USB no responde.")
            outcomes[role] = _serve(ROLES[role], {"op": "restart", "mode": "reset"}, found, False, nullcontext, deadline,
                                    states)
        except BairdError as exc:
            log.warning("restart of the %s board refused: %s", role, exc)
            outcomes[role] = exc
        except (OSError, ValueError) as exc:
            log.warning("restart of the %s board without answer: %r", role, exc)
            outcomes[role] = BairdError("unavailable", "Sin respuesta de la placa USB.")
    if any(not isinstance(outcome, BairdError) for outcome in outcomes.values()):
        _quiet["until"] = monotonic() + QUIET_S
    return outcomes


def mouse_request(action=None, x=None, y=None, *, dispatch_guard=nullcontext):
    if action is None:
        return _request(MOUSE_PROTOCOL, None)
    if action not in ("move", "click") or not all(isinstance(v, (float, int)) and 0 <= v <= 1 for v in (x, y)):
        raise BairdError("invalid", "Elige un punto de la pantalla entre 0 y 1 en ambos ejes.")
    return _request(MOUSE_PROTOCOL, {"op": action, "x": round(x * 32767), "y": round(y * 32767)}, dispatch_guard)


def _discard_ports():
    global _idle_ports
    pool, _idle_ports = _idle_ports, None
    if pool:
        pool["timer"].cancel()
        pool["stack"].close()


def close_ports():
    with _lock:
        _discard_ports()


def _park_ports(opened, devices, connected):
    """Keep handles, never status or authorization. The caller holds _lock."""
    global _idle_ports
    if not connected or not all(getattr(port, "is_open", False) for _, port in connected):
        return

    def expire():
        with _lock:
            if _idle_ports is not None and _idle_ports["timer"] is timer:
                _discard_ports()

    timer = Timer(PORT_IDLE_S, expire)
    timer.daemon = True
    try:
        timer.start()
    except RuntimeError:
        return  # A completed input must not look unsuccessful if the process is exiting.
    _idle_ports = {"stack": opened.pop_all(), "devices": devices, "ports": connected,
                   "timer": timer, "until": monotonic() + PORT_IDLE_S}


def _scan(opened, serial, list_ports):
    """Enumerate and identify every board, even on an already open port."""
    global _idle_ports
    found = {PROTOCOL: [], MOUSE_PROTOCOL: []}
    silent = False
    connected = []
    blocked = []
    present = set()
    candidates = [p for p in list_ports.comports() if (p.vid, p.pid) == BOARD]
    devices = sorted((p.device, getattr(p, "hwid", "")) for p in candidates)
    pool = _idle_ports
    if pool and (devices != pool["devices"] or monotonic() >= pool["until"]):
        _discard_ports()
        pool = None
    if pool:
        _idle_ports = None
        pool["timer"].cancel()
        connected = pool["ports"]
        # Transfer ownership without nesting a new ExitStack for every keystroke.
        pool["stack"].pop_all()
        for _, port in connected:
            opened.push(port)
    for candidate in candidates:
        present.add(candidate.device)
        if pool:
            continue
        try:
            port = opened.enter_context(_open(serial, candidate.device))
            connected.append((candidate.device, port))
        except _Blocked:
            blocked.append(candidate.device)
        except (OSError, ValueError):
            silent = True
    for device in [device for device in _blocked if device not in present]:
        del _blocked[device]
    if connected and not pool:
        sleep(0.06)  # All open devices observe DTR during the same settling interval.
    for device, port in connected:
        try:
            if pool:
                port.timeout = 1.5  # A write can set this to 45 seconds. Never use that for a probe.
            status = _exchange(port, {"op": "status"})
        except (OSError, ValueError):
            if pool:
                raise _Retry()  # No input has been dispatched. Reopen on a stale handle.
            silent = True
            continue
        reported = status.get("protocol")
        if isinstance(reported, str) and reported in found:
            found[reported].append((port, status, device))
            _port_roles[device] = next(role for role in ROLES if ROLES[role] == reported)
    return found, silent, blocked, devices, connected


def _drives():
    """The drive of each board, told apart by the role written in its settings."""
    if sys.platform != "win32":
        return {}
    import ctypes
    kernel = ctypes.windll.kernel32

    def look():
        found = {}
        present = kernel.GetLogicalDrives()
        for index in range(26):
            root = chr(65 + index) + ":\\"
            if not present >> index & 1 or kernel.GetDriveTypeW(root) != 2:  # Removable drives only.
                continue
            try:
                settings = Path(root, "settings.toml").read_text("utf-8", "replace")
                match = re.search(r'BAIRD_HID_ROLE\s*=\s*"(\w+)"', settings)
                if match and match[1] in ROLES and Path(root, "code.py").is_file():
                    found[match[1]] = Path(root)
            except OSError:
                continue
        return found

    now = monotonic()
    waiting = _drive_cache["thread"]
    if (waiting is not None and waiting.is_alive()) or (
            _drive_cache["at"] is not None and now - _drive_cache["at"] < DRIVES_FOR_S):
        return _drive_cache["found"]
    try:
        found = _bounded(look, DRIVE_WAIT_S)
        _drive_cache.update(at=now, found=found, thread=None)
    except _Blocked as exc:
        _drive_cache.update(at=now, found={}, thread=exc.thread)
    except OSError:
        _drive_cache.update(at=now, found={}, thread=None)
    return _drive_cache["found"]


def _restart_by_drive(role):
    """Ask a board to restart through its drive, the way in that is left when its serial port is blocked."""
    root = _drives().get(role)
    if root is None:
        log.warning("%s board: no drive to ask for a restart", role)
        return False

    def leave():
        with open(root / NOTE, "w", encoding="ascii") as note:
            note.write(str(time_ns()))
            note.flush()
            os.fsync(note.fileno())

    try:
        _bounded(leave, DRIVE_WAIT_S)
    except OSError as exc:
        log.warning("%s board: its drive %s did not take the restart: %r", role, root, exc)
        return False
    _healed[role] = monotonic() + HEAL_EVERY_S
    _quiet["until"] = monotonic() + QUIET_S
    _blocked.clear()  # The board comes back as a new device: its port is tried again.
    log.warning("%s board: restart asked through its drive %s", role, root)
    return True


def _heal(states):
    """Restart by itself a board whose serial port has been blocked for a while."""
    now = monotonic()
    if not _blocked or any(now - since < HEAL_AFTER_S for _, since in _blocked.values()):
        return
    for role, state in states.items():
        if state.get("deaf") and now >= _healed.get(role, now):
            _healed[role] = now + HEAL_RETRY_S  # A restart that was asked for moves this to the next period.
            _restart_by_drive(role)


def _usb_failures():
    """How many USB devices Windows has detected and could not identify: powered, but not answering."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("ClassGuid", ctypes.c_byte * 16), ("DevInst", wintypes.DWORD),
                    ("Reserved", ctypes.c_void_p)]

    api = ctypes.WinDLL("setupapi")
    api.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    api.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    api.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Info)]
    api.SetupDiGetDeviceInstanceIdW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Info), wintypes.LPWSTR, wintypes.DWORD,
                                                ctypes.POINTER(wintypes.DWORD)]
    api.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    devices = api.SetupDiGetClassDevsW(None, "USB", None, 0x02 | 0x04)  # Present devices of every class.
    if devices in (None, ctypes.c_void_p(-1).value):
        return 0
    try:
        failures = index = 0
        info = Info(cbSize=ctypes.sizeof(Info))
        name = ctypes.create_unicode_buffer(256)
        while api.SetupDiEnumDeviceInfo(devices, index, ctypes.byref(info)):
            index += 1
            if api.SetupDiGetDeviceInstanceIdW(devices, ctypes.byref(info), name, 256, None):
                failures += name.value.upper().startswith("USB\\VID_0000&PID_000")
        return failures
    finally:
        api.SetupDiDestroyDeviceInfoList(devices)


def _states(found, silent, blocked=()):
    result = {}
    for role, expected in ROLES.items():
        boards = found[expected]
        if len(boards) == 1:
            _, status, device = boards[0]
            result[role] = {**status, "usb": True, "port": device}
        elif boards:
            result[role] = {"error": "Hay dos placas con la misma función."}
        elif silent:
            result[role] = {"error": "Una placa USB no responde."}
        else:
            result[role] = {"usb": False, "paired": False}
    missing = [state for state in result.values() if state.get("usb") is False]
    if blocked and missing:
        # A port that does not open belongs to a board that is still on USB: the one that last answered there.
        unknown = []
        for device in blocked:
            state = result.get(_port_roles.get(device))
            if state is None:
                unknown.append(device)
            elif state.get("usb") is False:
                state.update(usb=True, stuck=True, deaf=True, port=device)
        left = [role for role, state in result.items() if state.get("usb") is False]
        if unknown and left:
            # A port nobody has answered on yet. The drives say which boards are on USB.
            drives = _drives() if len(left) > len(unknown) else {}
            for role in left:
                if not drives or role in drives:
                    result[role].update(usb=True, stuck=True, deaf=True, port=unknown[0] if len(unknown) == 1 else None)
        missing = [state for state in missing if not state.get("deaf")]
    try:
        if missing and _usb_failures():
            # A board with power whose USB port does not answer looks unplugged to the serial scan.
            for state in missing:
                state["stuck"] = True
    except OSError:
        pass
    return result


def _note(states):
    """Leave every change of a board's state in the log, so a lost link can be explained afterwards."""
    for role, state in states.items():
        before = _seen.get(role, {})
        watched = {key: state[key] for key in _WATCHED if key in state}
        if role not in _seen or watched != {key: before[key] for key in _WATCHED if key in before}:
            worse = "error" in state or not state.get("usb") or any(
                key in before and state.get(key, 0) > before[key] for key in ("drops", "faults"))
            log.log(logging.WARNING if worse else logging.INFO, "%s board: %s", role,
                    json.dumps({**watched, "uptime_s": state.get("uptime_s")}, ensure_ascii=False))
        _seen[role] = state


@contextmanager
def input_target(svc):
    with svc.sources.lock, svc.copilot.input_session() as session:
        source = svc.sources.status()
        if source["mode"] != "hdmi":
            raise BairdError("source_mismatch", "Selecciona la fuente HDMI en Baird.", status=409)
        yield session, source.get("revision")


@contextmanager
def input_sequence():
    """Reserve input across visual checks, leaving status and device switches available."""
    global _sequence_owner
    with _lock:
        if _sequence_owner is not None:
            raise BairdError("busy", "Ya hay una acción de control en curso.")
        _sequence_owner = get_ident()
    try:
        yield
    finally:
        with _lock:
            _sequence_owner = None


def _request(protocol, packet, dispatch_guard=nullcontext):
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as exc:
        raise BairdError("unavailable", "Instala pyserial en el entorno de Baird para conectar la placa.") from exc
    reading = protocol is None and packet is None
    if _quiet["until"] and (wait := _quiet["until"] - monotonic()) > 0:
        if reading and _seen:
            # Boards that are restarting are left alone: the last state read stands until they are back.
            return {role: {**state, "busy": True} for role, state in _seen.items()}
        sleep(min(wait, QUIET_S))
    if not _lock.acquire(timeout=3.5 if protocol else 1):
        if reading and _seen:
            # A long write holds the boards: the last state read is still the best answer.
            return {role: {**state, "busy": True} for role, state in _seen.items()}
        raise BairdError("busy", "Baird está usando las placas USB.")
    try:
        if packet and packet["op"] in ("text", "keys", "move", "click") and _sequence_owner not in (None, get_ident()):
            raise BairdError("busy", "Hay una acción de control en curso.")
        deadline = monotonic() + LINK_WAIT_S
        rescan = packet is None  # A read asks a silent board once more. A write waits for it until the deadline.
        while True:
            try:
                with ExitStack() as opened:
                    found, silent, blocked, devices, connected = _scan(opened, serial, list_ports)
                    states = _states(found, silent, blocked)
                    if silent and rescan:
                        rescan = False
                        raise _Retry()
                    _note(states)
                    _heal(states)
                    if reading:
                        result = states
                    elif protocol is None:
                        return _restart_all(packet, found, silent, deadline, states)
                    else:
                        result = _serve(protocol, packet, found, silent, dispatch_guard, deadline, states)
                    if (not silent and not blocked and sum(map(len, found.values())) == len(connected)
                            and (not packet or packet["op"] in ("text", "keys", "move", "click"))):
                        _park_ports(opened, devices, connected)
                    return result
            except _Retry:
                sleep(0.25)
    except BairdError as exc:
        if packet is not None:
            log.warning("%s refused: %s", packet["op"], exc)
        raise
    except (OSError, ValueError) as exc:
        log.warning("%s without answer: %r", packet["op"] if packet else "status", exc)
        raise BairdError("unavailable", "Sin respuesta de la placa USB. Comprueba el puerto y el texto recibido.") from exc
    finally:
        _lock.release()


def _serve(protocol, packet, found, silent, dispatch_guard, deadline, states):
    matches = found[protocol]
    if len(matches) > 1:
        raise BairdError("conflict", "Hay dos placas con la misma función. Selecciona una desconectando la otra.")
    if not matches:
        if silent:
            if packet is not None and monotonic() < deadline:
                raise _Retry()  # A board that is restarting answers again within seconds.
            raise BairdError("unavailable", "Una placa USB no responde.")
        state = states[next(role for role in ROLES if ROLES[role] == protocol)]
        if packet is not None:
            if state.get("deaf"):
                raise BairdError("unavailable", "El puerto USB de la placa no responde. Baird la reinicia sola; "
                                                "repite en unos segundos o pulsa Reconectar.")
            if state.get("stuck"):
                raise BairdError("no_device", "La placa tiene corriente pero su USB no responde. Se reinicia sola en "
                                              "menos de un minuto; si no vuelve, desenchúfala y vuelve a enchufarla.")
            raise BairdError("no_device", "Conecta la placa correspondiente por USB al PC de Baird.")
        return state
    port, status, device = matches[0]
    if packet is None:
        return {**status, "usb": True, "port": device}
    if packet["op"] == "set_enabled":
        if "enabled" not in status:
            raise BairdError("unavailable", "Actualiza el firmware de esta placa para usar el interruptor.")
        reply = _exchange(port, {**packet, "protocol": protocol})
        if reply.get("protocol") != protocol or reply.get("enabled") is not packet["enabled"]:
            raise BairdError("failed", "La placa no ha confirmado el cambio.")
        return {**reply, "usb": True, "port": device}
    if packet["op"] == "restart":
        reply = _exchange(port, {**packet, "protocol": protocol})
        if "restarting" not in reply:
            raise BairdError("unavailable", "Actualiza el firmware de esta placa para reiniciarla desde Baird.")
        return {**reply, "usb": True, "port": device}
    while True:
        if status.get("enabled") is False:
            raise BairdError("conflict", "El dispositivo está desactivado en Baird.")
        if status.get("ready", status.get("paired")):
            break
        if monotonic() >= deadline:
            raise BairdError("conflict", "Sin enlace Bluetooth con el equipo de destino. Comprueba su Bluetooth o "
                                         "empareja el dispositivo.")
        sleep(0.25)  # Nothing has been sent yet: a link that just dropped gets time to return.
        status = _exchange(port, {"op": "status"})
    if packet["op"] == "keys" and status.get("firmware", 0) < KEYS_FIRMWARE:
        raise BairdError("unavailable", "Actualiza el firmware de la placa del teclado para enviar atajos.")
    port.timeout = 45
    reply = _exchange(port, {**packet, "protocol": protocol}, dispatch_guard)
    if packet["op"] == "keys":
        if reply.get("pressed") == len(packet["combos"]) and "error" not in reply:
            return reply
        if reply.get("error") in ("key", "character"):
            raise BairdError("invalid", "La placa no conoce una de las teclas, o ese carácter no tiene tecla en español "
                                        "de España.")
        if reply.get("error") == "invalid":
            raise BairdError("invalid", "Atajo no válido: como mucho seis teclas además de los modificadores.")
        raise BairdError("failed", "Atajo interrumpido. Comprueba la pantalla antes de repetir.",
                         pressed=reply.get("pressed", 0))
    if protocol == MOUSE_PROTOCOL:
        if reply == {"action": packet["op"], "x": packet["x"], "y": packet["y"]}:
            return reply
        if packet["op"] == "move" and "error" in reply and monotonic() < deadline:
            raise _Retry()  # Moving to the same point twice is harmless. A click is never repeated.
        raise BairdError("failed", "Movimiento o clic sin confirmar. Comprueba el puntero antes de repetir.")
    if reply.get("sent") == len(packet["text"]) and "error" not in reply:
        return reply
    if reply.get("error") == "character":
        raise BairdError("invalid", "El texto contiene un carácter sin tecla en español de España.")
    raise BairdError("failed", "Envío interrumpido. Comprueba el texto recibido antes de repetir.")
