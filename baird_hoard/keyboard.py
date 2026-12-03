"""Identify the keyboard bridge by its USB profile and firmware handshake."""
import json
from contextlib import ExitStack, nullcontext
from threading import Lock
from time import sleep

from .errors import BairdError

PROTOCOL = "baird-keyboard/1"
MOUSE_PROTOCOL = "baird-mouse/1"
BOARD = (0x239A, 0x80B4)
_lock = Lock()


def _exchange(port, packet, dispatch_guard=nullcontext):
    frame = json.dumps(packet, ensure_ascii=False).encode("utf-8") + b"\n"
    with dispatch_guard():
        port.write(frame)
    reply = port.read_until(b"\n", 1024)
    if not reply.endswith(b"\n"):
        raise ValueError("Incomplete keyboard response")
    message = json.loads(reply)
    if not isinstance(message, dict):
        raise ValueError("Invalid keyboard response")
    return message


def keyboard_request(text=None, *, dispatch_guard=nullcontext):
    packet = {"op": "text", "text": text} if text is not None else None
    return _request(PROTOCOL, packet, dispatch_guard)


def input_status():
    return _request(None, None)


def set_input_enabled(role, enabled):
    protocol = {"keyboard": PROTOCOL, "mouse": MOUSE_PROTOCOL}[role]
    return _request(protocol, {"op": "set_enabled", "enabled": enabled})


def mouse_request(action=None, x=None, y=None, *, dispatch_guard=nullcontext):
    if action is None:
        return _request(MOUSE_PROTOCOL, None)
    if action not in ("move", "click") or not all(isinstance(v, (float, int)) and 0 <= v <= 1 for v in (x, y)):
        raise BairdError("invalid", "Elige un punto de la pantalla entre 0 y 1 en ambos ejes.")
    return _request(MOUSE_PROTOCOL, {"op": action, "x": round(x * 32767), "y": round(y * 32767)}, dispatch_guard)


def _request(protocol, packet, dispatch_guard=nullcontext):
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as exc:
        raise BairdError("unavailable", "Instala pyserial en el entorno de Baird para conectar la placa.") from exc
    if not _lock.acquire(timeout=3.5):
        raise BairdError("busy", "Baird está usando las placas USB.")
    try:
        ports = [p for p in list_ports.comports() if (p.vid, p.pid) == BOARD]
        with ExitStack() as opened:
            by_protocol = {PROTOCOL: [], MOUSE_PROTOCOL: []}
            unreadable = False
            connected = []
            for candidate in ports:
                try:
                    port = opened.enter_context(serial.Serial(candidate.device, 115200, timeout=1.5, write_timeout=2))
                    connected.append((candidate.device, port))
                except (OSError, ValueError):
                    unreadable = True
            if connected:
                sleep(0.06)  # All open devices observe DTR during the same settling interval.
            for device, port in connected:
                try:
                    status = _exchange(port, {"op": "status"})
                except (OSError, ValueError):
                    unreadable = True
                    continue
                reported = status.get("protocol")
                if isinstance(reported, str) and reported in by_protocol:
                    by_protocol[reported].append((port, status, device))
            if protocol is None:
                result = {}
                for role, expected in (("mouse", MOUSE_PROTOCOL), ("keyboard", PROTOCOL)):
                    found = by_protocol[expected]
                    if len(found) == 1:
                        _, status, device = found[0]
                        result[role] = {**status, "usb": True, "port": device}
                    elif found:
                        result[role] = {"error": "Hay dos placas con la misma función."}
                    elif unreadable:
                        result[role] = {"error": "Una placa USB no responde."}
                    else:
                        result[role] = {"usb": False, "paired": False}
                return result
            matches = by_protocol[protocol]
            if len(matches) > 1:
                raise BairdError("conflict", "Hay dos placas con la misma función. Selecciona una desconectando la otra.")
            if not matches:
                if unreadable:
                    raise BairdError("unavailable", "Una placa USB no responde.")
                if packet is not None:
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
            if status.get("enabled") is False:
                raise BairdError("conflict", "El dispositivo está desactivado en Baird.")
            if not status.get("paired"):
                raise BairdError("conflict", "Empareja el dispositivo en el equipo de destino.")
            port.timeout = 45
            reply = _exchange(port, {**packet, "protocol": protocol}, dispatch_guard)
            if protocol == MOUSE_PROTOCOL:
                if reply == {"action": packet["op"], "x": packet["x"], "y": packet["y"]}:
                    return reply
                raise BairdError("failed", "Movimiento o clic sin confirmar. Comprueba el puntero antes de repetir.")
            if reply.get("sent") == len(packet["text"]) and "error" not in reply:
                return reply
            if reply.get("error") == "character":
                raise BairdError("invalid", "El texto contiene un carácter sin tecla en español de España.")
            raise BairdError("failed", "Envío interrumpido. Comprueba el texto recibido antes de repetir.")
    except (OSError, ValueError, serial.SerialException) as exc:
        raise BairdError("unavailable", "Sin respuesta de la placa USB. Comprueba el puerto y el texto recibido.") from exc
    finally:
        _lock.release()
