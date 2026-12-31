"""Offline Codex session routing through the real desktop gateway."""

import http.client
import io
import json
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import omr
from desktop_engine import Runtime, default_config
from test_desktop import connection
from test_desktop_subscriptions import CREDENTIALS


def stream(model):
    events = [
        ("response.created", {"response": {"id": "resp_1", "status": "in_progress", "model": model}}),
        (
            "response.output_item.done",
            {
                "item": {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": "private-answer"}],
                }
            },
        ),
        (
            "response.completed",
            {
                "response": {
                    "id": "resp_1",
                    "status": "completed",
                    "model": model,
                    "usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13},
                }
            },
        ),
    ]
    return "".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n" for name, data in events).encode()


class MixedRoutes(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.calls = []
        calls = self.calls
        self.ndjson_body = False
        test = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, data))
                body = stream(data["model"])
                if test.ndjson_body:
                    body = b"".join(
                        json.dumps({"type": t}).encode() + b"\n" for t in ("response.created", "response.completed")
                    )
                self.send_response(200)
                # Like Ollama: a Responses stream with tools is labelled NDJSON but carries SSE frames.
                self.send_header("Content-Type", "application/x-ndjson" if data.get("tools") else "text/event-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = self.server(Upstream)
        self.runtime = Runtime(self.directory, "k" * 48)
        self.local = connection("local-model", quality=1, price=0)
        self.local["url"] = f"http://127.0.0.1:{upstream.server_port}/v1"
        self.local["models"][0]["protocols"] = ["responses"]
        self.subscription = connection("codex-model", quality=3, price=1.25)
        self.subscription.update(url="https://chatgpt.com/backend-api/codex", transport="pi-ai", subscription="codex")
        self.subscription["models"][0].update(protocols=["responses"], output_price=10)
        config = default_config()
        config["connections"] = [self.local, self.subscription]
        self.runtime.save_config(config, 0)
        self.runtime.secrets[self.subscription["id"]] = json.dumps(CREDENTIALS)

        def classify(context, candidates, stopped, deadline):
            last = next(m for m in reversed(context["messages"]) if m.get("role") == "user")
            hard = "HARD" in json.dumps(last["content"])
            return {"required_quality": 3 if hard else 1, "reason": "reasoning" if hard else "simple"}

        self.runtime.classifier = classify
        self.gateway = self.server(
            omr.handler(
                {
                    "routes": {"unused": {"url": self.local["url"], "model": "unused", "protocol": "responses"}},
                    "default_route": "unused",
                },
                desktop=self.runtime,
            )
        )
        self.runtime.port = self.gateway.server_port
        self.session = str(uuid.uuid4())
        body = io.BytesIO(stream("codex-model"))
        response = Mock(status=200, length=0)
        response.getheader.side_effect = lambda name, default=None: (
            "text/event-stream" if name.lower() == "content-type" else default
        )
        response.read1.side_effect = body.read
        adapter = Mock(sock=None, metadata={"model": "codex-model", "status": 200})
        adapter.getresponse.return_value = response
        self.sdk = self.enterContext(patch("desktop_pi.PiConnection", return_value=adapter))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("No provider network in offline test"))
        )

    def server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def request(self, items, headers=None):
        data = {
            "model": "omr/economy",
            "stream": True,
            "store": False,
            "tools": [
                {
                    "type": "function",
                    "name": "exec_command",
                    "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}},
                }
            ],
            "input": items,
            "include": ["reasoning.encrypted_content"],
        }
        client = http.client.HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=4)
        client.putrequest("POST", "/v1/responses")
        client.putheader("Content-Type", "application/json")
        client.putheader("Authorization", "Bearer " + self.runtime.key)
        for name, value in headers if headers is not None else [("session-id", self.session)]:
            client.putheader(name, value)
        body = json.dumps(data).encode()
        client.putheader("Content-Length", str(len(body)))
        client.endheaders(body)
        response = client.getresponse()
        status, result = response.status, response.read()
        client.close()
        return status, result

    def wait_row(self, count):
        deadline = time.monotonic() + 3
        while len(self.runtime.rows) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertGreaterEqual(len(self.runtime.rows), count)
        return self.runtime.rows[count - 1]

    def test_large_request_and_oversize_receipt(self):
        items = [
            {"role": "user", "content": [{"type": "input_text", "text": "hello"}]},
            {"type": "function_call_output", "call_id": "call_1", "output": "x" * 1_500_000},
            {"role": "user", "content": [{"type": "input_text", "text": "continue"}]},
        ]
        status, result = self.request(items)
        self.assertEqual(status, 200, result)
        self.assertEqual(self.calls[0][1]["input"][1]["output"], items[1]["output"])
        self.wait_row(1)
        client = http.client.HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=4)
        client.putrequest("POST", "/v1/responses")
        client.putheader("Content-Type", "application/json")
        client.putheader("Authorization", "Bearer " + self.runtime.key)
        client.putheader("Content-Length", str(32 * 1024 * 1024 + 1))
        client.endheaders()
        response = client.getresponse()
        self.assertEqual(response.status, 400)
        self.assertEqual(json.loads(response.read())["error"]["code"], "request_too_large")
        client.close()
        self.assertEqual(self.wait_row(2)["error"], "request_too_large")

    def test_codex_mixed_routes_and_tool_continuity(self):
        def msg(role, text):
            return {
                "role": role,
                "content": [{"type": "input_text" if role != "assistant" else "output_text", "text": text}],
            }

        items = [msg("developer", "private-instructions"), msg("user", "list files")]
        status, result = self.request(items)
        self.assertEqual(status, 200, result)
        row = self.wait_row(1)
        self.assertEqual((row["route"], row["status"]), (self.local["models"][0]["id"], "completed"))
        self.assertEqual(self.calls[0][0], "/v1/responses")
        items += [
            {"type": "function_call", "call_id": "call_1", "name": "exec_command", "arguments": '{"cmd":"ls"}'},
            {"type": "function_call_output", "call_id": "call_1", "output": "private-files"},
        ]
        status, result = self.request(items)
        row = self.wait_row(2)
        self.assertEqual(status, 200, (result, row.get("error")))
        self.assertEqual(
            (row["route"], row["status"], row["reason"]),
            (self.local["models"][0]["id"], "completed", "tool_continuity"),
        )
        self.assertEqual(len(self.calls), 2)
        items += [msg("assistant", "private-file-list"), msg("user", "HARD: design a lock-free queue")]
        status, result = self.request(items)
        self.assertEqual(status, 200, result)
        row = self.wait_row(3)
        self.assertEqual((row["route"], row["status"]), (self.subscription["models"][0]["id"], "completed"))
        self.sdk.assert_called_once()
        self.assertEqual(self.sdk.call_args.args[0]["subscription"], "codex")
        self.assertEqual(self.sdk.call_args.kwargs.get("session"), self.session)
        items += [
            {"type": "reasoning", "id": "rs_1", "encrypted_content": "private-encrypted"},
            msg("assistant", "private-design"),
            msg("user", "thanks, what is 2+2"),
        ]
        status, result = self.request(items)
        self.assertEqual(status, 200, result)
        row = self.wait_row(4)
        self.assertEqual((row["route"], row["status"]), (self.local["models"][0]["id"], "completed"))
        self.assertEqual(len(self.calls), 3)
        receipts = (self.directory / "receipts.jsonl").read_text()
        for text in ("list files", "HARD: design a lock-free queue", "thanks, what is 2+2", "private-", self.session):
            self.assertNotIn(text, receipts)

    def test_real_ndjson_body_is_refused(self):
        self.ndjson_body = True
        self.request([{"role": "user", "content": [{"type": "input_text", "text": "hello"}]}])
        row = self.wait_row(1)
        self.assertEqual((row["route"], row["status"]), (self.local["models"][0]["id"], "upstream_error"))

    def test_session_header_validation(self):
        items = [{"role": "user", "content": [{"type": "input_text", "text": "hello"}]}]
        other = str(uuid.uuid4())
        cases = [
            ([("session_id", self.session)], 200, None),
            ([("session-id", self.session), ("session_id", self.session)], 400, "ambiguous session"),
            ([("session-id", self.session), ("session-id", self.session)], 400, "ambiguous session"),
            ([("session_id", "gwk_410799347bc764e399be111b")], 200, None),  # Hermes: opaque, not a UUID
            ([("agent-session-id", "20261119_1")], 200, None),  # Goose: opaque, not a UUID
            ([("agent-session-id", "20261119_1"), ("session-id", self.session)], 400, "ambiguous session"),
            ([("X-Claude-Code-Session-Id", self.session)], 200, None),
            ([("X-Claude-Code-Session-Id", self.session), ("X-OMR-Session", other)], 400, "conflicting sessions"),
            ([("X-OMR-Session", "not-a-uuid")], 400, None),
            ([("X-OMR-Session", self.session), ("session-id", self.session)], 200, None),
            ([("X-OMR-Session", self.session), ("session-id", other)], 400, "conflicting sessions"),
        ]
        for headers, expected, error in cases:
            with self.subTest(headers=headers):
                count = len(self.runtime.rows)
                with patch.object(self.runtime, "safe_error", wraps=self.runtime.safe_error) as safe_error:
                    status, body = self.request(items, headers)
                    self.assertEqual(status, expected, body)
                    if error:
                        self.assertEqual(str(safe_error.call_args.args[0]), error)
                # Responses can finish before their receipt is recorded.
                self.wait_row(count + 1)
        for client in (
            [("session_id", "gwk_410799347bc764e399be111b")],
            [("agent-session-id", "20261119_1")],
            [("X-Claude-Code-Session-Id", str(uuid.uuid4()))],
        ):
            sessions = []
            for _ in range(2):
                count = len(self.runtime.rows)
                self.request(items, client)
                sessions.append(self.wait_row(count + 1)["session"])
            self.assertIsNotNone(sessions[0])
            self.assertEqual(sessions[0], sessions[1])
