"""Real loopback sockets, synthetic provider; never an inference qualification."""

import contextlib
import http.client
import json
import select
import sys
import tempfile
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import omr


@contextlib.contextmanager
def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


class TransportTests(unittest.TestCase):
    def test_nonstreaming_transport_error_is_json_not_sse(self):
        # The truncated body is itself valid JSON: only HTTP framing exposes the failure.
        cases = (
            (b'{"id":"x","choices":', 0),
            (b'{"model":"actual","choices":[]}', 23),
        )
        for body, extra in cases:
            with self.subTest(extra=extra):

                class Backend(BaseHTTPRequestHandler):
                    def log_message(self, *args):
                        pass

                    def do_POST(self, body=body, extra=extra):
                        self.rfile.read(int(self.headers["Content-Length"]))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body) + extra))
                        self.end_headers()
                        self.wfile.write(body)

                with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
                    receipt = Path(directory, "receipts.jsonl")
                    config = {
                        "routes": {
                            "local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}
                        },
                        "default_route": "local",
                        "receipts": str(receipt),
                    }
                    with serve(omr.handler(config)) as gateway:
                        client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                        try:
                            client.request(
                                "POST",
                                "/v1/chat/completions",
                                json.dumps(
                                    {
                                        "model": "open-model-router",
                                        "messages": [{"role": "user", "content": "SYNTHETIC"}],
                                    }
                                ),
                                {"Content-Type": "application/json"},
                            )
                            response = client.getresponse()
                            result = response.read()
                            self.assertEqual(response.status, 502)
                            self.assertEqual(response.getheader("Content-Type"), "application/json")
                            self.assertNotIn(b"event: error", result)
                            self.assertEqual(json.loads(result)["error"]["type"], "upstream_error")
                        finally:
                            client.close()
                    for _ in range(100):
                        if receipt.exists() and receipt.stat().st_size:
                            break
                        time.sleep(0.01)
                    row = json.loads(receipt.read_text())
                    self.assertEqual(row["status"], "upstream_error")
                    self.assertEqual(row["upstream_status"], 200)

    def test_valid_nonstreaming_multichunk_response_is_unchanged(self):
        body = json.dumps({"model": "actual", "choices": [{"message": {"content": "synthetic " * 7000}}]}).encode()
        for with_length in (False, True):
            with self.subTest(with_length=with_length):

                class Backend(BaseHTTPRequestHandler):
                    def log_message(self, *args):
                        pass

                    def do_POST(self, with_length=with_length):
                        self.rfile.read(int(self.headers["Content-Length"]))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        if with_length:
                            self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        for i in range(0, len(body), 4096):
                            self.wfile.write(body[i : i + 4096])
                            self.wfile.flush()

                with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
                    receipt = Path(directory, "receipts.jsonl")
                    config = {
                        "routes": {
                            "local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}
                        },
                        "default_route": "local",
                        "receipts": str(receipt),
                    }
                    with serve(omr.handler(config)) as gateway:
                        client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                        try:
                            client.request(
                                "POST",
                                "/v1/chat/completions",
                                json.dumps(
                                    {
                                        "model": "open-model-router",
                                        "messages": [{"role": "user", "content": "SYNTHETIC"}],
                                    }
                                ),
                                {"Content-Type": "application/json"},
                            )
                            response = client.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertEqual(response.getheader("Content-Type"), "application/json")
                            self.assertEqual(response.getheader("X-OMR-Model"), "actual")
                            self.assertEqual(response.read(), body)
                        finally:
                            client.close()
                    for _ in range(100):
                        if receipt.exists() and receipt.stat().st_size:
                            break
                        time.sleep(0.01)
                    row = json.loads(receipt.read_text())
                    self.assertEqual(row["status"], "completed")
                    self.assertEqual(row["model_observed"], "actual")

    def test_nonstreaming_body_timeout_returns_json_error(self):
        closed = threading.Event()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b'{"choices":')
                self.wfile.flush()
                if select.select([self.connection], [], [], 3)[0] and not self.connection.recv(1):
                    closed.set()

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {"local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}},
                "default_route": "local",
                "timeout_seconds": 0.35,
                "receipts": str(receipt),
            }
            with serve(omr.handler(config)) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                try:
                    client.request(
                        "POST",
                        "/v1/chat/completions",
                        json.dumps({"model": "open-model-router", "messages": []}),
                        {"Content-Type": "application/json"},
                    )
                    response = client.getresponse()
                    result = response.read()
                    self.assertEqual(response.status, 504)
                    self.assertEqual(response.getheader("Content-Type"), "application/json")
                    self.assertEqual(json.loads(result)["error"]["type"], "timeout")
                    self.assertNotIn(b"event: error", result)
                    self.assertTrue(closed.wait(1))
                finally:
                    client.close()
            for _ in range(100):
                if receipt.exists() and receipt.stat().st_size:
                    break
                time.sleep(0.01)
            self.assertEqual(json.loads(receipt.read_text())["status"], "timeout")

    def test_nonstreaming_downstream_write_does_not_overwrite_timeout(self):
        body = b'{"model":"actual","choices":[]}'

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {"local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}},
                "default_route": "local",
                "timeout_seconds": 0.4,
                "receipts": str(receipt),
            }

            class DelayedGateway(omr.handler(config)):
                def setup(self):
                    super().setup()
                    write = self.wfile.write

                    def delayed(data):
                        if data == body:
                            # Deterministically exceed the watchdog deadline during the downstream write.
                            time.sleep(0.8)
                        return write(data)

                    self.wfile.write = delayed

            with serve(DelayedGateway) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                try:
                    client.request(
                        "POST",
                        "/v1/chat/completions",
                        json.dumps({"model": "open-model-router", "messages": []}),
                        {"Content-Type": "application/json"},
                    )
                    response = client.getresponse()
                    # Success headers were already sent; do not append an SSE error.
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), body)
                finally:
                    client.close()
            for _ in range(100):
                if receipt.exists() and receipt.stat().st_size:
                    break
                time.sleep(0.01)
            self.assertEqual(json.loads(receipt.read_text())["status"], "timeout")

    def test_nonstreaming_response_limit_returns_json_error(self):
        # Deliberately one byte beyond the existing 16,000,000-byte relay cap.
        body = b'"' + b"x" * 15_999_999 + b'"'

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {"local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}},
                "default_route": "local",
                "receipts": str(receipt),
            }
            with serve(omr.handler(config)) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=10)
                try:
                    client.request(
                        "POST",
                        "/v1/chat/completions",
                        json.dumps({"model": "open-model-router", "messages": []}),
                        {"Content-Type": "application/json"},
                    )
                    response = client.getresponse()
                    result = response.read()
                    self.assertEqual(response.status, 502)
                    self.assertEqual(response.getheader("Content-Type"), "application/json")
                    self.assertEqual(json.loads(result)["error"]["type"], "upstream_error")
                    self.assertNotIn(b"event: error", result)
                finally:
                    client.close()
            for _ in range(100):
                if receipt.exists() and receipt.stat().st_size:
                    break
                time.sleep(0.01)
            self.assertEqual(json.loads(receipt.read_text())["status"], "upstream_error")

    def test_passthrough_effort_is_reported_for_each_protocol(self):
        seen = []

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body = json.dumps({"model": "fixture-model"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts")
            for protocol, endpoint, field in [
                ("chat", "/v1/chat/completions", {"reasoning_effort": "high"}),
                ("responses", "/v1/responses", {"reasoning": {"effort": "high"}}),
                ("anthropic", "/v1/messages", {"output_config": {"effort": "high"}}),
            ]:
                config = {
                    "routes": {
                        "a": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "fixture-model", "protocol": protocol}
                    },
                    "default_route": "a",
                    "receipts": str(receipt),
                }
                with serve(omr.handler(config)) as gateway:
                    client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                    client.request(
                        "POST",
                        endpoint,
                        json.dumps(
                            {
                                "model": "open-model-router",
                                "messages": [{"role": "user", "content": "private"}],
                                **field,
                            }
                        ),
                        {"Content-Type": "application/json"},
                    )
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("X-OMR-Model"), "fixture-model")
                    self.assertEqual(response.getheader("X-OMR-Effort"), "high")
                    response.read()
                    client.close()
            rows = [json.loads(line) for line in receipt.read_text().splitlines()]
            self.assertEqual([row["effort_transmitted"] for row in rows], ["high"] * 3)
            self.assertEqual(
                [
                    item.get("reasoning_effort", item.get("reasoning", item.get("output_config", {})).get("effort"))
                    for item in seen
                ],
                ["high"] * 3,
            )
            self.assertNotIn("private", receipt.read_text())

    def test_two_routed_turns_expose_selection_and_private_receipts(self):
        release = threading.Event()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if not release.wait(3):
                    return
                event = json.dumps({"model": body["model"], "choices": [{"delta": {"content": "PRIVATE-ANSWER"}}]})
                self.wfile.write(("data: " + event + "\n\ndata: [DONE]\n\n").encode())
                self.wfile.flush()

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            command = [
                sys.executable,
                "-c",
                "import json,sys; p=json.load(sys.stdin)['prompt']; print(json.dumps({'route': 'a' if p.endswith('ONE') else 'b'}))",
            ]
            routes = {
                name: {"url": f"http://127.0.0.1:{upstream}/v1", "model": model, "protocol": "chat", "effort": effort}
                for name, model, effort in [("a", "model/one", "low"), ("b", "model-two", "high")]
            }
            config = {
                "routes": routes,
                "default_route": "a",
                "decision": {"type": "command", "command": command, "public_prompts": True},
                "receipts": str(receipt),
            }
            request_ids = []
            with serve(omr.handler(config)) as gateway:
                for name, model_header, effort, prompt in [
                    ("a", "model%2Fone", "low", "PRIVATE-ONE"),
                    ("b", "model-two", "high", "PRIVATE-TWO"),
                ]:
                    release.clear()
                    client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                    try:
                        client.request(
                            "POST",
                            "/v1/chat/completions",
                            json.dumps(
                                {
                                    "model": "open-model-router",
                                    "stream": True,
                                    "messages": [{"role": "user", "content": prompt}],
                                }
                            ),
                            {"Content-Type": "application/json"},
                        )
                        response = client.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.getheader("X-OMR-Route"), name)
                        self.assertEqual(response.getheader("X-OMR-Model"), model_header)
                        self.assertEqual(response.getheader("X-OMR-Effort"), effort)
                        request_id = response.getheader("X-OMR-Request")
                        self.assertIsNotNone(request_id)
                        request_ids.append(request_id)
                        self.assertIsNotNone(response.getheader("X-OMR-Decision-Ms"))
                        release.set()
                        self.assertIn(b"PRIVATE-ANSWER", response.read())
                    finally:
                        release.set()
                        client.close()
                    for _ in range(150):
                        if receipt.exists() and len(receipt.read_text().splitlines()) >= len(request_ids):
                            break
                        time.sleep(0.02)
                    else:
                        self.fail("receipt was not written")
            rows = [json.loads(line) for line in receipt.read_text().splitlines()]
            self.assertEqual([r["request_id"] for r in rows], request_ids)
            self.assertEqual(
                [
                    (r["route"], r["model_requested"], r["model_observed"], r["effort_transmitted"], r["status"])
                    for r in rows
                ],
                [
                    ("a", "model/one", "model/one", "low", "completed"),
                    ("b", "model-two", "model-two", "high", "completed"),
                ],
            )
            self.assertNotIn("PRIVATE-", receipt.read_text())

    def test_selected_model_header_does_not_claim_unrecognized_observation(self):
        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"model": "unrecognized", "choices": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {
                    "a": {
                        "url": f"http://127.0.0.1:{upstream}/v1",
                        "model": "model/é\r\nX-Forged: yes",
                        "protocol": "chat",
                    }
                },
                "default_route": "a",
                "decision": {"type": "fixed"},
                "receipts": str(receipt),
            }
            with serve(omr.handler(config)) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                client.request(
                    "POST",
                    "/v1/chat/completions",
                    json.dumps({"model": "open-model-router", "messages": [{"role": "user", "content": "private"}]}),
                    {"Content-Type": "application/json"},
                )
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("X-OMR-Model"), "model%2F%C3%A9%0D%0AX-Forged%3A%20yes")
                self.assertIsNone(response.getheader("X-Forged"))
                self.assertEqual(response.getheader("X-OMR-Effort"), "unverified")
                response.read()
                client.close()
            row = json.loads(receipt.read_text())
            self.assertEqual(row["model_requested"], "model/é\r\nX-Forged: yes")
            self.assertIsNone(row["model_observed"])
            self.assertTrue(row["model_identity_unrecognized"])
            self.assertIsNone(row["effort_transmitted"])

    def test_configuration_rejects_unverified_weights_and_unsafe_auth(self):
        base = {
            "routes": {
                "local": {"url": "http://192.0.2.1/v1", "model": "actual", "protocol": "chat", "forward_auth": True}
            },
            "default_route": "local",
            "decision": {"type": "fixed"},
        }
        with self.assertRaises(ValueError):
            omr.handler(base)
        base["routes"]["local"]["forward_auth"] = False
        base["decision"] = {
            "type": "s1d1",
            "weights": "/nonexistent",
            "threshold": 0.35,
            "low_route": "local",
            "high_route": "local",
        }
        with self.assertRaises(ValueError):
            omr.handler(base)

    def test_command_decides_once_per_session_and_effort_reaches_provider(self):
        seen = []

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((body, dict(self.headers)))
                answer = json.dumps({"model": body["model"], "usage": {"prompt_tokens": 3}, "choices": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            marker = Path(directory, "decisions.jsonl")
            command = [
                sys.executable,
                "-c",
                f"import sys,json; p=json.load(sys.stdin); open({str(marker)!r},'a').write(json.dumps(p)+'\\n'); print(json.dumps({{'route':'selected','usage':{{'input_tokens':2}}}}))",
            ]
            routes = {
                name: {
                    "url": f"http://127.0.0.1:{upstream}/v1",
                    "model": name,
                    "protocol": ["chat", "responses", "anthropic"],
                    "effort": "none",
                }
                for name in ("default", "selected")
            }
            config = {
                "routes": routes,
                "default_route": "default",
                "decision": {"type": "command", "command": command, "public_prompts": True},
                "receipts": str(Path(directory, "receipts.jsonl")),
            }
            with serve(omr.handler(config)) as gateway:
                session = str(uuid.uuid4())
                for message in ("first", "changed difficulty"):
                    client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                    client.request(
                        "POST",
                        "/v1/chat/completions",
                        json.dumps(
                            {
                                "model": "open-model-router",
                                "messages": [
                                    {"role": "system", "content": "HIDDEN-SYSTEM"},
                                    {"role": "user", "content": message},
                                ],
                                "reasoning_effort": "high",
                            }
                        ),
                        {
                            "Content-Type": "application/json",
                            "X-OMR-Session": session,
                            "Authorization": "Bearer DO-NOT-RELAY",
                        },
                    )
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("X-OMR-Route"), "selected")
                    self.assertEqual(json.load(response)["model"], "selected")
                    client.close()
            self.assertEqual(marker.read_text().splitlines(), [json.dumps({"prompt": "first"})])
            self.assertTrue(all(body["reasoning_effort"] == "none" for body, _ in seen))
            self.assertTrue(all("Authorization" not in headers for _, headers in seen))

    def test_disconnect_after_responses_terminal_records_completed(self):
        closed = threading.Event()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(
                    b'event: response.completed\ndata: {"type":"response.completed","response":{"usage":{"input_tokens":3,"output_tokens":2}}}\n\n'
                )
                self.wfile.flush()
                ready, _, _ = select.select([self.connection], [], [], 3)
                if ready and not self.connection.recv(1):
                    closed.set()

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {
                    "local": {
                        "url": f"http://127.0.0.1:{upstream}/v1/responses",
                        "model": "actual",
                        "protocol": "responses",
                    }
                },
                "default_route": "local",
                "decision": {"type": "fixed"},
                "timeout_seconds": 5,
                "receipts": str(receipt),
            }
            with serve(omr.handler(config)) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=2)
                client.request(
                    "POST",
                    "/v1/responses",
                    json.dumps({"model": "open-model-router", "input": "hello", "stream": True}),
                    {"Content-Type": "application/json"},
                )
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn(b"response.completed", response.readline())
                self.assertIn(b"response.completed", response.readline())
                self.assertEqual(response.readline(), b"\n")
                response.close()
                client.close()
                self.assertTrue(closed.wait(1.5), "upstream not cancelled promptly")
                for _ in range(30):
                    if receipt.exists() and receipt.stat().st_size:
                        break
                    time.sleep(0.02)
                row = json.loads(receipt.read_text())
                self.assertEqual(row["status"], "completed")
                self.assertNotIn("error", row)
                self.assertEqual(row["upstream_status"], 200)

    def test_stream_is_live_and_disconnect_aborts_stalled_upstream(self):
        closed = threading.Event()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"model":"actual","choices":[{"delta":{"content":"hello"}}]}\n\n')
                self.wfile.flush()
                ready, _, _ = select.select([self.connection], [], [], 3)
                if ready and not self.connection.recv(1):
                    closed.set()

        with tempfile.TemporaryDirectory() as directory, serve(Backend) as upstream:
            receipt = Path(directory, "receipts.jsonl")
            config = {
                "routes": {
                    "local": {
                        "url": f"http://127.0.0.1:{upstream}/v1/chat/completions",
                        "model": "actual",
                        "protocol": "chat",
                    }
                },
                "default_route": "local",
                "decision": {"type": "fixed"},
                "timeout_seconds": 5,
                "receipts": str(receipt),
            }
            with serve(omr.handler(config)) as gateway:
                client = http.client.HTTPConnection("127.0.0.1", gateway, timeout=2)
                client.request(
                    "POST",
                    "/v1/chat/completions",
                    json.dumps(
                        {
                            "model": "open-model-router",
                            "messages": [{"role": "user", "content": "PRIVATE-MARKER"}],
                            "stream": True,
                        }
                    ),
                    {"Content-Type": "application/json"},
                )
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn(b"hello", response.readline())
                response.close()
                client.close()
                self.assertTrue(closed.wait(1.5), "upstream not cancelled promptly")
                for _ in range(30):
                    if receipt.exists() and receipt.stat().st_size:
                        break
                    time.sleep(0.02)
                text = receipt.read_text()
                self.assertNotIn("PRIVATE-MARKER", text)
                row = json.loads(text)
                self.assertEqual(row["status"], "cancelled")
                self.assertEqual(row["model_observed"], "actual")


if __name__ == "__main__":
    unittest.main()
