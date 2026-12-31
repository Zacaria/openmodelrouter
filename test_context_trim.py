import copy
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import omr

BIG = "a" * 900 + "secret-middle" + "z" * 900


class TrimTest(unittest.TestCase):
    def test_formats_old_and_current(self):
        cases = [
            (
                "input",
                [
                    {"role": "user", "content": "old"},
                    {"type": "function_call_output", "call_id": "a", "output": BIG},
                    {"type": "message", "role": "user", "content": "now"},
                    {"type": "custom_tool_call_output", "call_id": "b", "output": BIG},
                ],
                1,
                "output",
            ),
            (
                "messages",
                [
                    {"role": "user", "content": "old"},
                    {"role": "tool", "tool_call_id": "a", "content": BIG},
                    {"role": "user", "content": "now"},
                    {"role": "tool", "content": BIG},
                ],
                1,
                "content",
            ),
            (
                "messages",
                [
                    {"role": "user", "content": "old"},
                    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": BIG}]},
                    {"role": "user", "content": "now"},
                    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "b", "content": BIG}]},
                ],
                1,
                None,
            ),
        ]
        for key, items, idx, field in cases:
            with self.subTest(key=key, field=field):
                original = {key: items}
                before = copy.deepcopy(original)
                result, stats = omr.trim_tool_outputs(original, 1024)
                output = result[key][idx][field] if field else result[key][idx]["content"][0]["content"]
                removed = len(BIG.encode()) - 600
                self.assertEqual(
                    output,
                    BIG[:300]
                    + f"\n[omr: {removed} bytes of this earlier tool output removed; run the tool again if you need them]\n"
                    + BIG[-300:],
                )
                self.assertEqual(stats, {"outputs": 1, "bytes": removed})
                self.assertEqual(original, before)
                self.assertEqual(result[key][-1], items[-1])
                self.assertEqual(len(result[key]), len(items))
                self.assertEqual(omr.trim_tool_outputs(result, 1024), (result, {"outputs": 0, "bytes": 0}))
                self.assertEqual(omr.trim_tool_outputs(original, 1024), (result, stats))

    def test_parts_and_anthropic_boundary(self):
        parts = [
            {"type": "text", "text": "a" * 900},
            {"type": "image", "source": "image"},
            {"type": "text", "text": "z" * 900},
        ]
        data = {
            "messages": [
                {"role": "user", "content": "old"},
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": "1", "content": parts},
                        {"type": "tool_result", "tool_use_id": "2", "content": "small"},
                    ],
                },
                {"role": "user", "content": "new"},
            ]
        }
        result, stats = omr.trim_tool_outputs(data, 1024)
        blocks = result["messages"][1]["content"]
        self.assertEqual(stats, {"outputs": 1, "bytes": 1200})
        self.assertEqual(blocks[0]["content"][1], parts[1])
        self.assertEqual(len(blocks[0]["content"]), 2)
        self.assertEqual(blocks[1]["content"], "small")
        self.assertTrue(blocks[0]["content"][0]["text"].startswith("a" * 300))
        self.assertTrue(blocks[0]["content"][0]["text"].endswith("z" * 300))

    def test_responses_parts_and_utf8(self):
        text = "é" * 901
        data = {
            "input": [
                {"role": "user"},
                {
                    "type": "custom_tool_call_output",
                    "call_id": "abc",
                    "output": [{"type": "input_text", "text": text}, {"type": "image", "url": "x"}],
                },
                {"role": "user"},
            ]
        }
        result, stats = omr.trim_tool_outputs(data, 1024)
        out = result["input"][1]["output"]
        self.assertEqual(out[1], {"type": "image", "url": "x"})
        self.assertEqual(
            out[0]["text"],
            "é" * 150
            + "\n[omr: 1202 bytes of this earlier tool output removed; run the tool again if you need them]\n"
            + "é" * 150,
        )
        self.assertEqual(stats, {"outputs": 1, "bytes": 1202})
        self.assertEqual(omr.trim_tool_outputs(result, 1024)[0], result)

    def test_utf8_split_boundary_and_multiple_outputs(self):
        text = "x" + "€" * 500 + "y"
        data = {
            "messages": [
                {"role": "user", "content": "old"},
                {"role": "tool", "content": text},
                {"role": "tool", "content": text},
                {"role": "user", "content": "new"},
            ]
        }
        result, stats = omr.trim_tool_outputs(data, 1024)
        output = result["messages"][1]["content"]
        head = (text.encode()[:300]).decode("utf-8", "ignore")
        tail = (text.encode()[-300:]).decode("utf-8", "ignore")
        removed = len(text.encode()) - len(head.encode()) - len(tail.encode())
        self.assertEqual(
            output,
            head
            + f"\n[omr: {removed} bytes of this earlier tool output removed; run the tool again if you need them]\n"
            + tail,
        )
        self.assertEqual(stats, {"outputs": 2, "bytes": 2 * removed})
        self.assertEqual(omr.trim_tool_outputs(result, 1024)[0], result)

    def test_small_old_output_unchanged(self):
        data = {"messages": [{"role": "user"}, {"role": "tool", "content": "x" * 400}, {"role": "user"}]}
        self.assertEqual(omr.trim_tool_outputs(data, 1024), (data, {"outputs": 0, "bytes": 0}))

    def test_no_boundary_is_safe(self):
        data = {"messages": [{"role": "tool", "content": BIG}]}
        self.assertEqual(omr.trim_tool_outputs(data, 1024), (data, {"outputs": 0, "bytes": 0}))


