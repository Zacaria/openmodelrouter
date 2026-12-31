import http.client
import http.server
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from tools.savings import codex_harbor as bench


class Tests(unittest.TestCase):
    def test_relay(self):
        received = []

        class Upstream(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(
                    (self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"])))
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    b'data: {"type":"response.completed","response":{"model":"gpt-6-luna","usage":{"input_tokens":1}}}\n\n'
                )

            def log_message(self, *args):
                pass

        up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                auth = root / "auth.json"
                auth.write_text(json.dumps({"tokens": {"access_token": "fake-secret", "account_id": "fake-account"}}))
                server = bench.Relay(root / "state", "dummy", f"http://127.0.0.1:{up.server_port}/v1/responses", auth)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:

                    def request(path, key):
                        s = socket.socket(socket.AF_UNIX)
                        s.connect(str(root / "state/sock/omr.sock"))
                        body = b'{"model":"gpt-6-luna","input":"private prompt"}'
                        s.sendall(
                            b"POST "
                            + path.encode()
                            + b" HTTP/1.1\r\nHost: local\r\nAuthorization: Bearer "
                            + key.encode()
                            + b"\r\nContent-Length: "
                            + str(len(body)).encode()
                            + b"\r\n\r\n"
                            + body
                        )
                        f = s.makefile("rb")  # noqa: F841 - retain socket file lifetime
                        r = http.client.HTTPResponse(s)
                        r.begin()
                        data = r.read()
                        s.close()
                        return r.status, data

                    self.assertEqual(request("/bad", "dummy")[0], 404)
                    self.assertEqual(request("/v1/responses", "wrong")[0], 401)
                    self.assertEqual(request("/v1/responses", "dummy")[0], 200)
                    self.assertEqual(received[0][0], "Bearer fake-secret")
                    text = (root / "state/responses.jsonl").read_text()
                    self.assertNotIn("fake-secret", text)
                    self.assertNotIn("private prompt", text)
                    self.assertEqual(json.loads(text)["model"], "gpt-6-luna")
                    self.assertEqual(json.loads(text)["usage"]["input_tokens"], 1)
                finally:
                    server.shutdown()
                    server.server_close()
        finally:
            up.shutdown()
            up.server_close()

    @unittest.skipUnless(shutil.which("codex"), "Codex CLI not installed")
    def test_codex_advertises_reader(self):
        captured = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                captured.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                (root / "reader.toml").write_text(bench.reader_toml())
                cfg = bench.config("sol-luna", server.server_port, str(root / "reader.toml"))
                provider = cfg["model_providers"]["omr_desktop"]
                (root / "config.toml").write_text(
                    'model_provider = "omr_desktop"\nmodel_reasoning_effort = "medium"\n[features]\nmulti_agent = true\n[model_providers.omr_desktop]\n'
                    + "\n".join(f"{k} = {json.dumps(v)}" for k, v in provider.items())
                    + '\n[agents.reader]\ndescription = "Read the repository and run tests for the main agent."\nconfig_file = '
                    + json.dumps(str(root / "reader.toml"))
                    + "\n"
                )
                env = {
                    "PATH": os.environ["PATH"],
                    "HOME": d,
                    "CODEX_HOME": d,
                    "OMR_DESKTOP_KEY": "dummy",
                    "NO_PROXY": "*",
                }
                subprocess.run(
                    [
                        shutil.which("codex"),
                        "exec",
                        "--skip-git-repo-check",
                        "--json",
                        "-m",
                        "gpt-6.1-sol",
                        "offline probe",
                    ],
                    cwd=d,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
                self.assertTrue(captured)

                def objects(value):
                    if isinstance(value, dict):
                        yield value
                        for v in value.values():
                            yield from objects(v)
                    elif isinstance(value, list):
                        for v in value:
                            yield from objects(v)

                self.assertTrue(
                    any(x.get("name") == "spawn_agent" and "reader" in json.dumps(x) for x in objects(captured[0])),
                    json.dumps(captured[0])[:2000],
                )
        finally:
            server.shutdown()
            server.server_close()

    def test_report(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            task = "sample"
            job = root / "jobs/sol-luna" / task / "trial"
            job.mkdir(parents=True)
            (job / "result.json").write_text(
                json.dumps(
                    {
                        "task_name": task,
                        "started_at": "2026-01-01T00:00:00+00:00",
                        "verifier_result": {"rewards": {"reward": 1}},
                        "agent_execution": {
                            "started_at": "2026-01-01T00:00:00+00:00",
                            "finished_at": "2026-01-01T00:00:10+00:00",
                        },
                    }
                )
            )
            sessions = job / "agent/sessions"
            sessions.mkdir(parents=True)
            (sessions / "child.jsonl").write_text(
                "\n".join(
                    map(
                        json.dumps,
                        [
                            {
                                "type": "session_meta",
                                "payload": {
                                    "id": "child",
                                    "source": {"subagent": {"thread_spawn": {"parent_thread_id": "p"}}},
                                },
                            },
                            {
                                "type": "response_item",
                                "payload": {
                                    "type": "custom_tool_call",
                                    "name": "exec",
                                    "input": 'await tools.apply_patch("x")',
                                },
                            },
                        ],
                    )
                )
            )
            state = root / "state/sol-luna" / task
            state.mkdir(parents=True)
            (state / "responses.jsonl").write_text(
                "\n".join(
                    json.dumps(
                        {
                            "model": m,
                            "effort": e,
                            "usage": {
                                "input_tokens": 100,
                                "input_tokens_details": {"cached_tokens": 40},
                                "output_tokens": 10,
                            },
                        }
                    )
                    for m, e in [("gpt-6.1-sol", "medium"), ("gpt-6-luna", "low")]
                )
            )
            bench.report(root, root / "out")
            row = json.loads((root / "out/trials.jsonl").read_text())
            self.assertEqual(row["details"]["delegations"], 1)
            self.assertEqual(row["details"]["reader_deviations"], 1)
            self.assertEqual(len(row["models"]), 2)
            self.assertGreater(row["usd"], 0)


if __name__ == "__main__":
    unittest.main()
