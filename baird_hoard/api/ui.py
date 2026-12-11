"""Routes for the bundled web UI: status, the capture buttons, the library, the files themselves, settings and the
live WebSocket. Everything the buttons do is also an agent tool (``POST /api/ui/call`` runs those handlers)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from secrets import token_urlsafe
from typing import Any, Optional
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..agent_sources import CONTROL_LIFETIME, ControlTarget, ProfileSources, activation_required
from ..agent_tools import GuideOptions, RecordingOptions, SendOptions, TOOLS_BY_NAME
from ..document_review import original_view
from ..errors import BairdError
from ..hoard_link import family
from ..native import list_devices
from ..production_policy import CONFIG_NAME as POLICY_CONFIG_NAME
from .deps import services, tool

router = APIRouter()
CONTROL_COOKIE = "baird_capture_ui"
CONTROL_PATH = "/api/settings/capture-control"
_bluetooth_probe_lock = threading.Lock()


class CallBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    arguments: Optional[dict[str, Any]] = None


class RegionBody(BaseModel):
    x: float
    y: float
    w: float
    h: float
    unit: str = "fraction"


class SnapshotBody(BaseModel):
    format: Optional[str] = None
    region: Optional[RegionBody] = None


class AnnotateBody(BaseModel):
    data: str = Field(..., min_length=20, description="The annotated picture as a PNG data URL or plain base64.")


class WatchBody(BaseModel):
    model_config = {"extra": "ignore"}
    name: Optional[str] = None
    kind: Optional[str] = None
    mode: Optional[str] = None
    region: Optional[RegionBody] = None
    threshold: Optional[float] = None
    still_seconds: Optional[float] = None
    text: Optional[str] = None
    interval_s: Optional[float] = None
    cooldown_s: Optional[float] = None
    notify: Optional[bool] = None
    save_image: Optional[bool] = None
    enabled: Optional[bool] = None


class ClipBody(BaseModel):
    seconds: Optional[float] = Field(None, ge=1, le=600)


class RenameBody(BaseModel):
    new_name: str = Field(..., min_length=1, max_length=200)


@router.get("/api/status")
def status(request: Request):
    return services(request).status()


@router.post("/api/capture/retry")
def capture_retry(request: Request, manual: bool = False):
    if manual:
        return services(request).engine.retry_now(manual=True)
    return tool(request, "capture_retry")


@router.post("/api/snapshot")
def snapshot(request: Request, body: SnapshotBody | None = None):
    """The whole picture, or only ``region`` of it (``unit`` fraction = 0..1 of the picture, px = input pixels)."""
    region = body.region.model_dump() if body and body.region else None
    return services(request).library.snapshot((body.format if body else None) or None, region)


@router.post("/api/media/{name}/annotate")
def media_annotate(request: Request, name: str, body: AnnotateBody):
    """Keep the annotated picture the browser drew as a new screenshot; the original stays as it was."""
    raw = body.data.split(",", 1)[1] if body.data.startswith("data:") and "," in body.data else body.data
    try:
        png = base64.b64decode(raw, validate=False)
    except ValueError:
        raise BairdError("invalid", "The annotated picture is not valid base64.") from None
    return services(request).library.save_annotated(name, png)


@router.get("/api/search")
def search(request: Request, q: str = "", limit: int = 50, recording: str | None = None, after: float | None = None):
    """Search the current library for visible text and timestamped excerpts."""
    return tool(request, "media_search", {"query": q, "limit": max(1, min(limit, 200)), "recording": recording, "after": after})


@router.get("/api/ocr/status")
def ocr_status(request: Request):
    return services(request).ocr.status()


@router.post("/api/ocr/reindex")
def ocr_reindex(request: Request):
    return tool(request, "ocr_reindex")


@router.post("/api/media/{name}/ocr")
def media_ocr(request: Request, name: str):
    return tool(request, "media_ocr", {"name": name})


@router.post("/api/media/{name}/guide")
def media_guide(request: Request, name: str, body: GuideOptions):
    return tool(request, "media_guide", {"name": name, **body.model_dump()})


@router.post("/api/media/{name}/faustus")
def media_faustus(request: Request, name: str, body: SendOptions | None = None):
    """Create a Faustus draft with the file, one video frame or a selection of moments."""
    return tool(request, "send_to_faustus", {"name": name, **(body or SendOptions()).model_dump()})


@router.get("/api/watch")
def watch_list(request: Request):
    return services(request).watch.list()


@router.post("/api/watch")
def watch_add(request: Request, body: WatchBody):
    return tool(request, "watch_add", body.model_dump(exclude_unset=True, exclude_none=True))


@router.put("/api/watch/{rule_id}")
def watch_update(request: Request, rule_id: str, body: WatchBody):
    return tool(request, "watch_update", {"id": rule_id, **body.model_dump(exclude_unset=True, exclude_none=True)})


@router.delete("/api/watch/{rule_id}")
def watch_remove(request: Request, rule_id: str):
    return tool(request, "watch_remove", {"id": rule_id})


@router.post("/api/watch/{rule_id}/check")
def watch_check(request: Request, rule_id: str):
    return tool(request, "watch_check", {"id": rule_id})


@router.get("/api/watch/events")
def watch_events(request: Request, limit: int = 20):
    return {"events": services(request).watch.events(max(1, min(limit, 200)))}


@router.get("/api/hotkeys")
def hotkeys(request: Request):
    svc = services(request)
    return svc.hotkeys.status(svc.settings["hotkeys_enabled"])


@router.post("/api/clip")
def clip(request: Request, body: ClipBody | None = None):
    return services(request).library.clip(body.seconds if body else None)


@router.post("/api/record/start")
def record_start(request: Request, body: RecordingOptions | None = None):
    return services(request).library.recorder.start(interval_seconds=body.interval_seconds if body else None,
                                                     change=bool(body.change) if body else False)


@router.post("/api/record/pause")
def record_pause(request: Request):
    return services(request).library.recorder.pause()


@router.post("/api/record/resume")
def record_resume(request: Request):
    return services(request).library.recorder.resume()


@router.post("/api/record/stop")
def record_stop(request: Request):
    return services(request).library.recorder.stop()


@router.get("/api/media")
def media(request: Request, kind: str = "all", limit: int = 200):
    lib = services(request).library
    return {"items": lib.list(kind if kind in ("all", "image", "video", "document") else "all", max(1, min(limit, 1000))),
            "folder": str(lib.folder)}


@router.get("/api/media/{name}/review/{number}")
def review_view(request: Request, name: str, number: int):
    return original_view(services(request).library.path_of(name), number)


@router.get("/api/files/{name}")
@router.get("/media/{name}")
def media_file(request: Request, name: str, download: bool = False):
    path = services(request).library.path_of(name)
    disposition = "attachment" if download else "inline"
    # The shared UI shell injects its launcher and buffers HTML outside /api/. Stream documents unchanged.
    if path.suffix.lower() == ".html" and request.url.path.startswith("/media/"):
        return RedirectResponse(f"/api/files/{quote(path.name)}" + ("?download=true" if download else ""))
    headers = {"Content-Security-Policy": "sandbox allow-downloads; default-src 'none'; img-src data:; style-src 'unsafe-inline'"} if path.suffix.lower() == ".html" else {}
    return FileResponse(path, headers={**headers, "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(path.name)}",
                                       "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


@router.get("/api/thumb/{name}")
def thumb(request: Request, name: str):
    path = services(request).library.thumbnail(name)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.post("/api/media/{name}/copy")
def media_copy(request: Request, name: str):
    return services(request).library.copy_to_clipboard(name)


@router.post("/api/media/{name}/reveal")
def media_reveal(request: Request, name: str):
    return services(request).library.reveal(name)


@router.post("/api/media/{name}/light")
def media_light(request: Request, name: str):
    return services(request).library.light_copy(name)


@router.post("/api/media/{name}/rename")
def media_rename(request: Request, name: str, body: RenameBody):
    return services(request).library.rename(name, body.new_name)


@router.delete("/api/media/{name}")
def media_delete(request: Request, name: str):
    return services(request).library.delete(name)


@router.post("/api/folder/reveal")
def folder_reveal(request: Request):
    return services(request).library.reveal(None)


@router.get("/api/settings")
def settings_get(request: Request):
    return services(request).settings.get()


@router.put("/api/settings")
def settings_put(request: Request, body: dict[str, Any]):
    svc = services(request)
    with svc.sources.lock:
        if svc.monitor_source is not None and {"capture_enabled", "monitor", "monitor_microphone"} & body.keys():
            if svc.sources.status()["mode"] == "hdmi" and not {"monitor", "monitor_microphone"} & body.keys():
                return svc.apply_settings(body)
            if "capture_enabled" in body or not _local_settings_client(request):
                raise activation_required()
            selector = getattr(svc.sources, "selector", None)
            if (selector is None and "monitor" in body
                    and (body["monitor"] != svc.settings["monitor"] or svc.sources.status()["blocked"])):
                body = {**body, "capture_enabled": False}
        return svc.apply_settings(body)


def _local_settings_client(request: Request) -> bool:
    return (not request.headers.get("authorization") and request.client is not None
            and request.client.host in ("127.0.0.1", "::1")
            and request.url.hostname in ("localhost", "127.0.0.1", "::1"))


def _same_origin_settings_client(request: Request) -> bool:
    return (_local_settings_client(request) and request.headers.get("sec-fetch-site") == "same-origin"
            and request.headers.get("origin") == str(request.base_url).rstrip("/"))


class ScreenPrivacyChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    private: StrictBool


def _talos_screen_privacy(request: Request, choice: ScreenPrivacyChoice | None = None) -> JSONResponse:
    svc = services(request)
    origin = svc.config.talos_url.rstrip("/")
    unavailable = BairdError("screen_privacy_unavailable", "Talos screen privacy is unavailable.", status=503)
    try:
        url = urlsplit(origin)
        if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "::1", "localhost")
                or url.username is not None or url.path or url.query or url.fragment):
            raise unavailable
        target = origin + "/screen/api/private"
        if choice is None:
            response = httpx.get(target, timeout=2, trust_env=False)
        else:
            response = httpx.post(target, json=choice.model_dump(), timeout=2, trust_env=False,
                                  headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"})
            if response.status_code == 409:
                raise BairdError("screen_privacy_save_blocked", "Talos could not save the privacy choice yet.",
                                 status=409)
        value = response.raise_for_status().json()
    except (httpx.HTTPError, ValueError) as exc:
        raise unavailable from exc

    if (not isinstance(value, dict) or type(value.get("private")) is not bool
            or type(value.get("configured")) is not bool):
        raise unavailable
    private, configured = value["private"], value["configured"]
    if choice is not None and (value.get("ok") is not True or not configured or private != choice.private):
        raise unavailable
    if not configured:
        reason = "privacy_not_chosen"
    elif private:
        reason = "privacy_blocked"
    elif not (svc.config.monitor_policy_provider or (svc.config.data_dir / POLICY_CONFIG_NAME).is_file()):
        reason = "policy_unbound"
    else:
        blocked = svc.sources.status()["blocked"]
        reason = blocked if blocked in ("application_excluded", "policy_unavailable") else None
    return JSONResponse({"private": private, "configured": configured, "reason": reason},
                        headers={"Cache-Control": "no-store"})


@router.get("/api/settings/screen-privacy")
def screen_privacy_get(request: Request):
    if not _local_settings_client(request):
        raise BairdError("local_settings_required", "Open Baird Settings on this PC.", status=403)
    return _talos_screen_privacy(request)


@router.post("/api/settings/screen-privacy")
def screen_privacy_save(request: Request, choice: ScreenPrivacyChoice):
    if not _same_origin_settings_client(request):
        raise BairdError("local_settings_required", "Open Baird Settings on this PC.", status=403)
    return _talos_screen_privacy(request, choice)


def _require_capture_control(request: Request, target: ControlTarget) -> None:
    svc = services(request)
    if (not isinstance(svc.sources, ProfileSources)
            or (target == "capture" and svc.monitor_source is None and not svc.engine.uses_hdmi_helper)
            or not _same_origin_settings_client(request)):
        raise activation_required()


@router.post(CONTROL_PATH)
def capture_control(request: Request, target: ControlTarget = "capture"):
    _require_capture_control(request, target)
    session = request.cookies.get(CONTROL_COOKIE) or token_urlsafe(32)
    return _capture_control_response(request, session, target)


def _capture_control_response(request: Request, session: str, target: ControlTarget):
    control = services(request).sources.capture_control(session, target)
    response = JSONResponse(control, headers={"Cache-Control": "no-store"})
    response.set_cookie(CONTROL_COOKIE, session, max_age=CONTROL_LIFETIME, path=CONTROL_PATH,
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return response


class CaptureTicketBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(min_length=43, max_length=43)


class CaptureControlBody(CaptureTicketBody):
    enabled: StrictBool


@router.put(CONTROL_PATH)
def set_capture_control(request: Request, body: CaptureControlBody, target: ControlTarget = "capture"):
    _require_capture_control(request, target)
    svc = services(request)
    session = request.cookies.get(CONTROL_COOKIE)
    if not session:
        raise activation_required()
    svc.sources.set_capture(session=session, ticket=body.ticket, enabled=body.enabled, target=target)
    return _capture_control_response(request, session, target)


@router.delete(CONTROL_PATH, status_code=204)
def cancel_capture_control(request: Request, body: CaptureTicketBody, target: ControlTarget = "capture"):
    _require_capture_control(request, target)
    if session := request.cookies.get(CONTROL_COOKIE):
        services(request).sources.cancel_capture_control(session=session, ticket=body.ticket)


@router.post(CONTROL_PATH + "/confirmation")
def capture_confirmation(request: Request, body: CaptureTicketBody, target: ControlTarget = "capture"):
    _require_capture_control(request, target)
    session = request.cookies.get(CONTROL_COOKIE)
    if not session:
        raise activation_required()
    key = services(request).sources.capture_confirmation_key(session=session, ticket=body.ticket)
    return JSONResponse({"key": key}, headers={"Cache-Control": "no-store"})


@router.post("/api/bluetooth/probe")
def bluetooth_probe():
    """Briefly advertise the two viewer names using the default Windows radio."""
    if os.name != "nt":
        raise BairdError("unavailable", "Esta prueba requiere Bluetooth de Windows.")
    if not _bluetooth_probe_lock.acquire(blocking=False):
        raise BairdError("busy", "Ya hay una prueba Bluetooth en curso.")
    try:
        source = Path(__file__).resolve().parents[1] / "bluetooth_probe.ps1"
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        output = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                                 source.read_text(encoding="utf-8")], capture_output=True,
                                timeout=40, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        return {"results": json.loads(output.stdout)}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise BairdError("unavailable", "Windows no pudo completar la prueba Bluetooth.") from exc
    finally:
        _bluetooth_probe_lock.release()


@router.get("/api/devices")
def devices(request: Request):
    config = services(request).config
    if config.synthetic_capture:
        return {"devices": ["synthetic"]}
    if config.monitor_capture:
        return {"devices": []}
    if config.fake:
        return {"devices": ["demo"]}
    return {"devices": list_devices()}


@router.get("/api/monitors")
def monitors(request: Request):
    svc = services(request)
    with svc.sources.lock:
        source = svc.monitor_source
        return {"enabled": source is not None, "monitors": source.list_monitors() if source else []}


@router.get("/api/ui/tools")
def ui_tools():
    return {"tools": sorted(TOOLS_BY_NAME)}


@router.post("/api/ui/call")
def ui_call(request: Request, body: CallBody):
    if body.name not in TOOLS_BY_NAME:
        raise BairdError("not_found", f"Unknown tool: {body.name}")
    t0 = time.monotonic()
    ok, error = False, ""
    try:
        if body.name in {"input_macro_start", "mouse_routine_start"} and not _same_origin_settings_client(request):
            # The generic UI route also serves older mouse-only clients. Apply the keyboard
            # panel's local-origin check to the exact saved version being started.
            routines = services(request).mouse_routines
            with routines.lock:
                name = (body.arguments or {}).get("name")
                saved = routines.saved.get(name.strip()) if isinstance(name, str) else None
                if saved and any(step["action"] == "text" for step in saved["steps"]):
                    raise BairdError("invalid", "Abre el panel de teclado en el PC de Baird.", status=403)
                result = tool(request, body.name, body.arguments)
        else:
            result = tool(request, body.name, body.arguments)
        ok = True
        return result
    except Exception as exc:  # noqa: BLE001 - re-raised: the app's handlers shape the response
        error = str(exc)[:200]
        raise
    finally:
        family.record_call(body.name, ok, int((time.monotonic() - t0) * 1000), caller="ui", error=error)


@router.websocket("/api/live")
async def live(ws: WebSocket):
    """Fragmented MP4 of the live picture: a JSON ``init`` message with the MIME type, then binary init segment and
    fragments. ``{"type":"reset"}`` means a new stream follows (start a new MediaSource). ``?view=raw`` always shows
    the original; otherwise the enhanced picture is shown while the enhancement is on (``/api/status`` says which).
    ``?view=meter`` carries current audio levels from an armed local producer without remuxing or sending pictures."""
    await ws.accept()
    svc = ws.app.state.services
    view = ws.query_params.get("view")
    if view == "meter":
        if svc.monitor_source is None:
            await ws.close(code=1008)
            return
        demand = object()
        receiver = asyncio.create_task(ws.receive())
        try:
            await run_in_threadpool(svc.engine.set_demand, demand, True, monitor_meter=True)
            previous = None
            while True:
                levels = svc.engine.audio_meter()
                if levels != previous:
                    await ws.send_json(levels)
                    previous = levels
                ready, _ = await asyncio.wait({receiver}, timeout=0.05)
                if receiver in ready:
                    if receiver.result()["type"] == "websocket.disconnect":
                        break
                    receiver = asyncio.create_task(ws.receive())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
            await run_in_threadpool(svc.engine.set_demand, demand, False, monitor_meter=True)
        return
    enhanced = view != "raw" and svc.stage.enabled()
    remux = svc.live_enhanced if enhanced else svc.live
    viewer = await run_in_threadpool(remux.attach, asyncio.get_running_loop())

    async def pump_in() -> None:
        try:
            while True:
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            viewer.push(None)

    reader = asyncio.create_task(pump_in())
    try:
        while True:
            item = await viewer.queue.get()
            if item is None:
                break
            if isinstance(item, (bytes, bytearray)):
                local = svc.engine.local_source()
                if local is None or local.producer is not None:
                    await ws.send_bytes(bytes(item))
            else:
                await ws.send_json(item)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        reader.cancel()
        remux.detach(viewer)
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