class HandlerTest(unittest.TestCase):
    def test_invalid_environment(self):
        for value in ("abc", "1023", "-1", "1.2"):
            with self.subTest(value=value), patch.dict(os.environ, {"OMR_TRIM_TOOL_OUTPUTS": value}):  # noqa: SIM117 - Keep setup and assertion scopes distinct.
                with self.assertRaises(ValueError):
                    omr.handler(
                        {
                            "routes": {"local": {"url": "http://127.0.0.1:1/v1", "model": "m", "protocol": "chat"}},
                            "default_route": "local",
                        }
                    )

    def test_http_upstream_and_receipt(self):
        seen = []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body = b'{"model":"real-model"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = HTTPServer(("127.0.0.1", 0), Upstream)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as d:
                receipt = Path(d, "receipts.jsonl")
                config = {
                    "routes": {
                        "local": {
                            "url": f"http://127.0.0.1:{upstream.server_port}/v1/chat/completions",
                            "model": "real-model",
                            "protocol": "chat",
                        }
                    },
                    "default_route": "local",
                    "receipts": str(receipt),
                }
                body = {
                    "model": "open-model-router",
                    "messages": [
                        {"role": "user", "content": "old"},
                        {"role": "tool", "content": BIG},
                        {"role": "user", "content": "new"},
                    ],
                }
                for env in ("1024", "", None, "5000"):
                    with patch.dict(os.environ):
                        if env is None:
                            os.environ.pop("OMR_TRIM_TOOL_OUTPUTS", None)
                        else:
                            os.environ["OMR_TRIM_TOOL_OUTPUTS"] = env
                        gateway = ThreadingHTTPServer(("127.0.0.1", 0), omr.handler(config))
                    t = threading.Thread(target=gateway.serve_forever, daemon=True)
                    t.start()
                    try:
                        request = urllib.request.Request(
                            f"http://127.0.0.1:{gateway.server_port}/v1/chat/completions",
                            json.dumps(body).encode(),
                            {"Content-Type": "application/json"},
                        )
                        with urllib.request.urlopen(request, timeout=3) as response:
                            response.read()
                    finally:
                        gateway.shutdown()
                        gateway.server_close()
                        t.join()
                rows = [json.loads(line) for line in receipt.read_text().splitlines()]
                self.assertEqual(len(rows), 4)
                self.assertEqual(rows[0]["trimmed"], {"outputs": 1, "bytes": len(BIG.encode()) - 600})
                for row in rows[1:]:
                    self.assertNotIn("trimmed", row)
                self.assertNotIn("secret-middle", json.dumps(rows))
                self.assertNotIn("secret-middle", seen[0]["messages"][1]["content"])
                for payload in seen[1:]:
                    self.assertEqual(payload, dict(body, model="real-model"))
        finally:
            upstream.shutdown()
            upstream.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
