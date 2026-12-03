from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..errors import BairdError
from ..keyboard import keyboard_request
from .ui import _same_origin_settings_client

router = APIRouter()


class KeyboardText(BaseModel):
    text: str = Field(min_length=1, max_length=240)


@router.post("/api/keyboard/text")
def send_keyboard_text(request: Request, body: KeyboardText):
    if not _same_origin_settings_client(request):
        raise BairdError("invalid", "Abre el teclado en el PC de Baird.", status=403)
    return keyboard_request(body.text)
