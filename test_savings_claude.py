import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.savings import claude_run as c


class ClaudeSavingsTests(unittest.TestCase):
    def test_price_split_and_unknown(self):
        usage = {
            "input_tokens": 1000000,
            "cache_creation_input_tokens": 1000000,
            "cache_read_input_tokens": 1000000,
            "output_tokens": 1000000,
        }
        self.assertAlmostEqual(c.price("claude-opus-5-6", usage, 0.25), 31.45)
        self.assertAlmostEqual(c.price("claude-opus-5-6", usage, None), 32.2)
        with self.assertRaises(ValueError):
            c.price("unknown", usage, 0)
        self.assertAlmostEqual(c.price("claude-haiku-5-5", usage, 0), 4.05)
        self.assertAlmostEqual(c.price("claude-haiku-5-5", usage, 0, "claude-opus-5-6"), 32.2)
        self.assertAlmostEqual(c.price("claude-opus-5-6", usage, 0, "claude-haiku-5-5"), 4.05)
        self.assertAlmostEqual(c.price("claude-haiku-5-5", {"input_tokens": 100000}, 0), 0.01)
        self.assertAlmostEqual(c.price("claude-haiku-5-5", {"input_tokens": 100001}, 0), 0.0500005)
        self.assertEqual(c.config("haiku", Path("."), Path("."))["routes"]["haiku"]["effort"], "low")
        self.assertEqual(
            c.config("haiku", Path("."), Path("."), effort="medium")["routes"]["haiku"]["effort"], "medium"
        )
        self.assertEqual(c.config("omr", Path("."), Path("."), effort="medium")["routes"]["haiku"]["effort"], "low")

    def test_child_environment(self):
        with patch.dict(
            c.os.environ,
            {
                "ANTHROPIC_API_KEY": "secret",
                "ANTHROPIC_AUTH_TOKEN": "secret",
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "CLAUDECODE": "1",
            },
        ):
            env = c.child_env(1234, "session")
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
        self.assertNotIn("CLAUDE_CODE_USE_BEDROCK", env)
        self.assertNotIn("CLAUDECODE", env)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:1234")

    def test_run_task_judges_pristine_check_after_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / "task"
            task.mkdir()
            (task / "prompt.txt").write_text("Solve the task")
            (task / "check.sh").write_text("#!/bin/bash\nexit 1\n")
            (task / ".tests.sha256").write_text("original")
            binary = root / "claude"
            binary.write_text(
                '#!/bin/sh\nprintf "exit 0\\n" > check.sh\nprintf changed > .tests.sha256\n'
                'printf \'{"num_turns":2,"modelUsage":{"m":{"cacheCreationEphemeral5mInputTokens":7}}}\'\nexit 3\n'
            )
            binary.chmod(0o755)
            with patch.dict(c.os.environ, {"PATH": str(root) + ":" + c.os.environ["PATH"]}):
                row = c.run_task(task, 1234, 5)
            self.assertFalse(row["passed"])
            self.assertEqual(row["agent"], "exit 3")
            self.assertEqual(row["turns"], 2)
            self.assertEqual(row["cache_write_5m"], 7)

    def test_fixed_gateway_starts_and_stops_offline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc, port = c.start_gateway("opus", root, root)
            try:
                self.assertIsNone(proc.poll())
                self.assertGreater(port, 0)
            finally:
                c.stop_gateway(proc)
            self.assertIsNotNone(proc.poll())

    def test_report_and_mismatched_pairs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            rows = []
            for task in ("21-first", "22-second"):
                for arm in ("opus", "omr"):
                    rows.append(
                        {
                            "series": 1,
                            "arm": arm,
                            "task": task,
                            "session": arm + task,
                            "passed": task != "22-second",
                            "agent": "exit 0",
                            "seconds": 2,
                            "turns": 1,
                            "cache_write_5m": 0,
                            "cache_write_1h": 0,
                        }
                    )
            (root / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            for arm in ("opus", "omr"):
                receipts = []
                for task in ("21-first", "22-second"):
                    model = "claude-opus-5-6" if arm == "opus" or task == "22-second" else "claude-sonnet-5-6"
                    receipts.append(
                        {
                            "session": arm + task,
                            "model_observed": model,
                            "effort_transmitted": "medium",
                            "status": "completed" if task == "21-first" else "error",
                            "usage": {"input_tokens": 1000000},
                            "classification": {"complexity_score": 0.5},
                        }
                    )
                (root / f"receipts-{arm}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in receipts))
            with patch.object(c, "claude_version", return_value="test"):
                result = c.report(root)
            self.assertEqual(result["saving_percent"], 25)
            self.assertEqual(result["tasks_where_omr_not_cheaper"], ["22-second"])
            self.assertEqual(result["arms"]["opus"]["series"][0]["solved"], 1)
            self.assertEqual(result["arms"]["opus"]["series"][0]["failed_requests"], 1)
            self.assertNotIn("session", json.dumps(result))
            (root / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows[:-1]))
            with self.assertRaisesRegex(ValueError, "(?i)match"):
                c.report(root)


if __name__ == "__main__":
    unittest.main()
