from threading import Event
from time import monotonic

import pytest

from baird_hoard.errors import BairdError
from baird_hoard.mouse_routines import MouseRoutine, MouseRoutines, RoutineStart


def plan(interval=.08, delay=.02):
    return MouseRoutine(name="Demo", interval_s=interval, steps=[
        {"action": "move", "x": .2, "y": .3},
        {"action": "click", "x": .7, "y": .8, "delay_s": delay},
    ])


def test_repeat_order_timing_and_persistence(tmp_path):
    sent = []
    twice = Event()

    def send(action, x, y, *, dispatch_guard):
        with dispatch_guard():
            sent.append((action, x, y, monotonic()))
            if len(sent) >= 4:
                twice.set()

    path = tmp_path / "routines.json"
    routines = MouseRoutines(path, send)
    routines.save(plan())
    assert sent == []
    routines.start(RoutineStart(name="Demo"))
    try:
        assert twice.wait(3)
    finally:
        routines.close()
    assert [entry[:3] for entry in sent[:4]] == [("move", .2, .3), ("click", .7, .8)] * 2
    assert sent[1][3] - sent[0][3] >= .018
    assert sent[2][3] - sent[0][3] >= .075
    assert routines.status()["run"]["state"] == "stopped"
    restarted = MouseRoutines(path, send)
    assert restarted.status()["routines"] == [plan().model_dump()]
    assert restarted.status()["run"]["state"] == "idle"


def test_stop_during_handshake_prevents_dispatch(tmp_path):
    probing, ready = Event(), Event()
    sent = []

    def send(action, x, y, *, dispatch_guard):
        probing.set()
        assert ready.wait(2)
        with dispatch_guard():
            sent.append(action)

    routines = MouseRoutines(tmp_path / "routines.json", send)
    routines.save(plan())
    routines.start(RoutineStart(name="Demo"))
    assert probing.wait(2)
    routines.stop()
    try:
        with pytest.raises(BairdError, match="marcha"):
            routines.start(RoutineStart(name="Demo"))
    finally:
        ready.set()
        routines.close()
    assert sent == []
    assert routines.status()["run"]["cycles"] == 0


def test_error_stops_without_retry(tmp_path):
    sent = []

    def send(action, x, y, *, dispatch_guard):
        sent.append(action)
        raise BairdError("no_device", "Sin ratón")

    routines = MouseRoutines(tmp_path / "routines.json", send)
    routines.save(plan())
    routines.start(RoutineStart(name="Demo"))
    routines.worker.join(2)
    assert sent == ["move"]
    assert routines.status()["run"] == {"state": "error", "name": "Demo", "step": 1, "cycles": 0, "error": "Sin ratón"}
