"""Synthetic image routing through the authenticated desktop gateway."""

import copy
import http.client
import json
import unittest

from desktop_managed import prompt_text
from test_desktop import connection
from test_desktop_generation import GenerationTest

IMAGE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,c3ludGhldGlj"}}


class ImagePromptTest(unittest.TestCase):
    def test_select_text_or_previous_and_reject_unknown(self):
        def context(*contents):
            return {"messages": [{"role": "user", "content": c} for c in contents]}

        self.assertEqual(prompt_text(context([IMAGE, {"type": "text", "text": "describe"}])), "describe")
        self.assertEqual(prompt_text(context("previous", [IMAGE])), "previous")
        self.assertIsNone(prompt_text(context([IMAGE])))
        self.assertIsNone(prompt_text(context([{"type": "text", "text": "  "}, IMAGE])))
        self.assertEqual(prompt_text(context("previous", [IMAGE, {"type": "text", "text": "é" * 32769}])), "previous")
        with self.assertRaisesRegex(ValueError, "unsupported_decision_context"):
            prompt_text(context([IMAGE, {"type": "audio", "data": "x"}]))


class ImageGatewayTest(unittest.TestCase):
    setUp = GenerationTest.setUp
    server = GenerationTest.server
    configure = GenerationTest.configure
    answer = staticmethod(GenerationTest.answer)
    wait_receipts = GenerationTest.wait_receipts

    def test_image_selection_forwarding_and_refusal(self):
        self.configure("chat")
        config = copy.deepcopy(self.runtime.config)
        visual = config["connections"][0]
        visual["models"][0].update(image=True, quality=2)
        text = connection("text-only", 1, 0)
        text["url"] = visual["url"]
        config["connections"].append(text)
        self.runtime.save_config(config, self.runtime.revision)
        seen = []

        def classify(context, *args):
            text = prompt_text(context)
            seen.append(text)
            return {"required_quality": 1, "reason": "simple"}

        self.runtime.classifier = classify
        content = [{"type": "text", "text": "describe synthetic"}, IMAGE]

        def post(messages):
            client = http.client.HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=5)
            client.request(
                "POST",
                "/v1/chat/completions",
                json.dumps({"model": "omr/economy", "messages": messages}),
                {"Content-Type": "application/json", "Authorization": "Bearer " + "k" * 48},
            )
            response = client.getresponse()
            status = response.status
            response.read()
            client.close()
            self.wait_receipts()
            return status

        self.assertEqual(post([{"role": "user", "content": content}]), 200)
        self.assertEqual(seen, ["describe synthetic"])
        self.assertEqual(self.calls[-1][2]["messages"][0]["content"], content)
        self.assertEqual(self.calls[-1][2]["model"], visual["models"][0]["upstream"])
        receipt = json.dumps(self.runtime.rows[-1])
        self.assertNotIn("describe synthetic", receipt)
        self.assertNotIn("c3ludGhldGlj", receipt)
        config["connections"][0]["models"][0]["image"] = False
        self.runtime.save_config(config, self.runtime.revision)
        before = len(self.calls)
        self.assertNotEqual(post([{"role": "user", "content": content}]), 200)
        self.assertEqual(len(self.calls), before)

    def test_image_only_empty_and_oversize_use_fallback_and_preserve_image(self):
        self.configure("chat")
        config = copy.deepcopy(self.runtime.config)
        config["connections"][0]["models"][0].update(image=True, quality=3)
        self.runtime.save_config(config, self.runtime.revision)
        decisions = []
        self.runtime.classifier = lambda *args: decisions.append(args) or {"required_quality": 1, "reason": "simple"}
        for content in (
            [IMAGE],
            [{"type": "text", "text": "  "}, IMAGE],
            [{"type": "text", "text": "é" * 32769}, IMAGE],
        ):
            with self.subTest(length=len(json.dumps(content))):
                client = http.client.HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=5)
                client.request(
                    "POST",
                    "/v1/chat/completions",
                    json.dumps({"model": "omr/economy", "messages": [{"role": "user", "content": content}]}),
                    {"Content-Type": "application/json", "Authorization": "Bearer " + "k" * 48},
                )
                response = client.getresponse()
                status = response.status
                response.read()
                client.close()
                self.wait_receipts()
                self.assertEqual(status, 200)
                self.assertEqual(self.calls[-1][2]["messages"][0]["content"], content)
                self.assertNotIn("c3ludGhldGlj", json.dumps(self.runtime.rows[-1]))
        self.assertEqual(decisions, [])

    def test_previous_image_never_reaches_classifier(self):
        self.configure("chat")
        config = copy.deepcopy(self.runtime.config)
        config["connections"][0]["models"][0].update(image=True, quality=3)
        self.runtime.save_config(config, self.runtime.revision)
        seen = []
        self.runtime.classifier = lambda context, *args: (
            seen.append(context) or {"required_quality": 1, "reason": "simple"}
        )
        messages = [
            {"role": "user", "content": [IMAGE]},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "continue"},
        ]
        client = http.client.HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=5)
        client.request(
            "POST",
            "/v1/chat/completions",
            json.dumps({"model": "omr/economy", "messages": messages}),
            {"Content-Type": "application/json", "Authorization": "Bearer " + "k" * 48},
        )
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        response.read()
        client.close()
        self.wait_receipts()
        self.assertEqual(len(seen), 1)
        self.assertNotIn("c3ludGhldGlj", json.dumps(seen))
        self.assertEqual(self.calls[-1][2]["messages"], messages)
