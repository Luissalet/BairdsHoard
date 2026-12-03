"""Identify the keyboard bridge by its USB profile and firmware handshake."""
import json
from threading import Lock
from time import sleep

from .errors import BairdError

PROTOCOL = "baird-keyboard/1"
BOARD = (0x239A, 0x80B4)
_lock = Lock()


def _exchange(port, packet):
    frame = json.dumps(packet, ensure_ascii=False).encode("utf-8") + b"\n"
    port.write(frame)
    reply = port.read_until(b"\n", 1024)
    if not reply.endswith(b"\n"):
        raise ValueError("Incomplete keyboard response")
    message = json.loads(reply)
    if not isinstance(message, dict):
        raise ValueError("Invalid keyboard response")
    return message


def keyboard_request(text=None):
    try:
        import serial
        from serial.tools import list_ports
    except ImportError as exc:
        raise BairdError("unavailable", "Instala pyserial en el entorno de Baird para conectar la placa.") from exc
    if not _lock.acquire(blocking=False):
        raise BairdError("busy", "El teclado está ocupado.")
    try:
        ports = [p for p in list_ports.comports() if (p.vid, p.pid) == BOARD]
        if len(ports) > 1:
            raise BairdError("conflict", "Conecta solo la placa de teclado que quieras usar.")
        if not ports:
            if text is not None:
                raise BairdError("no_device", "Conecta la placa por USB al PC de Baird.")
            return {"usb": False, "paired": False}
        with serial.Serial(ports[0].device, 115200, timeout=1.5, write_timeout=2) as port:
            sleep(0.06)  # Let the device observe DTR before sending the first frame.
            status = _exchange(port, {"op": "status"})
            if status.get("protocol") != PROTOCOL:
                raise BairdError("no_device", "La placa no responde como teclado de Baird.")
            if text is None:
                return {**status, "usb": True, "port": ports[0].device}
            if not status.get("paired"):
                raise BairdError("conflict", "Empareja el teclado en el equipo de destino.")
            port.timeout = 45
            reply = _exchange(port, {"op": "text", "protocol": PROTOCOL, "text": text})
            if reply.get("sent") == len(text) and "error" not in reply:
                return reply
            if reply.get("error") == "character":
                raise BairdError("invalid", "El texto contiene un carácter sin tecla en español de España.")
            raise BairdError("failed", "Envío interrumpido. Comprueba el texto recibido antes de repetir.")
    except (OSError, ValueError, serial.SerialException) as exc:
        raise BairdError("unavailable", "Sin respuesta de la placa USB. Comprueba el puerto y el texto recibido.") from exc
    finally:
        _lock.release()
