import http.client
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import omr


class DecideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.receipts = self.dir / "receipts.jsonl"
        self.proc = None

    def tearDown(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc.stdout.close()
            self.proc.stderr.close()
        self.tmp.cleanup()

    def start(self, decision=None):
        config = {
            "routes": {"haiku": {"model": "h", "effort": "low"}, "opus": {"model": "o"}},
            "default_route": "haiku",
            "decision": decision or {"type": "fixed"},
            "receipts": str(self.receipts),
        }
        path = self.dir / "config.json"
        path.write_text(json.dumps(config))
        self.proc = subprocess.Popen(
            [sys.executable, "omr.py", "serve", "--config", str(path), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        port = self.proc.stdout.readline().strip()
        self.assertTrue(port.isdigit(), self.proc.stderr.read() if self.proc.poll() is not None else port)
        self.base = "http://127.0.0.1:" + port

    def post(self, payload, headers=None, path="/v1/decide"):
        req = urllib.request.Request(
            self.base + path, json.dumps(payload).encode(), {"Content-Type": "application/json", **(headers or {})}
        )
        try:
            response = urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as e:
            response = e
        with response:
            return response.status, json.load(response), dict(response.headers)

    def rows(self):
        return [json.loads(x) for x in self.receipts.read_text().splitlines()]

    def test_fixed_session_receipt(self):
        self.start()
        sid = str(uuid.uuid4())
        prompt = "private text never in receipt"
        status, data, headers = self.post({"prompt": prompt}, {"X-OMR-Session": sid})
        self.assertEqual(status, 200)
        self.assertEqual(
            (data["route"], data["model"], data["effort"], data["rule"], data["score"]),
            ("haiku", "h", "low", "fixed", None),
        )
        self.assertEqual(headers["X-OMR-Route"], "haiku")
        self.assertIn("X-OMR-Request", headers)
        self.assertEqual(self.rows()[-1]["session"], sid)
        self.assertEqual(self.rows()[-1]["kind"], "decide")
        self.assertEqual(data["request_id"], self.rows()[-1]["request_id"])
        self.assertEqual(set(data), {"request_id", "route", "model", "effort", "score", "decider", "rule"})
        self.assertNotIn(prompt, self.receipts.read_text())

    def test_command_per_turn_and_unknown(self):
        script = self.dir / "choose.py"
        script.write_text(
            "import json,sys\np=json.load(sys.stdin)['prompt']\nprint(json.dumps({'route': 'missing' if 'unknown' in p else 'opus' if 'hard' in p else 'haiku'}))\n"
        )
        self.start({"type": "command", "command": [sys.executable, str(script)], "public_prompts": True})
        headers = {"X-OMR-Session": str(uuid.uuid4())}
        self.assertEqual(self.post({"prompt": "easy"}, headers)[1]["route"], "haiku")
        self.assertEqual(self.post({"prompt": "hard"}, headers)[1]["route"], "opus")
        status, body, _ = self.post({"prompt": "unknown"}, headers)
        self.assertEqual((status, body["error"]["type"]), (502, "decision_failed"))
        self.assertEqual(self.rows()[-1]["status"], "decision_failed")

    def test_invalid_and_proxy(self):
        self.start()
        for body, headers in [
            ({"prompt": "hi", "extra": 1}, {}),
            ({"prompt": ""}, {}),
            ({"prompt": "é" * 8001}, {}),
            ({"prompt": "ok"}, {"X-OMR-Session": "bad"}),
        ]:
            with self.subTest(body=str(body)[:30]):
                self.assertEqual(self.post(body, headers)[0], 400)
        self.assertEqual(
            self.post(
                {"model": "open-model-router", "messages": [{"role": "user", "content": "x"}]},
                path="/v1/chat/completions",
            )[0],
            400,
        )

    def test_exact_path_and_duplicate_headers(self):
        self.start()
        self.assertEqual(self.post({"prompt": "hello"}, path="/v1/decide?x=1")[0], 404)
        port = int(self.base.rsplit(":", 1)[1])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.putrequest("POST", "/v1/decide")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", "14")
        conn.putheader("X-OMR-Session", str(uuid.uuid4()))
        conn.putheader("X-OMR-Session", str(uuid.uuid4()))
        conn.endheaders(b'{"prompt":"x"}')
        response = conn.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        conn.close()
        self.assertEqual(self.rows()[-1]["status"], "invalid_request")

    def test_config_and_bands(self):
        base = {
            "routes": {"haiku": {"model": "h"}, "sonnet": {"model": "s"}, "opus": {"model": "o"}},
            "default_route": "haiku",
        }
        native_config = {
            "routes": {
                "haiku": {"model": "h"},
                "native": {"url": "https://chatgpt.com/backend-api/codex", "model": "h", "protocol": "responses"},
            },
            "default_route": "haiku",
            "gateway_key_env": "OMR_TEST_DECIDE_KEY",
        }
        with (
            mock.patch.dict("os.environ", {"OMR_TEST_DECIDE_KEY": "x" * 32}),
            self.assertRaisesRegex(ValueError, "decision-only"),
        ):
            omr.configure(native_config)
        invalid = [dict(base, routes={"haiku": {"model": "h", "protocol": "chat"}})]
        for bands, extra in [
            ([[0.5, "haiku"], [0.2, "sonnet"]], {}),
            ([[0.2, "missing"]], {}),
            ([[0.2, "haiku"]], {"threshold": 0.3}),
        ]:
            invalid.append(
                dict(
                    base,
                    decision={"type": "s1d1", "weights": "/missing", "bands": bands, "high_route": "opus", **extra},
                )
            )
        for cfg in invalid:
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                omr.configure(cfg)
        decision = {"bands": [[0.2, "haiku"], [0.625, "sonnet"]], "high_route": "opus"}
        self.assertEqual(omr.s1d1_select(decision, 0.1), ("haiku", "score<0.2"))
        self.assertEqual(omr.s1d1_select(decision, 0.3), ("sonnet", "score<0.625"))
        self.assertEqual(omr.s1d1_select(decision, 0.625), ("opus", "score>=0.625"))
        self.assertEqual(
            omr.s1d1_select({"threshold": 0.5, "low_route": "haiku", "high_route": "opus"}, 0.6), ("opus", "score>=0.5")
        )


class ClassifierTests(unittest.TestCase):
    def test_desktop_decide_is_not_exposed(self):
        config = {"routes": {"a": {"model": "a"}}, "default_route": "a"}
        server = ThreadingHTTPServer(("127.0.0.1", 0), omr.handler(config, desktop=object()))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/v1/decide", b"{}", {"Content-Type": "application/json"}
            )
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=3)
            self.assertEqual(error.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_s1d1_http_and_absolute_decision_deadline(self):
        class Classifier:
            def route(self, prompts):
                if prompts[0] == "slow":
                    time.sleep(0.5)
                return [{"complexity_score": 0.3, "prompt_tokens": 3}]

        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "receipts")
            config = {
                "routes": {"a": {"model": "a"}, "b": {"model": "b"}},
                "default_route": "a",
                "timeout_seconds": 0.15,
                "decision": {"type": "s1d1", "bands": [[0.2, "a"], [0.625, "b"]], "high_route": "b"},
                "receipts": str(path),
            }
            with mock.patch.object(omr, "configure", return_value=Classifier()):
                server = ThreadingHTTPServer(("127.0.0.1", 0), omr.handler(config))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/v1/decide"

                def post(text):
                    request = urllib.request.Request(
                        url, json.dumps({"prompt": text}).encode(), {"Content-Type": "application/json"}
                    )
                    try:
                        return urllib.request.urlopen(request, timeout=2)
                    except urllib.error.HTTPError as error:
                        return error

                with post("hello") as res:
                    body = json.load(res)
                    self.assertEqual((res.status, body["route"], body["rule"]), (200, "b", "score<0.625"))
                self.assertEqual(
                    json.loads(path.read_text().splitlines()[-1])["classification"],
                    {"complexity_score": 0.3, "prompt_tokens": 3},
                )
                start = time.monotonic()
                with post("slow") as res:
                    self.assertEqual(res.status, 502)
                self.assertLess(time.monotonic() - start, 0.4)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
