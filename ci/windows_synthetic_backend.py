"""Loopback-only, ephemeral synthetic upstream for native replay fixtures."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class SyntheticBackend:
    host = "127.0.0.1"

    def __init__(self):
        self.models = []  # Only allowlisted model IDs, never request content.
        self._lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def respond(self, status, body, kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path != "/v1/models":
                    self.respond(404, b"{}")
                    return
                body = {
                    "data": [{"id": x} for x in ("synthetic-small", "synthetic-large")]
                }
                self.respond(200, json.dumps(body).encode())

            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if (
                        self.path != "/v1/chat/completions"
                        or length <= 0
                        or length > 1048576
                    ):
                        raise ValueError("invalid request")
                    data = json.loads(self.rfile.read(length))
                    model = data["model"]
                    if model not in (
                        "synthetic-decider",
                        "synthetic-small",
                        "synthetic-large",
                    ):
                        raise ValueError("invalid model")
                    if not isinstance(data.get("messages"), list):
                        raise ValueError("invalid messages")
                except (ValueError, KeyError, TypeError, UnicodeError):
                    self.respond(400, b"{}")
                    return
                with owner._lock:
                    owner.models.append(model)
                if model == "synthetic-decider":
                    content = json.dumps(
                        {
                            "required_quality": 3
                            if "COMPLEX" in json.dumps(data["messages"])
                            else 1,
                            "reason": "task_requirement",
                        }
                    )
                else:
                    content = "SYNTHETIC-RESPONSE-CANARY"
                body = json.dumps(
                    {
                        "model": model,
                        "choices": [
                            {"message": {"role": "assistant", "content": content}}
                        ],
                        "usage": {
                            "prompt_tokens": 100,
                            "completion_tokens": 20,
                            "prompt_tokens_details": {"cached_tokens": 10},
                            "completion_tokens_details": {"reasoning_tokens": 5},
                        },
                    }
                ).encode()
                if data.get("stream"):
                    chunk = {
                        "id": "synthetic",
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": content},
                                "finish_reason": None,
                            }
                        ],
                    }
                    terminal = {
                        "id": "synthetic",
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": json.loads(body)["usage"],
                    }
                    self.respond(
                        200,
                        b"data: "
                        + json.dumps(chunk).encode()
                        + b"\n\ndata: "
                        + json.dumps(terminal).encode()
                        + b"\n\ndata: [DONE]\n\n",
                        "text/event-stream",
                    )
                else:
                    self.respond(200, body)

        self._server = ThreadingHTTPServer((self.host, 0), Handler)
        self.url = f"http://{self.host}:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._started = False

    def start(self):
        self._thread.start()
        self._started = True

    def close(self):
        if self._started:
            self._server.shutdown()
            self._thread.join(timeout=3)
            self._started = False
        self._server.server_close()
