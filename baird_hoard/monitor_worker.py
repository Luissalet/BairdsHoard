"""Run the desktop and WASAPI producer, with one encoder per MPEG-TS session."""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from .errors import BairdError
from .monitor_input import AUDIO_RATE, AudioBlocks, AudioGrants, feed_samples
from .monitor_privacy import AcquisitionGate, BLOCK_CODES, CapturePolicy, configured_policy
from .monitor_source import DesktopMonitor, RESELECT, normalize_selection, selected_monitor, windows_inventory
from .native import NATIVE_DIR, NO_WINDOW, bind_to_app, csc_path
from .tsbuf import TsBuffer

FPS = 30
SOFTWARE = "libx264"
HARDWARE = {0x10DE: "h264_nvenc", 0x1002: "h264_amf", 0x8086: "h264_qsv"}
LAYOUT_POLL_S = 0.75
START_TIMEOUT_S = 9.0
TRANSPORT_FLUSH_S = 0.10
_EVENT_LOCK = threading.Lock()


class EncoderStartError(RuntimeError):
    """A producer failed before the first usable frame was exposed."""


def emit(kind: str, **data):
    with _EVENT_LOCK:
        sys.stderr.write(json.dumps({"event": kind, **data}, ensure_ascii=True) + "\n")
        sys.stderr.flush()


def encoder_order(monitor: DesktopMonitor, available: set[str]) -> list[str]:
    hardware = HARDWARE.get(monitor.vendor)
    return [hardware, SOFTWARE] if hardware in available else [SOFTWARE]


def available_encoders(ffmpeg: str) -> set[str]:
    # Listing compiled encoders does not initialize a GPU.
    res = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                         creationflags=NO_WINDOW, timeout=4, check=True)
    return {cols[1] for line in res.stdout.splitlines() if len(cols := line.split()) >= 2 and cols[0].startswith("V")}


def video_graph(monitor: DesktopMonitor, encoder: str) -> str:
    rotations = {2: "transpose=clock", 3: "hflip,vflip", 4: "transpose=cclock"}
    filters = ["[0:v]setpts=PTS-STARTPTS"]
    if monitor.rotation in rotations:
        filters.append(rotations[monitor.rotation])
    filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
    if encoder == SOFTWARE:
        filters.append("format=yuv420p")
    else:
        filters.extend(("format=nv12", "hwupload=extra_hw_frames=16"))
    return ",".join(filters) + "[desktop]"


def ffmpeg_command(ffmpeg: str, monitor: DesktopMonitor, encoder: str, microphone: bool, *,
                   video: str | None = None, device: bool = True) -> list[str]:
    """Build the common PCM/TS pipeline. The video graph is injectable for device-free tests."""
    graph = video or video_graph(monitor, encoder)
    if microphone:
        graph += (";[0:a]asplit=2[loop][voice];[loop]pan=stereo|c0=c0|c1=c1[system];"
                  "[voice]pan=stereo|c0=c2|c1=c3[mic]")
        audio = ["-map", "[system]", "-map", "[mic]", "-disposition:a:0", "default", "-disposition:a:1", "0"]
    else:
        audio = ["-map", "0:a:0"]
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-filter_complex_threads", "1"]
    if device and encoder != SOFTWARE:
        args += ["-init_hw_device", f"d3d11va=display:{monitor.adapter}"]
        if encoder == "h264_qsv":
            args += ["-init_hw_device", "qsv=encoder@display"]
        args += ["-filter_hw_device", "encoder" if encoder == "h264_qsv" else "display"]
    inputs = ["-f", "avi"] if video is None else ["-f", "s16le", "-ar", "48000", "-ac", "4" if microphone else "2"]
    cadence = ["-fps_mode", "passthrough", "-enc_time_base", f"1/{FPS}"] if video is None else ["-r", str(FPS)]
    args += [*inputs, "-i", "pipe:0",
             "-filter_complex", graph, "-map", "[desktop]", *audio, *cadence,
             "-c:v", encoder, "-g", str(FPS), "-bf", "0", "-force_key_frames", "expr:gte(t,n_forced)"]
    if encoder == SOFTWARE:
        args += ["-preset", "ultrafast", "-tune", "zerolatency", "-crf", "21", "-threads:v", "2",
                 "-sc_threshold", "0", "-keyint_min", str(FPS), "-profile:v", "high",
                 "-x264-params", "8x8dct=1:cabac=1"]
    else:
        args += ["-b:v", "8M", "-maxrate", "10M", "-bufsize", "5M"]
        if encoder == "h264_nvenc":
            args += ["-forced-idr", "1", "-preset", "p3", "-tune", "ll", "-zerolatency", "1", "-no-scenecut", "1"]
        elif encoder == "h264_amf":
            args += ["-forced_idr", "1", "-usage", "lowlatency", "-async_depth", "1"]
        else:
            args += ["-forced_idr", "1", "-async_depth", "1", "-adaptive_i", "0"]
    return [*args, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
            "-mpegts_flags", "+resend_headers", "-muxdelay", "0", "-muxpreload", "0", "-flush_packets", "1",
            "-f", "mpegts", "pipe:1"]


