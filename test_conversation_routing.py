import tempfile
import unittest
from pathlib import Path

from desktop_engine import Runtime, default_config
from test_desktop import connection


class ConversationRoutingTest(unittest.TestCase):
    def test_default_routes_on_the_last_message(self):
        # Measured on 20/12: the last-message s1d1 decider solves more for less (docs/savings.md).
        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            self.assertEqual(config["conversation_messages"], 0)
            config["connections"] = [connection("luna", 1, 1), connection("terra", 2, 2)]
            runtime.save_config(config, 0)
            results = iter([2, 1])
            runtime.classifier = lambda *args: {"required_quality": next(results), "reason": "task_requirement"}
            data = {"model": "omr/economy", "messages": [{"role": "user", "content": "Implement a complex task"}]}
            runtime.select(data, "chat", "s", {}, None, 0)
            data["messages"].append({"role": "user", "content": "go"})
            row = {}
            _, route = runtime.select(data, "chat", "s", row, None, 0)
            self.assertEqual((route["model"], row["reason"]), ("luna", "task_requirement"))

    def test_session_keeps_quality_for_go(self):
        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            config["conversation_messages"] = 3
            config["connections"] = [connection("luna", 1, 1), connection("terra", 2, 2)]
            runtime.save_config(config, 0)
            results = iter([2, 1])
            runtime.classifier = lambda *args: {"required_quality": next(results), "reason": "task_requirement"}
            data = {"model": "omr/economy", "messages": [{"role": "user", "content": "Implement a complex task"}]}
            runtime.select(data, "chat", "s", {}, None, 0)
            data["messages"].append({"role": "user", "content": "go"})
            row = {}
            _, route = runtime.select(data, "chat", "s", row, None, 0)
            self.assertEqual(route["model"], "terra")
            self.assertEqual(row["reason"], "conversation_floor")
            self.assertEqual(row["conversation_level"], 2)

    def test_new_task_releases_floor(self):
        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            config["conversation_messages"] = 3
            config["connections"] = [connection("luna", 1, 1), connection("terra", 2, 2)]
            runtime.save_config(config, 0)
            answers = iter(
                [
                    {"required_quality": 2, "reason": "task_requirement"},
                    {"required_quality": 1, "reason": "task_requirement", "new_task": 0.9},
                ]
            )
            runtime.classifier = lambda *args: next(answers)
            data = {"model": "omr/economy", "messages": [{"role": "user", "content": "task"}]}
            runtime.select(data, "chat", "s", {}, None, 0)
            data["messages"].append({"role": "user", "content": "summary"})
            row = {}
            _, route = runtime.select(data, "chat", "s", row, None, 0)
            self.assertEqual((route["model"], row["conversation_level"], row["new_task"]), ("luna", 1, 0.9))

    def test_history_skips_harness_and_clips(self):
        from desktop_managed import decision_text, earlier_messages

        data = {
            "input": [
                {"role": "user", "content": "abcdefghij"},
                {"role": "user", "content": " <environment_context>ignore"},
                {"role": "user", "content": "go"},
            ]
        }
        self.assertEqual(earlier_messages(data, 3, 7), ["ab\n…\nij"])
        self.assertEqual(earlier_messages(data, 0), [])
        self.assertEqual(decision_text({"messages": [data["input"][-1]], "earlier": []}), "go")
        self.assertEqual(
            decision_text({"messages": [{"role": "user", "content": "x" * 65536}], "earlier": ["old"]}), "x" * 65536
        )

    def test_zero_disables_history_in_classifier(self):
        from desktop_managed import decision_text

        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            config["connections"] = [connection()]
            config["conversation_messages"] = 0
            runtime.save_config(config, 0)

            def classify(context, *args):
                self.assertEqual(context["earlier"], [])
                self.assertEqual(decision_text(context), "go")
                return {"required_quality": 1, "reason": "simple"}

            runtime.classifier = classify
            runtime.select(
                {
                    "model": "omr/economy",
                    "messages": [{"role": "user", "content": "old"}, {"role": "user", "content": "go"}],
                },
                "chat",
                "s",
                {},
                None,
                0,
            )

    def test_jev_explicit_history_consent_and_question(self):
        from desktop_engine import decider_identity

        for allow in (False, True):
            with self.subTest(allow=allow), tempfile.TemporaryDirectory() as d:
                runtime = Runtime(Path(d), "k" * 48)
                config = default_config()
                c = connection()
                config["connections"] = [c]
                config["conversation_messages"] = 3
                config["decider"] = {
                    "connection": c["id"],
                    "mode": "server",
                    "model": "jev-1.13.0",
                    "protocol": "jev",
                    "consent": True,
                }
                if allow:
                    config["decider"]["conversation"] = True
                runtime.save_config(config, 0, consent_for=decider_identity(config))

                def api(conn, method, path, payload, *args, allow=allow, **kwargs):
                    self.assertEqual("new_task" in payload["questions"], allow)
                    self.assertEqual("Earlier user messages" in payload["state"]["prompt"], allow)
                    answers = {
                        "quality": {
                            "type": "choice",
                            "choice": "1",
                            "confidence": 1,
                            "probabilities": {"1": 1, "2": 0, "3": 0},
                        }
                    }
                    if allow:
                        answers["new_task"] = {"type": "noul", "noul": 0.9}
                    return {"model": "jev-1.13.0", "answers": answers}

                runtime.api = api
                row = {}
                runtime.select(
                    {
                        "model": "omr/economy",
                        "messages": [{"role": "user", "content": "old"}, {"role": "user", "content": "go"}],
                    },
                    "chat",
                    "s",
                    row,
                    None,
                    0,
                )
                self.assertNotIn("old", str(row))
                self.assertEqual("new_task" in row, allow)

    def test_validation_and_saved_defaults(self):
        import json

        from desktop_engine import validate_config

        for key, value in [("conversation_messages", 9), ("new_task_threshold", 1.5)]:
            config = default_config()
            config[key] = value
            with self.assertRaisesRegex(ValueError, "invalid_config"):
                validate_config(config)
        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            runtime.save_config(config, 0)
            path = Path(d, "config.json")
            saved = json.loads(path.read_text())
            for k in ("conversation_messages", "new_task_threshold"):
                saved["config"].pop(k)
            path.write_text(json.dumps(saved))
            reloaded = Runtime(Path(d), "k" * 48)
            self.assertEqual(reloaded.config["conversation_messages"], 0)
            self.assertEqual(reloaded.config["new_task_threshold"], 0.5)

    def test_new_task_decoder_rejects_bad_answers(self):
        from desktop_deciders import decode_ollama_systemone

        response = {
            "model": "jev",
            "answers": {
                "quality": {"type": "choice", "choice": "1", "confidence": 1, "probabilities": {"1": 1, "2": 0, "3": 0}}
            },
        }
        for value in (None, float("nan"), 1.1, True):
            response["answers"]["new_task"] = {"type": "noul", "noul": value}
            with self.assertRaisesRegex(ValueError, "invalid_decision"):
                decode_ollama_systemone(response, "jev", new_task=True)


if __name__ == "__main__":
    unittest.main()
