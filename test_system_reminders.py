"""Routing-only Claude Code reminder filtering; all inputs are synthetic."""

import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import omr
from desktop_engine import Runtime, default_config
from desktop_managed import decision_text
from test_desktop import connection

REMINDER = "<system-reminder>\nlong synthetic harness metadata\n</system-reminder>"
TASK = "Reverse a flag."
AMBIGUOUS = (
    "<system-reminder>\ntext contains <system-reminder> nested literal</system-reminder>\nUser task\n</system-reminder>",
    "<system-reminder>example </system-reminder> followed by an inline task\n</system-reminder>",
    REMINDER + "\n</system-reminder>",
    REMINDER + "\n<system-reminder>not closed",
)


@contextmanager
def listening(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class RoutingReminderTest(unittest.TestCase):
    def check_gateway(self, desktop=False, command=False):
        received, scored = [], []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append(data)
                body = json.dumps(
                    {
                        "id": "synthetic",
                        "type": "message",
                        "role": "assistant",
                        "model": data["model"],
                        "content": [{"type": "text", "text": "ok"}],
                        "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        class Classifier:
            def route(self, prompts):
                scored.append(prompts[0])
                return [{"complexity_score": 0.8 if "<system-reminder>" in prompts[0] else 0.1}]

        with tempfile.TemporaryDirectory() as directory, listening(Upstream) as upstream:
            root = Path(directory)
            url = f"http://127.0.0.1:{upstream.server_port}/v1/messages"
            routes = {name: {"url": url, "model": name, "protocol": "anthropic"} for name in ("small", "large")}
            config = {
                "routes": routes,
                "default_route": "small",
                "timeout_seconds": 5,
                "decision": {"type": "s1d1", "threshold": 0.5, "low_route": "small", "high_route": "large"},
                "receipts": str(root / "receipts.jsonl"),
            }
            headers = {"Content-Type": "application/json"}
            if command:
                config["decision"] = {"type": "command", "public_prompts": True}

            def command_route(decision, prompt, *args):
                scored.append(prompt)
                return {"route": "large" if "<system-reminder>" in prompt else "small"}

            if desktop:
                runtime = Runtime(root / "desktop", "k" * 48)
                desktop_config = default_config()
                c = connection("small", 1, 1)
                c["url"] = url.removesuffix("/messages")
                c["models"][0]["protocols"] = ["anthropic"]
                large = connection("large", 3, 2)["models"][0]
                large["protocols"] = ["anthropic"]
                c["models"].append(large)
                desktop_config["connections"] = [c]
                runtime.save_config(desktop_config, 0)

                def classify(context, *args):
                    prompt = decision_text(context)
                    scored.append(prompt)
                    return {"required_quality": 3 if "<system-reminder>" in prompt else 1, "reason": "task_requirement"}

                runtime.classifier = classify
                config["decision"] = {"type": "fixed"}
                headers["Authorization"] = "Bearer " + "k" * 48
            else:
                runtime = None
            with mock.patch.object(omr, "configure", return_value=Classifier()):
                handler = omr.handler(config, desktop=runtime)
            command_mock = (
                mock.patch.object(omr, "command_decision", side_effect=command_route) if command else nullcontext()
            )
            with command_mock, listening(handler) as gateway:
                if runtime:
                    runtime.port = gateway.server_port

                def post(content):
                    payload = {
                        "model": "omr/economy" if desktop else "open-model-router",
                        "max_tokens": 10,
                        "messages": [{"role": "user", "content": content}],
                    }
                    request = urllib.request.Request(
                        f"http://127.0.0.1:{gateway.server_port}/v1/messages",
                        data=json.dumps(payload).encode(),
                        headers=headers,
                    )
                    try:
                        response = urllib.request.urlopen(request, timeout=5)
                    except urllib.error.HTTPError as error:
                        response = error
                    with response:
                        return response.status, json.load(response), payload

                for content in (
                    REMINDER + "\n\n" + TASK + "\n\n" + REMINDER,
                    [{"type": "text", "text": REMINDER}, {"type": "text", "text": TASK}],
                    "<system-reminder>\n" + "x" * 17_000 + "\n</system-reminder>\n" + TASK,
                ):
                    with self.subTest(desktop=desktop, content_type=type(content).__name__):
                        status, body, payload = post(content)
                        self.assertEqual(status, 200)
                        self.assertEqual(scored[-1], TASK)
                        self.assertEqual(body["model"], "small")
                        self.assertEqual(received[-1]["messages"], payload["messages"])
                for ambiguous in AMBIGUOUS:
                    for content in (ambiguous, [{"type": "text", "text": ambiguous}]):
                        with self.subTest(desktop=desktop, command=command, ambiguous=ambiguous):
                            status, body, payload = post(content)
                            self.assertEqual(status, 200)
                            self.assertEqual(scored[-1], ambiguous)
                            self.assertEqual(body["model"], "large")
                            self.assertEqual(received[-1]["messages"], payload["messages"])
                before = (len(scored), len(received))
                for content in (REMINDER, [{"type": "text", "text": " "}, {"type": "text", "text": REMINDER}]):
                    status, _, _ = post(content)
                    self.assertEqual(status, 400)
                    self.assertEqual((len(scored), len(received)), before)

    def test_standalone_gateway_scores_only_the_task(self):
        self.check_gateway()

    def test_desktop_gateway_scores_only_the_task(self):
        self.check_gateway(desktop=True)

    def test_command_gateway_scores_only_the_task(self):
        self.check_gateway(command=True)

    def test_decision_copy_preserves_inline_malformed_and_other_protocols(self):
        text = "Explain <system-reminder>this literal</system-reminder> tag."
        document = {"messages": [{"role": "user", "content": text}]}
        for protocol in ("anthropic", "chat", "responses"):
            self.assertEqual(omr.decision_data(document, protocol), document)
        for malformed in (
            "<system-reminder>\nnot closed\n" + TASK,
            "<system-reminder>\n" + REMINDER + "\n</system-reminder>",
            "<system-reminder>\n" * 10_000,
            *AMBIGUOUS,
        ):
            document = {"messages": [{"role": "user", "content": malformed}]}
            self.assertEqual(omr.decision_data(document, "anthropic"), document)
        doc = {"messages": [{"role": "user", "content": REMINDER + "\n" + TASK}]}
        original = copy.deepcopy(doc)
        self.assertEqual(omr.decision_data(doc, "chat"), doc)
        self.assertEqual(omr.decision_data(doc, "anthropic")["messages"][0]["content"], TASK)
        self.assertEqual(doc, original)
        document = {
            "messages": [
                {"role": "assistant", "content": REMINDER},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": REMINDER}]},
                {"role": "user", "content": "<system-reminder>fixture</system-reminder>\r\n" + TASK},
            ]
        }
        transformed = omr.decision_data(document, "anthropic")
        self.assertEqual(transformed["messages"][:2], document["messages"][:2])
        self.assertEqual(transformed["messages"][2]["content"], TASK)

    def test_desktop_history_uses_same_cleaned_text(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Runtime(Path(directory), "k" * 48)
            config = default_config()
            c = connection()
            c["models"][0]["protocols"] = ["anthropic"]
            config["connections"] = [c]
            config["conversation_messages"] = 3
            runtime.save_config(config, 0)
            before = {
                "model": "omr/economy",
                "messages": [
                    {"role": "user", "content": REMINDER + "\nEarlier task."},
                    {"role": "assistant", "content": "Earlier response."},
                    {"role": "user", "content": TASK},
                ],
            }
            original = copy.deepcopy(before)

            def classifier(context, *args):
                self.assertEqual(context["earlier"], ["Earlier task."])
                self.assertNotIn("<system-reminder>", json.dumps(context))
                self.assertIn(TASK, decision_text(context))
                return {"required_quality": 1, "reason": "task_requirement"}

            runtime.classifier = classifier
            runtime.select(before, "anthropic", None, {}, threading.Event(), 0)
            self.assertEqual(before, original)


if __name__ == "__main__":
    unittest.main()
