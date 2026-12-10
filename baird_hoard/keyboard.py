"""Identify the keyboard bridge by its USB profile and firmware handshake."""
import json
import logging
import sys
from contextlib import ExitStack, nullcontext
from itertools import count
from threading import Lock
from time import monotonic, sleep

from .errors import BairdError

PROTOCOL = "baird-keyboard/1"
MOUSE_PROTOCOL = "baird-mouse/1"
BOARD = (0x239A, 0x80B4)
ROLES = {"mouse": MOUSE_PROTOCOL, "keyboard": PROTOCOL}
LINK_WAIT_S = 6.0  # A Bluetooth link that has just dropped is usually back within this time.
log = logging.getLogger("baird.input")
_lock = Lock()
_ids = count(1)
_seen = {}
_WATCHED = ("usb", "stuck", "port", "error", "firmware", "enabled", "connected", "paired", "drops", "faults", "fault",
            "reset", "usb_resets")


class _Retry(Exception):
    """Nothing was dispatched and the cause may pass: scan the boards again."""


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


def input_status():
    return _request(None, None)


def set_input_enabled(role, enabled):
    return _request(ROLES[role], {"op": "set_enabled", "enabled": enabled})


def restart_input(role):
    """Restart the whole board. Its USB port and its Bluetooth link return within a few seconds."""
    return _request(ROLES[role], {"op": "restart", "mode": "reset"})


def mouse_request(action=None, x=None, y=None, *, dispatch_guard=nullcontext):
    if action is None:
        return _request(MOUSE_PROTOCOL, None)
    if action not in ("move", "click") or not all(isinstance(v, (float, int)) and 0 <= v <= 1 for v in (x, y)):
        raise BairdError("invalid", "Elige un punto de la pantalla entre 0 y 1 en ambos ejes.")
    return _request(MOUSE_PROTOCOL, {"op": action, "x": round(x * 32767), "y": round(y * 32767)}, dispatch_guard)


def _scan(opened, serial, list_ports):
    """Open every board and ask each one what it is."""
    found = {PROTOCOL: [], MOUSE_PROTOCOL: []}
    silent = False
    connected = []
    for candidate in list_ports.comports():
        if (candidate.vid, candidate.pid) != BOARD:
            continue
        try:
            port = opened.enter_context(serial.Serial(candidate.device, 115200, timeout=1.5, write_timeout=2))
            connected.append((candidate.device, port))
        except (OSError, ValueError):
            silent = True
    if connected:
        sleep(0.06)  # All open devices observe DTR during the same settling interval.
    for device, port in connected:
        try:
            status = _exchange(port, {"op": "status"})
        except (OSError, ValueError):
            silent = True
            continue
        reported = status.get("protocol")
        if isinstance(reported, str) and reported in found:
            found[reported].append((port, status, device))
    return found, silent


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


def _states(found, silent):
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


def _request(protocol, packet, dispatch_guard=nullcontext):
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as exc:
        raise BairdError("unavailable", "Instala pyserial en el entorno de Baird para conectar la placa.") from exc
    if not _lock.acquire(timeout=3.5 if protocol else 1):
        if protocol is None and _seen:
            # A long write holds the boards: the last state read is still the best answer.
            return {role: {**state, "busy": True} for role, state in _seen.items()}
        raise BairdError("busy", "Baird está usando las placas USB.")
    try:
        deadline = monotonic() + LINK_WAIT_S
        rescan = packet is None  # A read asks a silent board once more. A write waits for it until the deadline.
        while True:
            try:
                with ExitStack() as opened:
                    found, silent = _scan(opened, serial, list_ports)
                    states = _states(found, silent)
                    if silent and rescan:
                        rescan = False
                        raise _Retry()
                    _note(states)
                    if protocol is None:
                        return states
                    return _serve(protocol, packet, found, silent, dispatch_guard, deadline)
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


def _serve(protocol, packet, found, silent, dispatch_guard, deadline):
    matches = found[protocol]
    if len(matches) > 1:
        raise BairdError("conflict", "Hay dos placas con la misma función. Selecciona una desconectando la otra.")
    if not matches:
        if silent:
            if packet is not None and monotonic() < deadline:
                raise _Retry()  # A board that is restarting answers again within seconds.
            raise BairdError("unavailable", "Una placa USB no responde.")
        if packet is not None:
            if _states(found, silent)[next(role for role in ROLES if ROLES[role] == protocol)].get("stuck"):
                raise BairdError("no_device", "La placa tiene corriente pero su USB no responde. Desenchúfala y "
                                              "vuelve a enchufarla.")
            raise BairdError("no_device", "Conecta la placa correspondiente por USB al PC de Baird.")
        return {"usb": False, "paired": False}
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
    port.timeout = 45
    reply = _exchange(port, {**packet, "protocol": protocol}, dispatch_guard)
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
