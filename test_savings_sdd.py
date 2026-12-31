import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class RunTest(unittest.TestCase):
    def test_driver_starts_and_stops_owned_processes(self):
        import json
        import tempfile
        from types import SimpleNamespace

        from tools.savings import sdd_bench as b

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            sdd, root = base / "sdd", base / "run"
            sdd.mkdir()
            (sdd / ".source-commit").write_text("fixture")
            args = SimpleNamespace(
                directory=root, sdd=sdd, reps=1, engine_python="python", j=1, quota_stop=90, quota_budget=5
            )
            processes = []

            class Process:
                def __init__(self):
                    self.stopped = False

                def poll(self):
                    return 0 if self.stopped else None

                def terminate(self):
                    self.stopped = True

                def wait(self, timeout=None):
                    return 0

            def spawn(command, **kwargs):
                process = Process()
                processes.append(process)
                if command[0] == "socat":
                    (root / "sock/omr.sock").touch()
                else:
                    (root / "state/engine.json").write_text(
                        json.dumps({"port": 12345, "key": "fixture", "arms": {"haiku": "model"}})
                    )
                return process

            from contextlib import nullcontext

            cli = SimpleNamespace()
            with (
                patch.object(b.subprocess, "Popen", side_effect=spawn),
                patch.object(b.socket, "create_connection", return_value=nullcontext()),
                patch.object(b, "run_trials", return_value=0) as trials,
            ):
                self.assertEqual(b.run(args, cli, ["toy"], ["haiku"]), 0)
            self.assertTrue(all(p.stopped for p in processes))
            self.assertEqual(cli.JOBS, root / "jobs")
            self.assertEqual(trials.call_count, 1)

    def test_trial_loop_skips_finished_and_stops_at_quota(self):
        import tempfile
        from types import SimpleNamespace

        from tools.savings import sdd_bench as b

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("jobs", "results"):
                (root / name).mkdir()
            (root / "runs.jsonl").write_text('{"rep":1,"case":"one","arm":"haiku"}\n')
            calls = []
            cli = SimpleNamespace(
                claude_week_used=lambda: next(quotas),
                wait_claude_token=lambda: True,
                trial_dir=lambda slug: None,
                _run_trial=lambda item: (
                    calls.append(item["arm"])
                    or {
                        "tests": {"passed": 0, "total": 1},
                        "cost": {"duration_s": 2},
                        "error": "infra: broken",
                        "versions": {},
                        "po_questions": 0,
                    }
                ),
            )
            quotas = iter([10, 11])
            args = SimpleNamespace(j=1, quota_stop=11, quota_budget=5)
            with patch.object(
                b,
                "build_item",
                side_effect=lambda cli, root, sdd, rep, case, arm, model: {
                    "rep": rep,
                    "case": case,
                    "arm": arm,
                    "slug": arm,
                },
            ):
                b.run_trials(
                    args, cli, root, root, ["one"], ["haiku", "economy", "quality"], {"economy": "a", "quality": "b"}, 1
                )
            self.assertEqual(calls, ["economy"])
            self.assertEqual(len(b.read_rows(root / "runs.jsonl")), 1)
            self.assertEqual(len(b.read_rows(root / "infra.jsonl")), 1)


class SchedulingTest(unittest.TestCase):
    def test_trajectory_deduplicates_messages_and_sessions(self):
        import hashlib
        import json
        import tempfile
        from types import SimpleNamespace

        from tools.savings.sdd_bench import trajectory

        with tempfile.TemporaryDirectory() as directory:
            trial = Path(directory)
            (trial / "agent").mkdir()
            event = {
                "session_id": "session",
                "type": "assistant",
                "message": {
                    "id": "message",
                    "usage": {"cache_creation": {"ephemeral_5m_input_tokens": 3, "ephemeral_1h_input_tokens": 7}},
                },
            }
            (trial / "agent/trajectory.raw.jsonl").write_text((json.dumps({"event": event}) + "\n") * 2)
            self.assertEqual(
                trajectory(SimpleNamespace(trial_dir=lambda slug: trial), "slug"),
                ([hashlib.sha256(b"session").hexdigest()[:16]], 3, 7),
            )

    def test_item_is_unique_per_arm_and_keeps_the_key_out_of_the_command(self):
        from types import SimpleNamespace

        from tools.savings.sdd_bench import build_item

        command = "PYTHONPATH=x harbor run -a sdd.agents:SddClaudeCode -m claude-opus -o jobs --job-name old"
        cli = SimpleNamespace(
            docker_shell=lambda c: c,
            matrix=lambda *a, **k: iter(
                [{"case": "one", "protocol": "one-shot", "rep": 1, "slug": "old", "command": command}]
            ),
        )
        with patch.dict(os.environ, {"OMR_SDD_BENCH_KEY": "fixture-key"}):
            item = build_item(cli, Path("/run"), Path("/sdd"), 2, "one", "economy", "omr/economy")
        self.assertEqual(
            (item["rep"], item["case"], item["arm"], item["slug"]), (2, "one", "economy", "sdd-one-economy-2")
        )
        self.assertEqual(item["result"], Path("/run/results/sdd-one-economy-2.json"))
        self.assertIn("-m omr/economy", item["command"])
        self.assertIn("sdd_agent:OmrSddClaudeCode", item["command"])
        self.assertNotIn("fixture-key", item["command"])

    def test_resume_and_quota_limits(self):
        from tools.savings.sdd_bench import pending, quota_allows

        rows = [{"rep": 1, "case": "one", "arm": "haiku"}]
        self.assertEqual(
            list(pending(["one", "two"], ["haiku", "quality"], 1, rows)),
            [(1, "one", "quality"), (1, "two", "quality"), (1, "two", "haiku")],
        )
        self.assertTrue(quota_allows(40, 35, 90, 6))
        self.assertFalse(quota_allows(41, 35, 90, 6))
        self.assertFalse(quota_allows(90, 35, 90, 100))
        self.assertFalse(quota_allows(None, 35, 90, 100))


