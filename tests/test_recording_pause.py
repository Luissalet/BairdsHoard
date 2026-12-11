"""Pause a recording without retaining the paused interval or dropping either track."""

from __future__ import annotations

import json
import shutil
import subprocess
from contextlib import contextmanager

import pytest

from baird_hoard.capture import NO_WINDOW
from baird_hoard.config import Config, Settings
from baird_hoard.errors import BairdError
from baird_hoard.media import Library
from baird_hoard.tsbuf import TsBuffer

from .conftest import FFMPEG
from .test_monitor_source import make_small_transport, wait_until


class Engine:
    def __init__(self, buffer):
        self.buffer = buffer
        self.listener = None
        self.demands = set()
        self.encoder = "test"

    def add_listener(self, callback):
        self.listener = callback

    @contextmanager
    def request(self):
        yield

    def wait_for_picture(self):
        self.require_picture()

    def require_picture(self):
        assert self.buffer.latest()[1]

    def snapshot(self):
        return {"encoder": self.encoder}

    def set_demand(self, who, on):
        self.demands.add(who) if on else self.demands.discard(who)

    def feed(self, data):
        aligned, offsets = self.buffer.feed(data)
        self.listener(aligned, offsets, self.buffer.bytes_total)


@pytest.fixture
def recording(tmp_path):
    ffprobe = shutil.which("ffprobe")
    if not FFMPEG or not ffprobe:
        pytest.skip("ffmpeg and ffprobe needed")
    payload = make_small_transport(tmp_path / "pattern.ts", microphone=True, seconds=5.5)
    probe = TsBuffer()
    _, starts = probe.feed(payload)
    assert len(starts) == 6
    config = Config(data_dir=tmp_path / "profile", isolated_instance=True, background=False)
    config.work_dir.mkdir(parents=True)
    buffer = TsBuffer()
    engine = Engine(buffer)
    library = Library(config, Settings(config.settings_path, isolated_instance=True), buffer, engine, FFMPEG, ffprobe)
    return library.recorder, engine, payload, starts, ffprobe


def test_video_look_keeps_the_visible_frame_between_samples_and_until_eof(recording):
    rec, *_ = recording
    path = rec.lib.folder / "screen.mp4"
    subprocess.run([FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=2:duration=2",
                    "-c:v", "libx264", str(path)], creationflags=NO_WINDOW, check=True, timeout=15)
    first = rec.lib.image_for_model(path)
    assert rec.lib.image_for_model(path, at_seconds=0.49) == first
    assert rec.lib.image_for_model(path, at_seconds=0.5) != first
    assert rec.lib.image_for_model(path, at_seconds=1.99) == rec.lib.image_for_model(path, at_seconds=1.5)
    with pytest.raises(BairdError, match="beyond the end"):
        rec.lib.image_for_model(path, at_seconds=2)


def test_pause_resume_keeps_two_tracks_and_skips_the_paused_gops(recording):
    rec, engine, payload, starts, ffprobe = recording
    engine.feed(payload[:starts[1]])
    active = rec.start()
    assert active["state"] == "recording" and active["can_pause"]
    assert engine.demands == {"recording"}

    paused = rec.pause(target=active["target"])
    assert paused["state"] == "paused" and not engine.demands
    assert rec.pause() == paused
    engine.feed(payload[starts[1]:starts[3]])
    assert rec.status()["bytes"] == paused["bytes"]
    assert rec.status()["seconds"] == paused["seconds"]

    with pytest.raises(BairdError, match="This recording already ended"):
        rec.resume(target="obsolete.mp4")
    assert rec.resume(target=active["target"])["state"] == "recording"
    assert rec.status()["bytes"] == paused["bytes"]
    engine.feed(payload[starts[3]:])
    assert engine.demands == {"recording"} and rec.status()["bytes"] > paused["bytes"]
    rec.stop(target=active["target"])
    result = wait_until(lambda: rec.status()["last"] if rec.state == "idle" else None)
    assert result["name"] == active["target"] and "error" not in result

    data = json.loads(subprocess.check_output(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", result["path"]],
        creationflags=NO_WINDOW, timeout=10,
    ))
    video, system, mic = data["streams"]
    assert video["codec_name"] == "h264" and int(video["nb_frames"]) == 105
    assert [(a["codec_name"], a["channels"]) for a in (system, mic)] == [("aac", 2)] * 2
    assert float(data["format"]["duration"]) == pytest.approx(3.5, abs=0.2)
    assert len(list(rec.lib.config.work_dir.glob("rec-*"))) == 0


def test_paused_recording_is_saved_if_source_changes(recording):
    rec, engine, payload, starts, _ = recording
    engine.feed(payload[:starts[1]])
    name = rec.start()["target"]
    rec.pause()
    rec.source_changed()
    saved = wait_until(lambda: rec.status()["last"] if rec.state == "idle" else None)
    assert saved["name"] == name and "error" not in saved
    assert not engine.demands
    with pytest.raises(BairdError, match="There is no paused recording"):
        rec.resume()


@pytest.mark.parametrize(("interval", "fallback"), [(1, False), (2, False), (10, False), (2, True)])
def test_interval_recording_only_stores_sampled_video(recording, interval, fallback, monkeypatch):
    rec, engine, payload, starts, ffprobe = recording
    if fallback:
        monkeypatch.setattr(rec._codecs, "has_encoder", lambda name: False)
    expected_codec = "av1" if rec._codecs.has_encoder("libsvtav1") else "h264"
    engine.feed(payload[:starts[1]])
    active = rec.start(interval_seconds=interval)
    assert active["interval_seconds"] == interval
    engine.feed(payload[starts[1]:starts[2]])
    rec.pause()
    parts = list(rec.lib.config.work_dir.glob("rec-*"))
    assert len(parts) == 1 and parts[0].suffix == ".mp4"
    assert 0 < parts[0].stat().st_size < starts[2]
    engine.feed(payload[starts[2]:starts[3]])
    rec.resume()
    engine.feed(payload[starts[3]:])
    rec.stop()
    result = wait_until(lambda: rec.status()["last"] if rec.state == "idle" else None)
    assert result["audio"] is False and result["interval_seconds"] == interval
    data = json.loads(subprocess.check_output(
        [ffprobe, "-v", "error", "-show_streams", "-show_frames", "-of", "json", result["path"]],
        creationflags=NO_WINDOW, timeout=10,
    ))
    video, = data["streams"]
    assert video["codec_name"] == expected_codec
    assert (video["width"], video["height"]) == (160, 90)
    expected_count = (2 + interval - 1) // interval + (3 + interval - 1) // interval
    assert [float(f["best_effort_timestamp_time"]) for f in data["frames"]] == [
        i * interval for i in range(expected_count)
    ]
    assert not list(rec.lib.config.work_dir.glob("rec-*"))
    assert rec.lib.thumbnail(result["name"]).is_file()
    path = rec.lib.path_of(result["name"])
    first = rec.lib.image_for_model(path)
    assert rec.lib.image_for_model(path, at_seconds=interval - 0.1) == first
    assert rec.lib.image_for_model(path, at_seconds=interval) != first
