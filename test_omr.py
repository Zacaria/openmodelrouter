import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import omr


class ConfigurationTest(unittest.TestCase):
    def test_missing_routes(self):
        with self.assertRaisesRegex(ValueError, "routes"):
            omr.configure({"default_route": "local"})

    def test_missing_protocol_names_route_and_field(self):
        route = {"url": "http://127.0.0.1/v1", "model": "example"}
        with self.assertRaises(ValueError) as error:
            omr.configure({"routes": {"primary": route}, "default_route": "primary"})
        self.assertIn("primary", str(error.exception))
        self.assertIn("protocol", str(error.exception))

    def test_string_route_names_invalid_entry(self):
        with self.assertRaises(ValueError) as error:
            omr.configure({"routes": {"primary": "example"}, "default_route": "primary"})
        self.assertIn("primary", str(error.exception))
        self.assertIn("route", str(error.exception).lower())

    def test_s1d1_missing_weights(self):
        decision = {"type": "s1d1", "threshold": 0.5, "low_route": "low", "high_route": "high"}
        routes = {"low": {"model": "small"}, "high": {"model": "large"}}
        with self.assertRaisesRegex(ValueError, "weights"):
            omr.configure({"routes": routes, "default_route": "low", "decision": decision})

    def test_invalid_decision_command_at_startup(self):
        for fields in ({}, {"command": "run"}, {"command": []}, {"command": ["run", ""]}, {"command": ["run", 1]}):
            with self.subTest(fields=fields):
                decision = {"type": "command", "public_prompts": True, **fields}
                with self.assertRaisesRegex(ValueError, "command"):
                    omr.configure(
                        {"routes": {"local": {"model": "example"}}, "default_route": "local", "decision": decision}
                    )

    def test_serve_reports_invalid_config_in_one_line(self):
        route = {"url": "http://127.0.0.1/v1", "model": "example"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "config.json")
            path.write_text(json.dumps({"routes": {"primary": route}, "default_route": "primary"}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", omr.__file__, "serve", "--config", str(path), "--port", "0"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=10,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 1, result.stdout)
        self.assertIn("primary", result.stdout)
        self.assertIn("protocol", result.stdout)


class GatewayTest(unittest.TestCase):
    def test_fixed_chat_passes_tools_and_upstream_identity(self):
        seen = []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                body = json.dumps(
                    {"model": "real-model", "choices": [{"message": {"tool_calls": [{"id": "one"}]}}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = HTTPServer(("127.0.0.1", 0), Upstream)
        Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as d:
            config = {
                "routes": {
                    "local": {
                        "url": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                        "model": "real-model",
                        "protocol": "chat",
                    }
                },
                "default_route": "local",
                "decision": {"type": "fixed"},
            }
            Path(d, "config.json").write_text(json.dumps(config))
            p = subprocess.Popen(
                [sys.executable, "omr.py", "serve", "--config", str(Path(d, "config.json")), "--port", "0"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                line = p.stdout.readline().strip()
                if not line.isdigit():
                    self.fail(f"gateway failed to start: {p.stderr.read()}")
                payload = {
                    "model": "open-model-router",
                    "messages": [{"role": "user", "content": "hello"}],
                    "tools": [{"type": "function", "function": {"name": "f"}}],
                }
                req = urllib.request.Request(
                    f"http://127.0.0.1:{line}/v1/chat/completions",
                    json.dumps(payload).encode(),
                    {"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=3) as response:
                    result = json.load(response)
                self.assertEqual(result["model"], "real-model")
                self.assertEqual(result["choices"][0]["message"]["tool_calls"][0]["id"], "one")
                self.assertEqual(seen[0][1], dict(payload, model="real-model"))
            finally:
                p.terminate()
                p.wait(timeout=3)
                p.stdout.close()
                p.stderr.close()
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
