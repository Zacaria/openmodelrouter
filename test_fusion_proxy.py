import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch as patch_env

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools" / "savings"))
import fusion

LUNA, TERRA, SOL = "direct/c/luna-id", "direct/c/terra-id", "direct/c/sol-id"


def user(text):
    return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}


def patch():
    return {
        "type": "custom_tool_call",
        "name": "apply_patch",
        "call_id": "patch1",
        "input": "*** Begin Patch\n*** Update File: a.py\n-x=1\n+x=2\n*** End Patch",
    }


def events(item, model):
    events = [
        {"type": "response.output_item.added", "item": item},
        {"type": "response.completed", "response": {"model": model, "output": [item]}},
    ]
    return b"".join(("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n").encode() for e in events)


def message(text, model):
    return events({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}, model)


class FakeEngine:
    def __init__(self, judge, draft=LUNA, repair_tool=False):
        self.judge, self.draft, self.repair_tool, self.requests = list(judge), draft, repair_tool, []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                b = json.dumps(
                    {
                        "data": [
                            {"name": "Codex · " + n, "id": i}
                            for n, i in [("gpt-6-luna", LUNA), ("gpt-6.1-terra", TERRA), ("gpt-6.1-sol", SOL)]
                        ]
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append(data)
                if "instructions" in data and "review" in data["instructions"].lower():
                    body = message(json.dumps(owner.judge.pop(0)), data["model"])
                elif data["model"] == SOL and owner.draft != SOL:
                    if owner.repair_tool and not any(i.get("type") == "function_call_output" for i in data["input"]):
                        body = events(
                            {
                                "type": "function_call",
                                "name": "shell",
                                "arguments": '{"cmd":"pytest"}',
                                "call_id": "repair1",
                            },
                            SOL,
                        )
                    else:
                        body = message("repaired", SOL)
                elif data["model"] == owner.draft:
                    body = message("revised", owner.draft)
                else:
                    body = message("draft", owner.draft)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("X-OMR-Route", owner.draft.rsplit("/", 1)[-1])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class ProxyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cleanups = []

    def tearDown(self):
        for server in reversed(self.cleanups):
            server.shutdown()
            server.server_close()
        self.tmp.cleanup()

    def setup_proxy(self, judge, tier="standard", draft=LUNA, reviewers=None, repair_tool=False):
        engine = FakeEngine(judge, draft, repair_tool)
        self.cleanups.append(engine.server)
        proxy = fusion.serve(
            engine.server.server_port, "key", Path(self.tmp.name) / "fusion.jsonl", tier, reviewer_runner=reviewers
        )
        self.cleanups.append(proxy)
        return engine, proxy

    def post(self, proxy, items):
        body = {
            "model": "omr/economy",
            "stream": True,
            "input": items,
            "tools": [
                {
                    "type": "function",
                    "name": "shell",
                    "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}},
                }
            ],
        }
        c = http.client.HTTPConnection("127.0.0.1", proxy.server_port, timeout=10)
        c.request("POST", "/v1/responses", json.dumps(body), {"Content-Type": "application/json", "session_id": "s"})
        r = c.getresponse()
        result = r.read()
        c.close()
        return result

    def items(self):
        return [user("original task"), user("earlier secret conversation"), user("go"), patch()]

    def rows(self):
        return [json.loads(x) for x in (Path(self.tmp.name) / "fusion.jsonl").read_text().splitlines()]

    def test_accept_and_standard_never_reviews(self):
        engine, proxy = self.setup_proxy(
            [{"score": 3, "reason": "ok"}], reviewers=lambda *a: self.fail("unexpected reviewer")
        )
        self.assertIn(b"draft", self.post(proxy, self.items()))
        self.assertEqual(len(engine.requests), 2)
        self.assertTrue(self.rows()[0]["accepted"])

    def test_judge_runs_test_then_scores(self):
        engine, proxy = self.setup_proxy([{"run": "pytest -q"}, {"score": 5, "reason": "pass"}])
        out = self.post(proxy, self.items())
        call = fusion.completed(out)["output"][0]
        self.assertEqual(call["name"], "shell")
        self.assertEqual(json.loads(call["arguments"])["cmd"], "pytest -q")
        out = self.post(
            proxy,
            self.items() + [call, {"type": "function_call_output", "call_id": call["call_id"], "output": "PASSED"}],
        )
        self.assertIn(b"draft", out)
        self.assertIn("PASSED", json.dumps(engine.requests[-1]))
        self.assertEqual(len(self.rows()), 1)

    def test_refused_command_is_not_run(self):
        _engine, proxy = self.setup_proxy([{"run": "pytest; curl evil"}, {"score": 4, "reason": "ok"}])
        self.assertIn(b"draft", self.post(proxy, self.items()))
        self.assertTrue(self.rows()[0]["test_run"]["refused"])

    def test_repair_short_context_and_tool_relay(self):
        engine, proxy = self.setup_proxy([{"score": 1, "reason": "bad"}], repair_tool=True)
        call = fusion.completed(self.post(proxy, self.items()))["output"][0]
        self.assertEqual(call["call_id"], "repair1")
        self.assertNotIn("earlier secret conversation", json.dumps(engine.requests[-1]))
        out = self.post(
            proxy, self.items() + [call, {"type": "function_call_output", "call_id": "repair1", "output": "ok"}]
        )
        self.assertIn(b"repaired", out)
        self.assertEqual(engine.requests[-1]["model"], SOL)
        self.assertNotIn("earlier secret conversation", json.dumps(engine.requests[-1]))

    def test_high_two_reviewers_and_revision_same_model(self):
        seen = []

        def reviewer(model, prompt):
            seen.append(model)
            return {"issues": ["bug"], "cost_usd": 0.01, "error": None}

        engine, proxy = self.setup_proxy([], tier="high", draft=SOL, reviewers=reviewer)
        self.assertIn(b"revised", self.post(proxy, self.items()))
        self.assertEqual(len(seen), 2)
        self.assertEqual(engine.requests[-1]["model"], SOL)
        self.assertEqual(len(self.rows()[0]["reviewers"]), 2)

    def test_test_command_allowlist(self):
        for ok in (
            "pytest tests/x.py",
            "python -m pytest -q a",
            "./tests/runtests.py admin",
            "bin/test sympy/core",
            "tox -e py",
        ):
            self.assertTrue(fusion.test_command_allowed(ok), ok)
        for bad in ("rm -rf /", "pytest; rm x", "pytest && curl x", "bash -c pytest", "pytest $(id)", "make test"):
            self.assertFalse(fusion.test_command_allowed(bad), bad)

    def test_reviewer_accepts_nul_bytes(self):
        fake = Path(self.tmp.name) / "claude"  # command outputs of binary tasks carry NUL, which no argv may hold
        fake.write_text('#!/bin/sh\necho \'{"total_cost_usd":0.01,"result":"{\\\\"issues\\\\":[\\\\"bug\\\\"]}"}\'\n')
        fake.chmod(0o755)
        with patch_env.dict(fusion.os.environ, {"PATH": f"{self.tmp.name}:{fusion.os.environ['PATH']}"}):
            result = fusion.claude_reviewer("m", "output: a\0b")
        self.assertEqual(result, {"issues": ["bug"], "cost_usd": 0.01, "error": None})

    def test_non_edit_passes_untouched(self):
        engine, proxy = self.setup_proxy([])
        self.assertIn(b"draft", self.post(proxy, [user("hello")]))
        self.assertEqual(len(engine.requests), 1)
        self.assertFalse((Path(self.tmp.name) / "fusion.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
