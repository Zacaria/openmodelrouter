"""Buffer counters and switch for the Hermes dashboard."""

import logging
import re
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, StrictBool


class PanelRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                period = any(
                    error.get("loc", ())[:1] == ("query",)
                    and error.get("loc", (None, None))[1:2] in (("days",), ("start",), ("end",))
                    for error in exc.errors()
                )
                message = "La période est invalide." if period else "La demande est invalide."
                raise HTTPException(422, detail={"code": "invalid", "message": message}) from None

        return wrapped


router = APIRouter(route_class=PanelRoute)


class BufferBody(BaseModel):
    enabled: StrictBool


def _open(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)


def _rate(model, cache):
    if model not in cache:
        rate = None
        try:
            if model:
                from agent.usage_pricing import get_pricing_entry

                name = re.sub(r"\[1m\]$", "", model)
                provider = "anthropic" if name.startswith("claude") else "openai" if name.startswith("gpt") else None
                entry = get_pricing_entry(name, provider=provider)
                if entry is not None and entry.source != "none":
                    rate = getattr(entry, "cache_write_cost_per_million", None)
                    if rate is None:
                        rate = getattr(entry, "input_cost_per_million", None)
                    if rate is not None:
                        rate = float(rate)
        except Exception:  # noqa: BLE001, S110 - unavailable pricing leaves the model unpriced
            pass
        cache[model] = rate
    return cache[model]


def _state(start, end, today, now):
    from hermes_cli.config import load_config_readonly
    from hermes_constants import get_hermes_home

    config = load_config_readonly()
    enabled = (
        config.get("plugins", {}).get("entries", {}).get("omr-v2", {}).get("settings", {}).get("buffer_enabled")
        is not False
    )
    home = Path(get_hermes_home())
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    empty = dict.fromkeys(("buffered", "queries", "tokens_avoided", "cost_avoided_usd", "unpriced"))
    result = {
        "enabled": enabled,
        "since": None,
        "today": today.isoformat(),
        "dates": [d.isoformat() for d in dates],
        "total": empty,
        "daily": [None] * len(dates),
        "projects": [],
    }
    try:
        with closing(_open(home / "plugin-data/omr-v2/buffers.sqlite3")) as db:
            first = db.execute("SELECT MIN(ts) FROM journal WHERE ts <= ?", (now,)).fetchone()[0]
            lower = datetime.combine(start, day_time.min).timestamp()
            upper = datetime.combine(end + timedelta(days=1), day_time.min).timestamp()
            rows = db.execute(
                "SELECT ts,kind,session_id,before_chars,after_chars FROM journal WHERE ts >= ? AND ts < ? AND ts <= ?",
                (lower, upper, now),
            ).fetchall()
    except sqlite3.Error:
        return result
    if first is not None:
        result["since"] = datetime.fromtimestamp(first, UTC).isoformat()
    if not rows:
        return result
    sessions, names = {}, {}
    try:
        with closing(_open(home / "state.db")) as db:
            for session in {row[2] for row in rows}:
                found = db.execute("SELECT model,project_id FROM sessions WHERE id=?", (session,)).fetchone()
                if found:
                    sessions[session] = found
    except sqlite3.Error:
        sessions = {}
    try:
        from hermes_cli.projects_db import projects_db_path

        with closing(_open(projects_db_path(home))) as db:
            names = dict(db.execute("SELECT id,name FROM projects"))
    except sqlite3.Error:
        pass
    cells = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for ts, kind, session, before, after in rows:
        _model, project = sessions.get(session, (None, None))
        project = project if project in names else None
        values = cells[(datetime.fromtimestamp(ts).date(), project)][session]
        if kind == "buffered":
            values[0] += before - after
            values[1] += 1
        elif kind == "query":
            values[0] -= after
            values[2] += 1
    prices = {}
    figures = {}
    for key, cell in cells.items():
        costs, unpriced = [], 0
        for session, (chars, buffered, _) in cell.items():
            rate = _rate(sessions.get(session, (None, None))[0], prices)
            if rate is None:
                unpriced += buffered
            else:
                costs.append(chars / 4 * rate / 1000000)
        figures[key] = {
            "buffered": sum(v[1] for v in cell.values()),
            "queries": sum(v[2] for v in cell.values()),
            "tokens_avoided": round(sum(v[0] for v in cell.values()) / 4),
            "cost_avoided_usd": sum(costs) if costs else None,
            "unpriced": unpriced,
        }

    def total(items):
        items = [item for item in items if item is not None]
        if not items:
            return None
        sums = {}
        for key in empty:
            values = [item[key] for item in items if item[key] is not None]
            sums[key] = sum(values) if values else None
        return sums

    projects = {project for _, project in figures}
    result["daily"] = [total(figures.get((day, project)) for project in projects) for day in dates]
    result["total"] = total(result["daily"])
    for project in projects:
        daily = [figures.get((day, project)) for day in dates]
        result["projects"].append({"id": project, "name": names.get(project), "total": total(daily), "daily": daily})
    result["projects"].sort(key=lambda project: project["total"]["tokens_avoided"], reverse=True)
    return result


def _call(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - prevent internal details escaping the API
        logging.getLogger(__name__).warning("OMR buffer dashboard failed: %s", type(exc).__name__)
        raise HTTPException(502, detail={"code": "internal", "message": "La demande a échoué."}) from None


@router.get("/buffer")
def get_buffer(days: int = 7, start: date | None = None, end: date | None = None):
    now = time.time()
    today = datetime.fromtimestamp(now).date()
    if not 1 <= days <= 366 or (start is None) != (end is None):
        raise HTTPException(422, detail={"code": "invalid", "message": "La période est invalide."})
    if start is None:
        end = today
        start = today - timedelta(days=days - 1)
    if start > end or end > today or (end - start).days >= 366:
        raise HTTPException(422, detail={"code": "invalid", "message": "La période est invalide."})
    return _call(lambda: _state(start, end, today, now))


@router.post("/buffer")
def set_buffer(body: BufferBody):
    def save():
        from hermes_cli.plugins_state import save_plugin_setting

        save_plugin_setting("omr-v2", ("buffer_enabled",), body.enabled)
        return {"enabled": body.enabled}

    return _call(save)
