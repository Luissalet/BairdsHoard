from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool

from ..browser_search import BrowserSearchArgs, browser_search
from ..errors import BairdError
from ..interaction import ActArgs, act
from ..keyboard import input_status, keyboard_keys, keyboard_request, restart_input, restart_inputs, set_input_enabled
from .ui import _same_origin_settings_client
from .deps import services

router = APIRouter()


class KeyboardText(BaseModel):
    text: str = Field(min_length=1, max_length=240)


class KeyboardKeys(BaseModel):
    keys: str = Field(min_length=1, max_length=400)
    times: int = Field(1, ge=1, le=40)


class InputChoice(BaseModel):
    enabled: StrictBool


@router.get("/api/input/status")
def input_states():
    return JSONResponse(input_status(), headers={"Cache-Control": "no-store"})


@router.post("/api/input/restart")
def inputs_restart(request: Request):
    """Restart both boards in one pass. Each role answers with its reply or with its error."""
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre los controles en el PC de Baird.", status=403)
    return {role: {"error": outcome.message} if isinstance(outcome, BairdError) else outcome
            for role, outcome in restart_inputs().items()}


@router.post("/api/input/{role}/enabled")
def input_enabled(role: Literal["keyboard", "mouse"], body: InputChoice, request: Request):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre los controles en el PC de Baird.", status=403)
    return set_input_enabled(role, body.enabled)


@router.post("/api/input/{role}/restart")
def input_restart(role: Literal["keyboard", "mouse"], request: Request):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre los controles en el PC de Baird.", status=403)
    return restart_input(role)


@router.post("/api/keyboard/text")
def send_keyboard_text(request: Request, body: KeyboardText):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre el teclado en el PC de Baird.", status=403)
    return keyboard_request(body.text)


@router.post("/api/keyboard/keys")
def send_keyboard_keys(request: Request, body: KeyboardKeys):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre el teclado en el PC de Baird.", status=403)
    return keyboard_keys(body.keys, body.times)


@router.post("/api/keyboard/search")
def search_in_browser(request: Request, body: BrowserSearchArgs):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre el teclado en el PC de Baird.", status=403)
    return JSONResponse(browser_search(services(request), body), headers={"Cache-Control": "no-store"})


@router.post("/api/keyboard/act")
def input_and_preview(request: Request, body: ActArgs):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre el teclado en el PC de Baird.", status=403)
    return JSONResponse(act(services(request), body), headers={"Cache-Control": "no-store"})
