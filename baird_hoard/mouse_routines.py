"""Saved sequences of Bluetooth mouse and keyboard actions, run by Baird."""
from contextlib import contextmanager
from pathlib import Path
from threading import Event, RLock, Thread, TIMEOUT_MAX
from time import monotonic
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from .errors import BairdError
from .hoard_link.atomic import read_json, write_json_atomic
from .keyboard import keyboard_request, mouse_request


class MousePoint(BaseModel):
    x: float = Field(ge=0, le=1, allow_inf_nan=False, description="Horizontal fraction of the full destination screen, left to right.")
    y: float = Field(ge=0, le=1, allow_inf_nan=False, description="Vertical fraction of the full destination screen, top to bottom.")


class TimedStep(BaseModel):
    delay_s: float = Field(default=0, ge=0, le=TIMEOUT_MAX, description="Seconds to wait before this step.")


class MouseStep(MousePoint, TimedStep):
    action: Literal["move", "click"]


class TextStep(TimedStep):
    action: Literal["text"]
    text: str = Field(min_length=1, max_length=240)

    @field_validator("text")
    @classmethod
    def printable(cls, text):
        if not text.isprintable():
            raise ValueError("Cada paso de texto admite una línea de caracteres imprimibles.")
        return text


class RoutineName(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class MouseRoutine(RoutineName):
    steps: list[Annotated[MouseStep | TextStep, Field(discriminator="action")]] = Field(min_length=1)
    interval_s: float = Field(gt=0, le=TIMEOUT_MAX, description="Seconds between cycle starts. Cycles never overlap.")


class RoutineStart(RoutineName):
    repeat: bool = True


class _Stopped(Exception):
    pass


class MouseRoutines:
    def __init__(self, path: Path, send=mouse_request):
        self.path = path
        self.send = send
        self.lock = RLock()
        self.saved = read_json(path, {})
        self.worker: Thread | None = None
        self.cancel = Event()
        self.run = {"state": "idle", "name": "", "step": 0, "cycles": 0, "error": ""}

    def status(self):
        with self.lock:
            return {"routines": list(self.saved.values()), "run": self.run.copy()}

    def save(self, routine: MouseRoutine):
        with self.lock:
            saved = {**self.saved, routine.name: routine.model_dump()}
            write_json_atomic(self.path, saved)
            self.saved = saved
            return self.status()

    def start(self, args: RoutineStart):
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise BairdError("busy", "Ya hay una secuencia en marcha.")
            if args.name not in self.saved:
                raise BairdError("not_found", "Secuencia desconocida.")
            routine = MouseRoutine.model_validate(self.saved[args.name])
            self.cancel.clear()
            self.run = {"state": "running", "name": args.name, "step": 0, "cycles": 0, "error": ""}
            self.worker = Thread(target=self._play, args=(routine, args.repeat), daemon=True, name="baird-mouse-routine")
            self.worker.start()
            return self.status()

    def stop(self):
        with self.lock:
            if self.run["state"] == "running":
                self.run["state"] = "stopping"
                self.cancel.set()
            return self.status()

    def close(self):
        self.stop()
        if self.worker:
            self.worker.join()

    @contextmanager
    def _dispatch_guard(self):
        # A USB status probe can still be in flight when the user presses Stop.
        with self.lock:
            if self.cancel.is_set():
                raise _Stopped()
            yield

    def _play(self, routine, repeat):
        state = "stopped"
        error = ""
        try:
            while not self.cancel.is_set():
                started = monotonic()
                for index, step in enumerate(routine.steps, 1):
                    with self.lock:
                        self.run["step"] = index
                    if self.cancel.wait(step.delay_s):
                        return
                    if isinstance(step, TextStep):
                        keyboard_request(step.text, dispatch_guard=self._dispatch_guard)
                    else:
                        self.send(step.action, step.x, step.y, dispatch_guard=self._dispatch_guard)
                with self.lock:
                    self.run["cycles"] += 1
                if not repeat:
                    state = "completed"
                    break
                self.cancel.wait(max(0, routine.interval_s - (monotonic() - started)))
        except _Stopped:
            pass
        except Exception as exc:
            state, error = "error", str(exc)
        finally:
            with self.lock:
                self.run.update(state=state, error=error)