class ReportTest(unittest.TestCase):
    def test_incomplete_rep_excluded_and_orphans_refused(self):
        import json
        import tempfile

        from tools.savings.sdd_bench import report

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest.json").write_text(
                json.dumps({"cases": ["one"], "arms": ["haiku", "quality"], "reps": 2, "commit": "abc"})
            )
            rows = [
                {
                    "rep": rep,
                    "case": "one",
                    "arm": arm,
                    "sessions": [f"{rep}-{arm}"],
                    "tests": {"passed": 2, "total": 3},
                    "seconds": 1,
                    "po_questions": 0,
                    "error": None,
                }
                for rep, arm in [(1, "haiku"), (1, "quality"), (2, "haiku")]
            ]
            receipts = [
                {
                    "session": row["sessions"][0],
                    "status": "completed",
                    "model_observed": "claude-haiku-5-5",
                    "usage": {"input_tokens": 1000000},
                }
                for row in rows
            ]
            (root / "runs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            (root / "state").mkdir()
            (root / "state/receipts.jsonl").write_text("".join(json.dumps(row) + "\n" for row in receipts))
            result = report(root)
            self.assertEqual(result["complete_reps"], [1])
            self.assertEqual(result["totals"]["haiku"]["trials"], 1)
            self.assertAlmostEqual(result["totals"]["haiku"]["usd"], 0.5)
            (root / "infra.jsonl").write_text(json.dumps({"sessions": ["failed"]}) + "\n")
            with (root / "state/receipts.jsonl").open("a") as f:
                f.write(json.dumps({"session": "failed", "status": "completed"}) + "\n")
            self.assertEqual(report(root)["infra_attempts"], 1)
            with (root / "state/receipts.jsonl").open("a") as f:
                f.write(json.dumps({"session": "orphan", "status": "completed"}) + "\n")
            with self.assertRaisesRegex(ValueError, "unattributed"):
                report(root)


class EngineTest(unittest.TestCase):
    def test_bench_authorization_keeps_host_and_origin_guards(self):
        import tempfile
        from email.message import Message

        from tools.savings.sdd_bench import BenchRuntime

        with tempfile.TemporaryDirectory() as directory:
            runtime = BenchRuntime(Path(directory), "fixture")
            headers = Message()
            headers["Host"] = "127.0.0.1:12345"
            headers["X-OMR-Bench-Key"] = "fixture"
            headers["Authorization"] = "Bearer client-login"
            self.assertTrue(runtime.authorized(headers, 12345))
            headers.replace_header("X-OMR-Bench-Key", "wrong")
            self.assertFalse(runtime.authorized(headers, 12345))
            headers.replace_header("X-OMR-Bench-Key", "fixture")
            headers["Origin"] = "https://example.com"
            self.assertFalse(runtime.authorized(headers, 12345))


class RoutingTest(unittest.TestCase):
    def test_local_anthropic_routing_and_header_boundary(self):
        import json
        import tempfile
        import threading
        import urllib.error
        import urllib.request
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        import omr
        from desktop_engine import default_config
        from test_desktop import connection
        from tools.savings.sdd_bench import BenchRuntime

        seen = []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((data["model"], self.headers.get("Authorization"), self.headers.get("X-OMR-Bench-Key")))
                body = json.dumps(
                    {
                        "id": "msg_fixture",
                        "type": "message",
                        "role": "assistant",
                        "model": data["model"],
                        "content": [{"type": "text", "text": "ok"}],
                        "stop_reason": "end_turn",
                        "usage": {"input_tokens": 10, "output_tokens": 1},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as directory:
            runtime = BenchRuntime(Path(directory), "fixture-key")
            config = default_config()
            c = connection("haiku", 1, 1)
            c["url"] = f"http://127.0.0.1:{upstream.server_port}/v1"
            c["models"][0]["protocols"] = ["anthropic"]
            for name, quality in [("sonnet", 2), ("opus", 3)]:
                m = connection(name, quality, quality * 2)["models"][0]
                m["protocols"] = ["anthropic"]
                c["models"].append(m)
            config["connections"] = [c]
            runtime.save_config(config, runtime.revision)
            level = [1]
            runtime.classifier = lambda *a: {"required_quality": level[0], "reason": "simple"}
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                omr.handler(
                    {
                        "routes": {"unused": {"url": "http://127.0.0.1:1/v1", "model": "unused", "protocol": "chat"}},
                        "default_route": "unused",
                        "decision": {"type": "fixed"},
                    },
                    desktop=runtime,
                ),
            )
            runtime.port = server.server_port
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def request(model, key="fixture-key"):
                payload = json.dumps(
                    {"model": model, "max_tokens": 10, "messages": [{"role": "user", "content": "hello"}]}
                ).encode()
                req = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}/v1/messages",
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-OMR-Bench-Key": key,
                        "Authorization": "Bearer fixture-client",
                    },
                )
                with urllib.request.urlopen(req, timeout=15) as response:
                    return json.load(response)

            try:
                for level[0], expected in [(1, "haiku"), (2, "sonnet"), (3, "opus")]:
                    request("omr/economy")
                    self.assertEqual(seen[-1][0], expected)
                for level[0] in (1, 2, 3):
                    request("omr/balanced")
                    self.assertNotEqual(seen[-1][0], "haiku")
                    request("omr/quality")
                    self.assertEqual(seen[-1][0], "opus")
                    request(f"direct/{c['id']}/{c['models'][0]['id']}")
                    self.assertEqual(seen[-1][0], "haiku")
                before = len(seen)
                with self.assertRaises(urllib.error.HTTPError):
                    request("omr/economy", "wrong")
                self.assertEqual(len(seen), before)
                self.assertTrue(all(auth == "Bearer fixture-client" and key is None for _, auth, key in seen))
                text = (Path(directory) / "receipts.jsonl").read_text()
                self.assertNotIn("fixture-client", text)
                self.assertNotIn("fixture-key", text)
            finally:
                server.shutdown()
                server.server_close()
                upstream.shutdown()
                upstream.server_close()


