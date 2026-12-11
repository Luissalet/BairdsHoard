"""Exercise the same look, mark, tracking, overlay and lifecycle as live guidance."""
import json

import cv2
import numpy as np
import pytest

from baird_hoard.copilot_tracking import HEIGHT, WIDTH
from baird_hoard.errors import BairdError
from baird_hoard.overlay import OverlayDisplay, render_frame
from .test_copilot_unit import rig, run


def picture(*buttons):
    image = np.full((HEIGHT, WIDTH, 3), 225, dtype=np.uint8)
    button = np.full((40, 100, 3), (145, 60, 35), dtype=np.uint8)
    cv2.putText(button, "GO", (34, 28), cv2.FONT_HERSHEY_SIMPLEX, .75, (255, 255, 255), 2)
    cv2.circle(button, (16, 20), 8, (255, 255, 255), thickness=2)
    for x, y, scale in buttons:
        w, h = round(100 * scale), round(40 * scale)
        image[y:y+h, x:x+w] = cv2.resize(button, (w, h))
    return image


def look(cp, image):
    cp.library.grab_jpeg = lambda *_: (cv2.imencode(".jpg", image)[1].tobytes(), image.shape[1], image.shape[0])
    return cp.look()["look"]


def step(cp, image):
    cp.t.now += .2
    cp._visual._frame = (cp._visual._seq + 1, image.tobytes(), cp.t.now)
    cp._visual._seq += 1
    cp._tick()
    assert cp.status()["session"] == "active"
    return cp.status()["tracking"][0]


def test_follows_twenty_moves_zoom_and_recovery_with_no_wrong_marker(rig):
    ref = look(rig, picture((50, 20, 1)))
    look(rig, picture())  # another look must not replace the chosen reference
    result = rig.show({"marks": [{"box": [50, 20, 100, 40], "track": ref}, {"click": [20, 30]}]})
    assert result["tracking"][0]["status"] == "waiting" and result["ends_on"] == "manual"
    display = OverlayDisplay("demo", 0, 0, WIDTH, HEIGHT)

    def overlay():
        return render_frame(display, 96, rig.state()["session"], "es")

    assert len(overlay().marks) == 1
    for i in range(20):
        x, y = (73*i) % 500, (57*i) % 300
        scale = (1, .8, .9, 1.1, 1.25)[i % 5]
        track = step(rig, picture((x, y, scale)))
        assert track["status"] == "following"
        assert overlay().marks[0].box == (x, y, x + round(100*scale), y + round(40*scale))
        assert len(overlay().marks) == 2

    assert step(rig, picture((16, 10, 1), (250, 140, 1)))["status"] == "ambiguous"
    assert len(overlay().marks) == 1 and "Varias" in overlay().mode
    assert step(rig, picture())["status"] == "missing"
    assert len(overlay().marks) == 1 and "oculta" in overlay().mode
    altered = picture((50, 20, 1))
    altered[20:60, 80:150] = (145, 60, 35)
    cv2.putText(altered, "CO", (84, 48), cv2.FONT_HERSHEY_SIMPLEX, .75, (255, 255, 255), 2)
    assert step(rig, altered)["status"] == "missing"  # only one changed letter
    occluded = picture((50, 20, 1))
    occluded[20:60, 50:66] = 225
    assert step(rig, occluded)["status"] == "missing"
    assert step(rig, picture((400, 180, 1)))["status"] == "following"
    assert overlay().marks[0].box == (400, 180, 500, 220)
    assert "_template" not in json.dumps(rig.state())
    run(rig, 1.2)
    assert len(overlay().marks) == 1 and rig.status()["tracking"][0]["status"] == "waiting"
    run(rig, 7)
    assert any(e["event"] == "anchor_missing" for e in rig.wait(0, look="never")["events"])
    rig.clear_looks()
    assert step(rig, picture((400, 180, 1)))["status"] == "expired"
    assert len(overlay().marks) == 1


def test_references_are_validated_without_replacing_the_previous_step(rig):
    ref = look(rig, picture((100, 80, 1)))
    rig.show({"say": "Still here"})
    for rect, name in (([100, 80], ref), ([0, 0, 80, 60], ref), ([99, 80, 4, 4], ref),
                       ([-5, 80, 100, 40], ref), ([100, 80, 100, 40], "expired"), ([100, 80, 100, 40], True)):
        with pytest.raises(BairdError):
            rig.show({"marks": [{"box": rect, "track": name}]})
        assert rig.status()["say"] == "Still here"


def test_rewind_and_replacement_do_not_replay_stale_coordinates(rig, monkeypatch):
    ref = look(rig, picture((50, 20, 1)))
    rig.show({"steps": [{"marks": [{"click": [50, 20, 100, 40], "track": ref}]}, "Next"]})
    step(rig, picture((415, 150, 1)))
    mark = rig.state()["session"]["step"]["marks"][0]
    assert mark["box"] is None and mark["x"] == pytest.approx(465/WIDTH)
    rig.user("next")
    rig.user("back")
    assert rig.status()["tracking"][0]["box"] is None
    assert rig.state()["session"]["step"]["marks"][0]["x"] is None

    def replace(*_):
        rig.show({"say": "New"})
        return "following", [0, 0, .1, .1]

    monkeypatch.setattr("baird_hoard.copilot_tracking.locate", replace)
    rig._visual._frame = (101, picture().tobytes(), rig.t.now)
    rig._tick()
    assert rig.status()["say"] == "New" and "tracking" not in rig.status()

def test_zoomed_reference_is_normalized_to_full_picture(rig):
    image = picture((370, 220, 1))[180:, 320:]
    rig.library.grab_jpeg = lambda *_: (cv2.imencode(".jpg", image)[1].tobytes(), 320, 180)
    ref = rig.look(region=[960, 540, 960, 540])["look"]
    rig.show({"marks": [{"right": [50, 40, 100, 40], "track": ref}]})
    assert step(rig, picture((20, 50, 1)))["box"] == pytest.approx([20/WIDTH, 50/HEIGHT, 100/WIDTH, 40/HEIGHT])
