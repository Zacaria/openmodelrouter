"""OMR dashboard API, loadable directly by the Hermes plugin host."""

import logging
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

_dashboard = Path(__file__).resolve().parent
for _name, _module in list(sys.modules.items()):
    _file = getattr(_module, "__file__", None)
    if _name.startswith("omr_panel_") and _file:
        try:
            if Path(_file).resolve().is_relative_to(_dashboard):
                sys.modules.pop(_name, None)
        except (OSError, ValueError):
            pass
sys.path.insert(0, str(_dashboard))
import omr_panel_settings as settings
import omr_panel_stats as stats


class PanelRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, detail={"code": "invalid", "message": "La demande est invalide."}) from None

        return wrapped


router = APIRouter(route_class=PanelRoute)
logger = logging.getLogger(__name__)


class SaveBody(BaseModel):
    revision: str = Field(max_length=64)
    values: dict


class UndoBody(BaseModel):
    revision: str = Field(max_length=64)


def _call(function, *args):
    try:
        return function(*args)
    except settings.PanelError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code, "message": exc.message}) from None
    except stats.InvalidFilter as exc:
        raise HTTPException(422, detail={"code": "invalid", "message": str(exc)}) from None
    except Exception as exc:  # noqa: BLE001 - prevent internal details escaping the API
        logger.error("OMR panel request failed: %s", type(exc).__name__)
        raise HTTPException(500, detail={"code": "internal", "message": "La lecture a échoué."}) from None


@router.get("/overview")
def overview(request: Request):
    return _call(lambda: stats.overview(settings.paths(), dict(request.query_params)))


@router.get("/decisions")
def decisions(request: Request):
    return _call(lambda: stats.decisions(settings.paths(), dict(request.query_params)))


@router.get("/services")
def services():
    return _call(settings.services)


@router.get("/settings")
def get_settings():
    return _call(settings.settings)


@router.post("/settings/engine/apply")
def apply_engine():
    return _call(settings.apply_engine)


@router.post("/settings/{section}")
def save(section: str, body: SaveBody):
    return _call(settings.save, section, body.revision, body.values)


@router.post("/settings/{section}/undo")
def undo(section: str, body: UndoBody):
    return _call(settings.undo, section, body.revision)