class AgentTest(unittest.TestCase):
    def test_agent_preserves_model_and_adds_routing_environment(self):
        class Base:
            def baseline_env(self, n):
                return ["-e", "EXISTING=yes"]

        class Bridge:
            pass

        agents = types.ModuleType("sdd.agents")
        agents.SddClaudeCode = Base
        sdd = types.ModuleType("sdd")
        sdd.__path__ = []
        bridge = types.ModuleType("tbench_agent")
        bridge.Bridged = Bridge
        spec = importlib.util.spec_from_file_location("sdd_agent_test", ROOT / "tools/savings/sdd_agent.py")
        module = importlib.util.module_from_spec(spec)
        with (
            patch.dict(sys.modules, {"sdd": sdd, "sdd.agents": agents, "tbench_agent": bridge}),
            patch.dict(os.environ, {"OMR_TBENCH_PORT": "12345", "OMR_SDD_BENCH_KEY": "fixture"}),
        ):
            spec.loader.exec_module(module)
            agent = module.OmrSddClaudeCode()
            agent.model_name = "direct/connection/model"
            self.assertEqual(agent._model(), "direct/connection/model")
            args = agent.baseline_env(1)
            self.assertEqual(args[:2], ["-e", "EXISTING=yes"])
            self.assertIn("ANTHROPIC_CUSTOM_HEADERS", args)
            env = dict(item.split("=", 1) for item in args[1::2] if "=" in item)
            self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:12345")
            for name in (
                "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                "ANTHROPIC_DEFAULT_SONNET_MODEL",
                "ANTHROPIC_DEFAULT_OPUS_MODEL",
                "CLAUDE_CODE_SUBAGENT_MODEL",
            ):
                self.assertEqual(env[name], agent.model_name)
            self.assertEqual(env["CLAUDE_CODE_EFFORT_LEVEL"], "medium")
            self.assertEqual(env["NO_PROXY"], "127.0.0.1,localhost")
            self.assertEqual(env["no_proxy"], env["NO_PROXY"])


if __name__ == "__main__":
    unittest.main()
