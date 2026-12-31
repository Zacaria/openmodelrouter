import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from omr_v2 import (
    BufferConfig,
    ContextBuffer,
    DelegationRouter,
    parse_routes,
    summarize_text,
)

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT / "integrations" / "hermes-omr-v2"


class BufferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "buffer.db"
        self.config = BufferConfig(threshold_chars=10, preview_chars=700)
        self.buffer = ContextBuffer(self.path, self.config)

    def test_thresholds_and_skips(self):
        self.assertEqual(self.buffer.intercept("terminal", "short"), ("short", None))
        self.assertEqual(self.buffer.intercept("read_file", "x" * 100), ("x" * 100, None))
        for name in ("skill_view", "tool_describe", "kanban_show", "omr_buffer_query"):
            self.assertEqual(self.buffer.intercept(name, "x" * 1000), ("x" * 1000, None))
        self.assertEqual(self.buffer.intercept("terminal", 3), (3, None))

    def test_envelope_and_persistence(self):
        original = {"output": "line\n" * 400, "exit_code": 1, "cwd": ".", "hint": "check"}
        result, meta = self.buffer.intercept("terminal", json.dumps(original), "session")
        result = json.loads(result)
        self.assertEqual((result["exit_code"], result["cwd"], result["hint"]), (1, ".", "check"))
        other = ContextBuffer(self.path, self.config)
        self.assertIn("L1: line", other.query(meta["id"], "session")["text"])
        self.assertIn("error", other.query(meta["id"], "other"))
        self.assertEqual(len(other.query("list", "session")["buffers"]), 1)
        self.assertEqual(other.query("list", "other")["buffers"], [])

    def test_anomalies_tail_and_cap(self):
        lines = [f"job {i} completed" for i in range(300)]
        lines[100] = "unexpected mismatch in processing"
        lines[150] = "special rare-template specimen"
        text = "\n".join(lines)
        summary = summarize_text(text, "b1", "terminal", self.config)
        self.assertIn("unexpected mismatch", summary)
        self.assertIn("rare-template", summary)
        self.assertIn("L300: job 299", summary)
        self.assertLessEqual(len(summary), self.config.preview_chars)
        self.assertLessEqual(len(summarize_text("x" * 20000, "b2", "terminal", self.config)), self.config.preview_chars)

    def test_search_regex_and_slice(self):
        text = "\n".join(
            ["line " + str(i) + " filler" * 10 for i in range(30)] + ["PKG-0142 missing HUB-LYON", "Error: broken"]
        )
        _, meta = self.buffer.intercept("terminal", text, "s")
        ident = meta["id"]
        for query in ("PKG-0142", "HUB-LYON"):
            self.assertIn(query, self.buffer.query(ident, "s", query=query)["text"])
        self.assertIn("broken", self.buffer.query(ident, "s", regex="error.*broken")["text"])
        self.assertIn("error", self.buffer.query(ident, "s", regex="["))
        result = self.buffer.query(ident, "s", start_line=3, end_line=4)
        self.assertIn("L3: line 2", result["text"])
        self.assertNotIn("L5:", result["text"])
        self.assertTrue(self.buffer.query(ident, "s", regex="line", limit=2)["truncated"])
        self.buffer.fts = False
        self.assertIn("PKG-0142", self.buffer.query(ident, "s", query="PKG-0142")["text"])
        self.assertIn("error", self.buffer.query("missing", "s"))

    def test_query_size_cap(self):
        buffer = ContextBuffer(self.path, BufferConfig(threshold_chars=1, max_query_chars=20))
        _, meta = buffer.intercept("terminal", "abc " * 1000, "s")
        result = buffer.query(meta["id"], "s")
        self.assertEqual(len(result["text"]), 20)
        self.assertTrue(result["truncated"])

    def test_spill_file_is_indexed_in_full(self):
        spill = Path(self.tmp.name) / "full.log"
        lines = [f"OK row {i}" for i in range(100)] + ["TAIL_SUMMARY count=100"]
        spill.write_text("\n".join(lines), encoding="utf-8")
        truncated = {"output": "\n".join(lines[:30]), "exit_code": 0, "full_output_path": str(spill)}
        result, meta = self.buffer.intercept("terminal", json.dumps(truncated), "s")
        parsed = json.loads(result)
        self.assertEqual(meta["total_lines"], 101)
        self.assertIn("TAIL_SUMMARY count=100", parsed["output"])
        self.assertIn("TAIL_SUMMARY", self.buffer.query(meta["id"], "s", query="TAIL_SUMMARY")["text"])

    def test_long_lines_envelopes_journal_and_retention(self):
        import sqlite3
        import time

        text = "x" * 49980 + " END_MARKER"
        summary, meta = self.buffer.intercept("terminal", text, "s")
        self.assertIn("query=... | regex=...", summary)
        self.assertEqual(meta["total_lines"], 25)
        self.assertIn("END_MARKER", self.buffer.query(meta["id"], "s", query="END_MARKER")["text"])
        self.assertIn("END_MARKER", self.buffer.query(meta["id"], "s", start_line=25, end_line=25)["text"])
        envelope = json.dumps({"items": [{"number": i} for i in range(500)]})
        _, other = self.buffer.intercept("execute_code", envelope, "s")
        self.assertIn('"number": 499', self.buffer.query(other["id"], "s", query="499")["text"])
        self.assertGreater(other["total_lines"], 500)
        _, matched = self.buffer.intercept("search_files", json.dumps({"matches_text": "needle\n" * 500}), "s")
        self.assertIn("needle", self.buffer.query(matched["id"], "s", query="needle")["text"])
        short = "x" * 20
        self.assertEqual(self.buffer.intercept("terminal", short, "s"), (short, None))
        with closing(sqlite3.connect(self.path)) as db, db:
            rows = db.execute("SELECT * FROM journal").fetchall()
            self.assertNotIn("END_MARKER", str(rows))
            self.assertEqual(rows[0][1:5], ("buffered", "s", "terminal", len(text)))
            db.execute("UPDATE buffers SET created_at=?", (time.time() - 31 * 86400,))
        ContextBuffer(self.path, self.config)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM buffers").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM buffer_lines").fetchone()[0], 0)
            if self.buffer.fts:
                self.assertEqual(db.execute("SELECT count(*) FROM buffer_fts").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM journal").fetchone()[0], len(rows))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_threaded_writes(self):
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = list(
                pool.map(
                    lambda i: self.buffer.intercept("terminal", f"long output {i} " * 200, "s")[1]["id"], range(20)
                )
            )
        self.assertEqual(len(set(entries)), 20)
        self.assertEqual(len(self.buffer.query("list", "s")["buffers"]), 20)


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.routes = parse_routes(
            [{"name": n, "description": n, "model": "m", "provider": "p"} for n in ("scout", "fast", "deep")]
        )
        self.router = DelegationRouter(self.routes)

    def test_parse(self):
        self.assertEqual(
            parse_routes(
                [{}, {"name": "local", "description": "local", "model": "x", "base_url": "http://127.0.0.1:8080/v1"}]
            )[0].name,
            "local",
        )
        self.assertEqual(parse_routes(None), [])

    def test_routes(self):
        for goal, name in [
            ("inspect logs", "scout"),
            ("fix typo", "fast"),
            ("security audit", "deep"),
            ("unknown", "scout"),
        ]:
            with self.subTest(goal=goal):
                self.assertEqual(self.router.route(goal).route, name)
        decision = self.router.route("fix typo", requested_route="deep")
        self.assertEqual(decision.mode, "explicit")
        self.assertEqual(self.router.to_hermes_route(decision), {"model": "m", "provider": "p", "label": "deep"})
        with self.assertRaises(ValueError):
            self.router.route("x", requested_route="wrong")

    def test_telemetry(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "routes.jsonl"
            router = DelegationRouter(self.routes, telemetry_path=path)
            router.route("private prompt", "private context")
            content = path.read_text()
            self.assertNotIn("private", content)
            self.assertEqual(json.loads(content)["route"], "scout")


class PluginTests(unittest.TestCase):
    def load_plugin(self):
        class Provider:
            def settings(self, config):
                return config.get("backends", {}).get(self.name, {})

        agent = types.ModuleType("agent")
        provider = types.ModuleType("agent.delegation_provider")
        provider.DelegationProvider = Provider
        provider.DelegationRouteError = type("DelegationRouteError", (ValueError,), {})
        with patch.dict(sys.modules, {"agent": agent, "agent.delegation_provider": provider}):
            spec = importlib.util.spec_from_file_location("omr_test_plugin", PLUGIN / "__init__.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

    def test_buffer_requires_tool_in_latest_request_for_session(self):
        module = self.load_plugin()

        class Context:
            def get_config(self, key, default):
                return 10 if key == "threshold_chars" else default

            def register_tool(self, **kw):
                pass

            def register_hook(self, name, fn):
                self.hook = fn

            def register_middleware(self, name, fn):
                self.observe = fn

            def register_system_prompt_section(self, **kw):
                pass

            def in_delegated_child(self):
                return False

        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HERMES_HOME": d}, clear=True):
            ctx = Context()
            module.register(ctx)
            args = {
                "tool_name": "terminal",
                "result": "hello " * 2000,
                "session_id": "s",
                "conversation_id": "c",
                "tool_call_id": "call",
            }
            self.assertIsNone(ctx.hook(**args))
            self.assertIsNone(ctx.observe(request={"tools": [], "messages": ["omr_buffer_query"]}, session_id="s"))
            self.assertIsNone(ctx.hook(**args))
            for tools in ([{"name": "omr_buffer_query"}], [{"name": "tool_search", "description": "omr_buffer_query"}]):
                self.assertIsNone(ctx.observe(request={"tools": tools}, session_id="s"))
                self.assertIn("b", ctx.hook(**args))
                self.assertIsNone(ctx.hook(**dict(args, session_id="other")))
            ctx.observe(request={"tools": []}, session_id="s")
            self.assertIsNone(ctx.hook(**args))

    def test_registration_round_trip(self):
        module = self.load_plugin()

        class Context:
            child = False

            def get_config(self, key, default):
                return 10 if key == "threshold_chars" else True if key == "delegation_enabled" else default

            def register_delegation_provider(self, provider):
                self.provider = provider

            def register_tool(self, **kw):
                self.tool = kw

            def register_hook(self, name, fn):
                self.hook = fn

            def register_middleware(self, name, fn):
                self.observe = fn

            def register_system_prompt_section(self, **kw):
                self.section = kw

            def in_delegated_child(self):
                return self.child

        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HERMES_HOME": d}):
            ctx = Context()
            module.register(ctx)
            ctx.observe(request={"tools": [ctx.tool["schema"]]}, session_id="s")
            summary = ctx.hook(tool_name="terminal", result="hello world" * 1000, session_id="s", tool_call_id="call")
            self.assertIn("b1", summary)
            result = json.loads(ctx.tool["handler"]({"buffer_id": "b1"}, session_id="s"))
            self.assertIn("hello world", result["text"])
            main = ctx.section["content"]({})
            self.assertEqual(main, ctx.section["content"]({}))
            ctx.child = True
            self.assertNotEqual(main, ctx.section["content"]({}))
            self.assertIn("omr_buffer_query", ctx.section["content"]({}))
            config = {
                "backends": {
                    "omr_v2": {"routes": [{"name": "scout", "description": "s", "model": "m", "provider": "p"}]}
                }
            }
            self.assertEqual(ctx.provider.task_parameters(config)["route"]["enum"], ["auto", "scout"])
            self.assertEqual(ctx.provider.route_task({"goal": "inspect"}, config)["model"], "m")

    def test_live_switch_and_context_guards(self):
        module = self.load_plugin()

        class Context:
            settings = {"threshold_chars": 10, "buffer_enabled": False}  # noqa: RUF012 - This fixture intentionally shares class data.
            child = False
            cron = None
            source = "cli"
            fork = ""

            def get_config(self, key, default):
                return self.settings.get(key, default)

            def register_tool(self, **kw):
                self.tool = kw

            def register_hook(self, name, fn):
                self.hook = fn

            def register_middleware(self, name, fn):
                self.observe = fn

            def register_system_prompt_section(self, **kw):
                self.section = kw

            def in_delegated_child(self):
                return self.child

            def session_source(self):
                return self.source

            def fork_origin(self):
                return self.fork

            def current_cron_execution(self):
                return self.cron

        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HERMES_HOME": d}, clear=True):
            ctx = Context()
            module.register(ctx)
            args = {
                "tool_name": "terminal",
                "result": "hello " * 2000,
                "session_id": "s1",
                "conversation_id": "c",
                "tool_call_id": "call",
            }
            ctx.observe(request={"tools": [{"name": "omr_buffer_query"}]}, session_id="s1")
            self.assertIsNone(ctx.hook(**args))
            self.assertEqual(ctx.section["content"]({}), "")
            ctx.settings["buffer_enabled"] = True
            self.assertIsNone(ctx.hook(**dict(args, tool_call_id="")))
            with patch.dict(os.environ, {"HERMES_KANBAN_TASK": "yes"}):
                self.assertIsNone(ctx.hook(**args))
            ctx.cron = {}
            self.assertIsNone(ctx.hook(**args))
            ctx.cron = None
            ctx.source = "discord"
            self.assertIsNone(ctx.hook(**args))
            ctx.source = "cli"
            ctx.fork = "fork"
            self.assertIsNone(ctx.hook(**args))
            ctx.fork = ""
            ctx.child = True
            self.assertIsNone(ctx.hook(**args))
            ctx.settings["delegation_enabled"] = True
            self.assertIn("b1", ctx.hook(**args))
            ctx.settings["buffer_enabled"] = False
            result = json.loads(ctx.tool["handler"]({"buffer_id": "b1"}, session_id="s2", conversation_id="c"))
            self.assertIn("hello", result["text"])
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HERMES_HOME": d}, clear=True):
            ctx = Context()
            ctx.settings = {"threshold_chars": 10}
            ctx.child = False
            module.register(ctx)
            ctx.observe(request={"tools": [{"name": "omr_buffer_query"}]}, session_id="s1")
            with patch.object(module, "ContextBuffer", side_effect=__import__("sqlite3").OperationalError("private")):
                with self.assertLogs(level="WARNING") as logs:
                    self.assertIsNone(ctx.hook(**args))
                self.assertNotIn("private", str(logs.output))

    def test_overlay_modes(self):
        with tempfile.TemporaryDirectory() as d:
            for mode in ("full", "buffer-only", "delegation-only"):
                out = Path(d) / mode
                subprocess.run(
                    [sys.executable, "-B", str(PLUGIN / "overlay.py"), str(out), "--mode", mode],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                config = (out / "config.yaml").read_text()
                self.assertIn("bench-usage", config)
                self.assertIn("omr_v2", config)
                self.assertIn('"buffer_enabled": ' + ("false" if mode == "delegation-only" else "true"), config)
                self.assertIn('"delegation_enabled": ' + ("false" if mode == "buffer-only" else "true"), config)
                self.assertTrue((out / "plugins/omr-v2/omr_v2/__init__.py").is_file())
                self.assertEqual("delegation: " in config, mode != "buffer-only")
                copied = out / "plugins/omr-v2/__init__.py"
                code = f'import importlib.util; s=importlib.util.spec_from_file_location("plugin", {str(copied)!r}); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); assert m.ContextBuffer.__module__ == "omr_v2.buffer"'
                subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=d, check=True, capture_output=True)

    def test_buffer_only_threshold_arms(self):
        with tempfile.TemporaryDirectory() as d:
            for threshold in (2500, 5000):
                out = Path(d) / str(threshold)
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(PLUGIN / "overlay.py"),
                        str(out),
                        "--mode",
                        "buffer-only",
                        "--threshold",
                        str(threshold),
                    ],
                    check=True,
                )
                config = (out / "config.yaml").read_text()
                self.assertIn(f'"threshold_chars": {threshold}', config)
                self.assertIn('"delegation_enabled": false', config)
                buffer = ContextBuffer(out / "test.db", BufferConfig(threshold_chars=threshold))
                middle = buffer.intercept("terminal", "x" * 3000)[1]
                self.assertEqual(middle is not None, threshold == 2500)
                self.assertIsNotNone(buffer.intercept("terminal", "x" * (threshold + 1))[1])
                self.assertIsNone(buffer.intercept("read_file", "x" * 7999)[1])
                self.assertIsNotNone(buffer.intercept("read_file", "x" * 8001)[1])

    def test_local_overlay(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "overlay"
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(PLUGIN / "overlay.py"),
                    str(out),
                    "--delegation-policy",
                    "proactive",
                    "--local-base-url",
                    "http://127.0.0.1:8080/v1",
                    "--local-model",
                    "local-model",
                ],
                check=True,
                capture_output=True,
            )
            text = (out / "config.yaml").read_text()
            self.assertIn('"delegation_policy": "proactive"', text)
            line = next(line for line in text.splitlines() if line.startswith("delegation: "))
            routes = json.loads(line[len("delegation: ") :])["backends"]["omr_v2"]["routes"]
            self.assertEqual([r["model"] for r in routes[:2]], ["local-model", "local-model"])
            self.assertEqual(routes[0]["base_url"], "http://127.0.0.1:8080/v1")
            self.assertIn("provider", routes[2])


if __name__ == "__main__":
    unittest.main()
