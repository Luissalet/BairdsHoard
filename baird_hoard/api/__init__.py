from .agent import router as agent_router
from .copilot import router as copilot_router
from .sources import router as source_router
from .ui import router as ui_router
from .keyboard import router as keyboard_router

ROUTERS = [agent_router, ui_router, copilot_router, source_router, keyboard_router]