def audio_helper(work_dir: Path) -> Path:
    """Build the small Windows companion on demand with the compiler already used by Baird."""
    source = NATIVE_DIR / "bairdaudio.cs"
    work_dir.mkdir(parents=True, exist_ok=True)
    exe = work_dir / "bairdaudio.exe"
    if exe.is_file() and exe.stat().st_mtime >= source.stat().st_mtime:
        return exe
    compiler = csc_path()
    if compiler is None:
        raise RuntimeError("The Windows .NET Framework C# compiler is required for system audio capture.")
    next_exe = exe.with_suffix(f".{os.getpid()}.exe")
    try:
        proc = subprocess.run([str(compiler), "/nologo", "/optimize+", "/platform:x64",
                               f"/out:{next_exe}", str(source)], capture_output=True, text=True,
                              creationflags=NO_WINDOW, timeout=12)
        if proc.returncode != 0:
            raise RuntimeError((proc.stdout + proc.stderr)[-500:])
        os.replace(next_exe, exe)
    finally:
        next_exe.unlink(missing_ok=True)
    return exe


def _terminate(proc):
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)


def _drain(lines: BinaryIO, tail: deque, report_levels=False):
    for raw in lines:
        line = raw.decode("utf-8", "replace").strip()
        if report_levels and line.startswith('{"event":"levels"'):
            try:
                data = json.loads(line)
                emit("levels", audio_level=data["audio_level"], microphone_level=data["microphone_level"],
                     level_monotonic=data.get("level_monotonic", time.monotonic()))
                continue
            except (KeyError, ValueError):
                pass
        tail.append(line)


