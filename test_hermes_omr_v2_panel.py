import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

try:
    import fastapi
except ImportError:
    fastapi = None

ROOT = Path(__file__).resolve().parent


def load_api():
    modules = {}
    if not fastapi:
        f = types.ModuleType("fastapi")

        class Router:
            def __init__(self, **kw):
                pass

            def get(self, *a):
                return lambda fn: fn

            post = get

        class HTTPException(Exception):
            def __init__(self, status, detail):
                self.status_code, self.detail = status, detail

        f.APIRouter, f.HTTPException = Router, HTTPException
        exceptions = types.ModuleType("fastapi.exceptions")
        exceptions.RequestValidationError = type("RequestValidationError", (Exception,), {})
        routing = types.ModuleType("fastapi.routing")
        routing.APIRoute = type("APIRoute", (), {})
        pydantic = types.ModuleType("pydantic")

        class BaseModel:
            def __init__(self, enabled):
                if type(enabled) is not bool:
                    raise ValueError("invalid")
                self.enabled = enabled

        pydantic.BaseModel, pydantic.StrictBool = BaseModel, bool
        modules = {"fastapi": f, "fastapi.exceptions": exceptions, "fastapi.routing": routing, "pydantic": pydantic}
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location(
            "v2_panel_test", ROOT / "integrations/hermes-omr-v2/dashboard/plugin_api.py"
        )
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
    return api


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.config = {"plugins": {"entries": {"omr-v2": {"settings": {}}}}}
        parent = types.ModuleType("hermes_cli")
        parent.__path__ = []
        config = types.ModuleType("hermes_cli.config")
        config.load_config_readonly = lambda: self.config
        state = types.ModuleType("hermes_cli.plugins_state")

        def save(plugin, key, value):
            self.config["plugins"]["entries"][plugin]["settings"][key[0]] = value

        state.save_plugin_setting = save
        constants = types.ModuleType("hermes_constants")
        constants.get_hermes_home = lambda: self.home
        agent = types.ModuleType("agent")
        agent.__path__ = []
        pricing = types.ModuleType("agent.usage_pricing")
        pricing.get_pricing_entry = lambda name, provider: types.SimpleNamespace(
            source="none" if name == "unknown" else "known", cache_write_cost_per_million=4, input_cost_per_million=2
        )
        projects = types.ModuleType("hermes_cli.projects_db")
        projects.projects_db_path = lambda home: Path(home) / "projects.db"
        self.modules = patch.dict(
            sys.modules,
            {
                "hermes_cli": parent,
                "hermes_cli.config": config,
                "hermes_cli.plugins_state": state,
                "hermes_cli.projects_db": projects,
                "hermes_constants": constants,
                "agent": agent,
                "agent.usage_pricing": pricing,
            },
        )
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.api = load_api()

    def journal(self, rows):
        path = self.home / "plugin-data/omr-v2/buffers.sqlite3"
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE journal(ts REAL, kind TEXT, session_id TEXT, tool TEXT, before_chars INTEGER, after_chars INTEGER)"
            )
            db.executemany("INSERT INTO journal VALUES(?,?,?,?,?,?)", rows)

    def databases(self):
        with closing(sqlite3.connect(self.home / "state.db")) as db, db:
            db.execute("CREATE TABLE sessions(id TEXT, model TEXT, project_id TEXT)")
            db.executemany(
                "INSERT INTO sessions VALUES(?,?,?)",
                [("s", "claude-test[1m]", "p1"), ("u", "unknown", "p2"), ("x", "gpt-test", "missing")],
            )
        with closing(sqlite3.connect(self.home / "projects.db")) as db, db:
            db.execute("CREATE TABLE projects(id TEXT, name TEXT, archived INTEGER)")
            db.executemany("INSERT INTO projects VALUES(?,?,?)", [("p1", "Atelier", 0), ("p2", "Archive", 1)])

    def test_empty_and_switch(self):
        value = self.api.get_buffer()
        self.assertTrue(value["enabled"])
        self.assertIsNone(value["since"])
        self.assertTrue(all(v is None for v in value["total"].values()))
        self.assertEqual(value["daily"], [None] * 7)
        self.assertEqual(value["projects"], [])
        self.assertEqual(self.api.set_buffer(self.api.BufferBody(enabled=False)), {"enabled": False})
        self.assertFalse(self.api.get_buffer()["enabled"])
        with self.assertRaises(ValueError):
            self.api.BufferBody(enabled="false")

    def test_project_day_sums_and_privacy(self):
        self.databases()
        today = date.today()
        previous = today - timedelta(days=2)
        t = datetime.combine(today, datetime.min.time()).timestamp() + 1
        p = datetime.combine(previous, datetime.min.time()).timestamp() + 1
        self.journal(
            [
                (p, "buffered", "s", "secret_tool", 103, 100),
                (p, "buffered", "u", "secret_tool", 105, 100),
                (t, "buffered", "s", "secret_tool", 200, 100),
                (t, "query", "s", "secret_tool", 0, 500),
                (t, "buffered", "x", "secret_tool", 104, 100),
                (t, "buffered", "absent", "secret_tool", 104, 100),
                (time.time() + 3600, "query", "s", "secret_tool", 0, 99999),
            ]
        )
        value = self.api.get_buffer(start=previous, end=today)
        projects = {p["id"]: p for p in value["projects"]}
        self.assertEqual(set(projects), {"p1", "p2", None})
        self.assertEqual(projects["p1"]["name"], "Atelier")
        self.assertEqual(projects["p2"]["name"], "Archive")
        self.assertIsNone(projects[None]["name"])
        self.assertEqual(projects[None]["total"]["buffered"], 2)
        self.assertEqual(value["daily"][1], None)
        self.assertTrue(all(p["daily"][1] is None for p in projects.values()))
        self.assertLess(projects["p1"]["total"]["tokens_avoided"], 0)
        self.assertEqual(value["total"]["tokens_avoided"], -96)
        self.assertAlmostEqual(projects["p1"]["total"]["cost_avoided_usd"], -0.000397)
        self.assertEqual(value["total"]["buffered"], 5)
        self.assertEqual(value["total"]["queries"], 1)
        self.assertEqual(projects["p2"]["total"]["unpriced"], 1)
        self.assertIsNone(projects["p2"]["total"]["cost_avoided_usd"])
        for field in ("tokens_avoided", "buffered", "queries", "unpriced", "cost_avoided_usd"):
            total = value["total"][field]
            proj_sum = sum(p["total"][field] or 0 for p in projects.values())
            day_sum = sum(d[field] or 0 for d in value["daily"] if d)
            self.assertAlmostEqual(total, proj_sum)
            self.assertAlmostEqual(total, day_sum)
        self.assertEqual(
            [p["total"]["tokens_avoided"] for p in value["projects"]],
            sorted((p["total"]["tokens_avoided"] for p in value["projects"]), reverse=True),
        )
        self.assertNotIn("secret_tool", json.dumps(value))
        self.assertNotIn(str(self.home), json.dumps(value))
        self.assertEqual(len(self.api.get_buffer(days=1, start=previous, end=previous)["dates"]), 1)
        (self.home / "state.db").unlink()
        missing = self.api.get_buffer(start=previous, end=today)
        self.assertEqual([p["id"] for p in missing["projects"]], [None])
        self.assertIsNone(missing["total"]["cost_avoided_usd"])

    def test_costs_do_not_need_the_projects_database(self):
        self.databases()
        (self.home / "projects.db").unlink()
        self.journal([(time.time(), "buffered", "s", "terminal", 4000, 0)])
        value = self.api.get_buffer()
        self.assertEqual([p["id"] for p in value["projects"]], [None])
        self.assertAlmostEqual(value["total"]["cost_avoided_usd"], 0.004)

    @unittest.skipUnless(fastapi, "FastAPI unavailable")
    def test_http_route(self):
        from fastapi.testclient import TestClient

        app = fastapi.FastAPI()
        app.include_router(self.api.router)
        client = TestClient(app)
        self.assertEqual(client.get("/buffer").status_code, 200)
        for query in ("days=0", "days=bad", "start=bad", "start=2020-01-01"):
            response = client.get("/buffer?" + query)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["detail"], {"code": "invalid", "message": "La période est invalide."})
        self.assertEqual(client.post("/buffer", json={"enabled": False}).json(), {"enabled": False})

    def test_invalid_periods(self):
        today = date.today()
        for kwargs in (
            {"days": 0},
            {"days": 367},
            {"start": today},
            {"end": today},
            {"start": today, "end": today - timedelta(days=1)},
            {"start": today, "end": today + timedelta(days=1)},
            {"start": today - timedelta(days=366), "end": today},
            {"days": 0, "start": today, "end": today},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(self.api.HTTPException) as raised:
                    self.api.get_buffer(**kwargs)
                self.assertEqual(raised.exception.status_code, 422)
                self.assertEqual(raised.exception.detail, {"code": "invalid", "message": "La période est invalide."})

    @unittest.skipUnless(hasattr(time, "tzset"), "tzset required")
    def test_local_midnight_and_dst(self):
        old = os.environ.get("TZ")

        def restore():
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()

        self.addCleanup(restore)
        os.environ["TZ"] = "Europe/Paris"
        time.tzset()
        # Last autumn transition: a local day with 25 hours.
        year = date.today().year - 1
        day = date(year, 10, 31)
        day -= timedelta(days=(day.weekday() + 1) % 7)
        midnight = datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp()
        self.journal([(midnight - 1, "buffered", "a", "terminal", 8, 0), (midnight, "buffered", "a", "terminal", 8, 0)])
        value = self.api.get_buffer(start=day, end=day + timedelta(days=1))
        self.assertEqual([d["buffered"] for d in value["daily"]], [1, 1])

    def test_journal_survives_text_retention(self):
        from omr_v2 import BufferConfig, ContextBuffer

        path = self.home / "plugin-data/omr-v2/buffers.sqlite3"
        path.parent.mkdir(parents=True)
        config = BufferConfig(threshold_chars=10, preview_chars=700)
        buffer = ContextBuffer(path, config)
        buffer.intercept("terminal", "example " * 1000, "s")
        old = time.time() - 31 * 86400
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE buffers SET created_at=?", (old,))
            db.execute("UPDATE journal SET ts=?", (old,))
        ContextBuffer(path, config)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM buffers").fetchone()[0], 0)
        value = self.api.get_buffer(days=33)
        self.assertEqual(value["total"]["buffered"], 1)
        self.assertIsNotNone(value["since"])


if __name__ == "__main__":
    unittest.main()
