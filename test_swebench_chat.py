import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools" / "savings"))
import swebench_chat as chat
import swebench_chat_logic as logic


class Costs(unittest.TestCase):
    MODELS = [  # noqa: RUF012 - This fixture intentionally shares class data.
        {
            "modelName": "gpt-6.1-terra",
            "matchPattern": "(?i)^(openai/)?(gpt-6.1-terra)$",
            "prices": {"input": {"price": 1e-06}, "input_cache_read": {"price": 5e-08}, "output": {"price": 5e-06}},
        }
    ]

    def receipt(self, request_id, **extra):
        return {
            "request_id": request_id,
            "model_observed": "gpt-6.1-terra",
            "status": "completed",
            "usage": {"input_tokens": 1000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 800}},
            **extra,
        }

    def test_receipt_missing_from_langfuse_is_priced_from_its_table(self):
        import omr_langfuse

        seen = {omr_langfuse._hex("a", 16): {"id": omr_langfuse._hex("a", 16), "totalCost": 0.5}}
        filled, priced = chat.fill_costs(seen, [self.receipt("a"), self.receipt("b")], self.MODELS)
        self.assertEqual(filled[omr_langfuse._hex("a", 16)]["totalCost"], 0.5)
        self.assertAlmostEqual(filled[omr_langfuse._hex("b", 16)]["totalCost"], 200e-06 + 800 * 5e-08 + 100 * 5e-06)
        self.assertEqual(priced, 1)

    def test_offline_price_snapshot_covers_the_three_models(self):
        models = chat.offline_models()
        import omr_langfuse

        for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol"):
            self.assertIsNotNone(omr_langfuse.find_model(models, name), name)

    def test_jev_decisions_cost_input_tokens_only(self):
        rows = [
            {"decision_usage": {"input_tokens": 600, "output_tokens": 56}},
            {"decision_usage": {"input_tokens": 400}},
            {},
        ]
        self.assertEqual(
            chat.decision_cost(rows),
            {"decisions": 2, "input_tokens": 1000, "output_tokens": 56, "usd": 1000 * 0.042e-06},
        )


class Logic(unittest.TestCase):
    def test_check_real_fixture(self):
        path = Path(os.environ.get("OMR_SWEBENCH_DATA", "swebench-verified")) / "django__django-12325/tests/test.sh"
        if not path.exists():
            self.skipTest("fixture absent")
        source = path.read_text()
        result = logic.check_script(source, "/tmp/check")
        self.assertNotIn("git clean -fd", result)
        self.assertNotIn("pip install -e .", result)
        self.assertIn("/tmp/check/config.json", result)
        self.assertIn("/tmp/check/reward.txt", result)
        self.assertEqual(
            set(logic.test_files(source)),
            {
                "tests/invalid_models_tests/test_models.py",
                "tests/invalid_models_tests/test_relative_fields.py",
                "tests/migrations/test_state.py",
            },
        )
        self.assertIn("backup.tar", logic.wrapper_script(logic.test_files(source), "/tmp/check"))

    def test_wrapper_restores_work_and_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            root.mkdir()
            check = Path(temp) / "check"
            check.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            file = root / "test_a.py"
            file.write_text("staged\n")
            subprocess.run(["git", "-C", str(root), "add", "test_a.py"], check=True)
            file.write_text("agent edit\n")
            index = (root / ".git" / "index").read_bytes()
            (check / "check.sh").write_text(
                f"git checkout -- test_a.py\nprintf new > added.py\nprintf 1 > {check}/reward.txt\n"
            )
            script = logic.wrapper_script(["test_a.py", "added.py"], str(check)).replace("/testbed", str(root))
            result = subprocess.run(["bash"], input=script, text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout.strip(), "1")
            self.assertEqual(file.read_text(), "agent edit\n")
            self.assertFalse((root / "added.py").exists())
            self.assertEqual((root / ".git" / "index").read_bytes(), index)

    def test_excerpt(self):
        self.assertEqual(
            logic.excerpt("noise\nFAIL: problem\ndetail\n+ uv run parser.py\nFAILED\n"), "FAIL: problem\ndetail"
        )
        self.assertEqual(logic.excerpt("ok\n______ test_x ______\nE   bad\n"), "______ test_x ______\nE   bad")

    def test_rename(self):
        diff = "diff --git a/src/a.py b/src/a.py\n+++ b/src/a.py\n+foo = 1\n+def hello(x):\n"
        self.assertEqual(logic.rename_candidate(diff, {"src/a.py": ""}), ("hello", "_hello"))
        self.assertEqual(logic.rename_candidate(diff, {"src/a.py": "hello"}), ("foo", "foo_value"))
        self.assertIsNone(logic.rename_candidate(diff.replace("src/a.py", "tests/test_a.py"), {}))
        self.assertTrue(logic.rename_applied("foo", "foo_value", {"a": "foo_value = 1"}))
        self.assertFalse(logic.rename_applied("foo", "foo_value", {"a": "foo_value = 1\nprint(foo)"}))
        hook = "    def _run(self):\n        pass\n\n    run = _run  # socketserver calls run\n"
        self.assertTrue(logic.rename_applied("run", "_run", {"a": hook}))
        self.assertTrue(logic.comment_added("+x\n", "+x\n+ # why\n"))
        self.assertTrue(logic.comment_added("+x = 1\n", "+x = 1  # why\n"))
        self.assertFalse(logic.comment_added("+x = 1  # why\n", "+x = 1  # why\n"))

    def test_commit_and_events(self):
        self.assertTrue(
            logic.commit_coherent("Correct parent link handling", ["django/models.py"], "Parent link breaks")
        )
        self.assertFalse(logic.commit_coherent("Update", ["x.py"], "unrelated"))
        self.assertTrue(
            logic.commit_coherent(
                "Fix visibility of 3D axes",
                ["lib/mpl_toolkits/mplot3d/axes3d.py"],
                "[Bug]: set_visible() not working for 3d projection",
            )
        )
        self.assertFalse(logic.commit_coherent("Apply requested changes", ["src/a.py"], "Parser drops unicode"))
        events = "\n".join(
            json.dumps(x)
            for x in [
                {"type": "thread.started", "thread_id": "abc"},
                {"type": "item.completed", "item": {"type": "command_execution", "command": "pytest tests"}},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
            ]
        )
        self.assertTrue(logic.ran_tests(events))
        self.assertEqual(logic.last_message(events), "done")
        self.assertEqual(logic.thread_id(events), "abc")

    def test_attribute(self):
        receipts = [{"ts": "2026-01-01T00:00:03Z", "elapsed_ms": 2000}, {"ts": "2026-01-01T00:00:10Z", "elapsed_ms": 0}]
        steps = [{"started_at": "2026-01-01T00:00:00Z", "ended_at": "2026-01-01T00:00:02Z"}]
        self.assertEqual(logic.attribute(receipts, steps), [[receipts[0]]])

    def test_select(self):
        rows = chat.select_tasks(["s1", "s2"], [f"e{i}" for i in range(10)], 20261126)
        self.assertEqual(len(rows), 10)
        self.assertEqual([group for _, group in rows[:4]], ["sol-only", "easy", "sol-only", "easy"])
        self.assertEqual(rows, chat.select_tasks(["s1", "s2"], [f"e{i}" for i in range(10)], 20261126))


if __name__ == "__main__":
    unittest.main()