class EncoderAttempt:
    def __init__(self, audio, video, grants=None):
        self.audio = audio
        self.video = video
        self.stop = threading.Event()
        self.chunks = queue.Queue(maxsize=8)
        self.audio_errors = deque(maxlen=4)
        self.video_errors = deque(maxlen=4)
        self.grants = grants
        self.feed_error: Exception | None = None
        self.feeder: threading.Thread | None = None
        self.pcm: AudioBlocks | None = None
        self.readers = [
            threading.Thread(target=self._read, daemon=True),
            threading.Thread(target=_drain, args=(video.stderr, self.video_errors), daemon=True),
        ]
        if grants is None:
            self.readers.append(threading.Thread(target=_drain, args=(audio.stderr, self.audio_errors, True), daemon=True))
        for reader in self.readers:
            reader.start()

    def _read(self):
        try:
            while not self.stop.is_set():
                read = getattr(self.video.stdout, "read1", self.video.stdout.read)
                chunk = read(32768)
                while not self.stop.is_set():
                    try:
                        self.chunks.put(chunk, timeout=0.2)
                        break
                    except queue.Full:
                        pass
                if not chunk:
                    return
        except OSError:
            return

    def chunk(self, timeout: float) -> bytes | None:
        if self.grants is not None:
            self.grants.gate.check()
            if self.grants.failure is not None:
                raise self.grants.failure
        if self.feed_error is not None:
            raise self.feed_error
        if self.audio.poll() not in (None, 0):
            raise RuntimeError("System audio capture stopped. " + " ".join(self.audio_errors))
        try:
            return self.chunks.get(timeout=timeout)
        except queue.Empty:
            return b"" if self.video.poll() is not None else None

    def failure(self) -> str:
        return " ".join(self.video_errors)[-450:] or "The encoder did not deliver a complete key frame."

    def close(self):
        self.stop.set()
        for child in (self.video, self.audio):
            try:
                _terminate(child)
            except (OSError, subprocess.TimeoutExpired):
                pass  # The worker job closes remaining handles on exit.
        for reader in self.readers:
            reader.join(timeout=0.5)
        if self.feeder is not None:
            self.feeder.join()
        if self.pcm is not None:
            self.pcm.thread.join()
            self.audio.stdout.close()
        self.video.stdout.close()
        self.video.stderr.close()
        self.audio.stderr.close()

    def start_feeder(self, monitor, frames, dimensions, gate, microphone):
        channels = 4 if microphone else 2
        pcm = self.pcm = AudioBlocks(self.audio.stdout, AUDIO_RATE // FPS * channels * 2, self.stop)

        def feed():
            try:
                with self.video.stdin:
                    feed_samples(self.video.stdin, pcm, monitor, dimensions, frames, gate, self.stop, FPS, channels)
            except BrokenPipeError:
                pass  # The encoder stopped accepting input.
            except Exception as error:
                self.feed_error = error

        self.feeder = threading.Thread(target=feed, daemon=True)
        self.feeder.start()


@contextmanager
def open_encoder(audio_command: list[str], command: list[str]):
    audio = subprocess.Popen(audio_command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, bufsize=0, creationflags=NO_WINDOW)
    bind_to_app(audio)
    try:
        video = subprocess.Popen(command, stdin=audio.stdout, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, bufsize=0, creationflags=NO_WINDOW)
    except OSError:
        _terminate(audio)
        audio.stderr.close()
        raise
    finally:
        audio.stdout.close()
    bind_to_app(video)
    session = EncoderAttempt(audio, video)
    try:
        yield session
    finally:
        session.close()


@contextmanager
def open_guarded_encoder(audio_command, command, monitor, frames, dimensions, gate, microphone):
    gate.preflight()
    audio = subprocess.Popen(audio_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    bind_to_app(audio)
    try:
        video = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=NO_WINDOW)
    except BaseException:
        _terminate(audio)
        audio.stdin.close()
        audio.stdout.close()
        audio.stderr.close()
        raise
    bind_to_app(video)
    grants = AudioGrants(audio, gate)
    grants.on_levels = emit
    session = EncoderAttempt(audio, video, grants)
    try:
        session.start_feeder(monitor, frames, dimensions, gate, microphone)
        yield session
    finally:
        try:
            session.close()
        finally:
            for thread in grants.threads:
                thread.join()


def _same_output(expected: DesktopMonitor, resolve) -> None:
    if resolve() != expected:
        raise BairdError("monitor_reselect", RESELECT, status=409)


def stream_attempt(session, monitor: DesktopMonitor, encoder: str, resolve, stop, sink, event, gate=None) -> None:
    # Keep failed hardware attempts private. A retry starts an entirely new stream.
    pending = bytearray()
    delivery = bytearray()
    initial = TsBuffer()
    started = False
    now = time.monotonic()
    deadline, next_check, next_stats, bytes_sent = now + START_TIMEOUT_S, now + LAYOUT_POLL_S, now + 1.0, 0
    next_delivery = now
    while not stop.is_set():
        chunk = session.chunk(0.15)
        now = time.monotonic()
        if now >= next_check:
            _same_output(monitor, resolve)
            next_check = now + LAYOUT_POLL_S
        if chunk == b"":
            if started:
                raise RuntimeError(session.failure())
            raise EncoderStartError(session.failure())
        if chunk:
            if not started:
                initial.feed(chunk)
                pending.extend(chunk)
                if initial.latest()[1] and initial.has_audio:
                    if gate is not None:
                        gate.verify_publication()
                    _same_output(monitor, resolve)
                    event("ready", device=monitor.name, encoder=encoder,
                          input={"width": monitor.width, "height": monitor.height}, fps=FPS)
                    sink.write(pending)
                    sink.flush()
                    bytes_sent += len(pending)
                    pending.clear()
                    started = True
                    initial.reset()
            else:
                delivery.extend(chunk)
        # Many small encoder writes can otherwise each contend with native
        # acquisitions for the receiver's policy and delivery leases.
        if now >= next_delivery or len(delivery) >= 64 * 1024:
            if gate is not None:
                gate.verify_publication()
            if delivery:
                sink.write(delivery)
                sink.flush()
                bytes_sent += len(delivery)
                delivery.clear()
            next_delivery = now + TRANSPORT_FLUSH_S
        if started:
            if now >= next_stats:
                elapsed = now - (next_stats - 1.0)
                event("stats", kbps=round(bytes_sent * 8 / (elapsed * 1000)))
                next_stats, bytes_sent = now + 1.0, 0
        elif now >= deadline or len(pending) >= 4 * 1024 * 1024:
            raise EncoderStartError(session.failure())


def run_capture(resolve, available, open_attempt, microphone, stop, sink, event=emit, *, gate=None):
    monitor = resolve()
    encoders = encoder_order(monitor, available)
    for encoder in encoders:
        if stop.is_set():
            return
        _same_output(monitor, resolve)
        try:
            with open_attempt(monitor, encoder, microphone) as session:
                stream_attempt(session, monitor, encoder, resolve, stop, sink, event, gate)
            return
        except EncoderStartError as exc:
            if encoder == SOFTWARE:
                raise
            event("warning", message=f"{encoder} could not start; trying software encoding.", detail=str(exc))


def _listen_for_quit(stop):
    while True:
        data = os.read(sys.stdin.fileno(), 256)
        if not data or b"quit" in data:
            stop.set()
            return


def main(policy: CapturePolicy | None = None, *, frames=None, audio_command=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--microphone", action="store_true")
    parser.add_argument("--policy-provider")
    parser.add_argument("--policy-database", type=Path)
    parser.add_argument("--policy-module", type=Path)
    args = parser.parse_args()
    stop = threading.Event()
    threading.Thread(target=_listen_for_quit, args=(stop,), daemon=True).start()
    try:
        selected = normalize_selection(json.loads(args.selection))

        def resolve():
            return selected_monitor(selected, windows_inventory())

        resolve()
        if policy is None:
            if args.policy_database or args.policy_module:
                from .production_policy import worker_binding

                binding = worker_binding(args.policy_database, args.policy_module) if args.policy_database and args.policy_module else None
                policy = binding.authority() if binding is not None else None
            else:
                policy = configured_policy(args.policy_provider)
        gate = AcquisitionGate(policy, selected, on_block=lambda error: emit(
            "error", code=error.code, message=error.message,
        ))
        gate.preflight()
        from .monitor_windows import desktop_frames, frame_size

        source_frames = desktop_frames if frames is None else frames
        audio = audio_command(args.microphone) if audio_command is not None else (
            [str(audio_helper(args.work_dir))] + (["--microphone"] if args.microphone else [])
        )

        def open_attempt(monitor, encoder, microphone):
            command = ffmpeg_command(args.ffmpeg, monitor, encoder, microphone)
            return open_guarded_encoder(audio, command, monitor, source_frames, frame_size(monitor), gate, microphone)

        run_capture(resolve, available_encoders(args.ffmpeg), open_attempt, args.microphone, stop, sys.stdout.buffer, gate=gate)
        return 0
    except BairdError as exc:
        if exc.code not in BLOCK_CODES:  # The gate reports once, before its worker closes.
            emit("error", code=exc.code, message=exc.message)
    except BrokenPipeError:
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        emit("error", code="monitor_failed", message=str(exc))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
