import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.savings import publish_swebench


class PublishSwebenchTest(unittest.TestCase):
    def test_steps_are_allowlisted(self):
        steps = [
            {
                "kind": "discuss",
                "ok": True,
                "message": "PRIVATE",
                "answer": "PRIVATE",
                "decision": {"model": "model", "decision_score": 0.3, "reason": "routing"},
                "requests": 2,
                "usd": 0.2,
            }
        ]
        clean = publish_swebench.clean_steps(steps)
        self.assertEqual(
            clean,
            [
                {
                    "kind": "discuss",
                    "ok": True,
                    "model": "model",
                    "requests": 2,
                    "usd": 0.2,
                    "decider_score": 0.3,
                    "reason": "routing",
                }
            ],
        )
        self.assertNotIn("PRIVATE", str(clean))

    def test_error_keeps_a_class_name_only(self):
        self.assertIsNone(publish_swebench.public_error(None))
        self.assertEqual(publish_swebench.public_error("CancelledError"), "CancelledError")
        self.assertEqual(publish_swebench.public_error("asyncio.TimeoutError: PRIVATE"), "TimeoutError")
        self.assertEqual(publish_swebench.public_error("stream PRIVATE disconnected"), "UnclassifiedError")

    def test_synthetic_join_and_reviewer(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            job = runs / "jobs/fusion-high/task/attempt"
            state = runs / "state/fusion-high/task"
            (job / "agent").mkdir(parents=True)
            state.mkdir(parents=True)
            session = hashlib.sha256(b"thread").hexdigest()[:16]
            (job / "agent/codex.txt").write_text('{"thread_id":"thread"}')
            (job / "result.json").write_text(
                json.dumps(
                    {
                        "task_name": "task",
                        "started_at": "2026-01-01T00:00:00+00:00",
                        "finished_at": "2026-01-01T00:00:10+00:00",
                        "agent_execution": {
                            "started_at": "2026-01-01T00:00:00+00:00",
                            "finished_at": "2026-01-01T00:00:10+00:00",
                        },
                        "verifier_result": {"rewards": {"reward": 1.0}},
                    }
                )
            )
            (state / "receipts.jsonl").write_text("")
            (state / "fusion.jsonl").write_text(
                json.dumps(
                    {
                        "session": session,
                        "workflow": "critique",
                        "judge_score": 4,
                        "reviewers": [{"model": "claude-test", "cost_usd": 0.1}],
                    }
                )
            )
            old = {
                "task": "task",
                "solved": True,
                "agent_seconds": 10,
                "requests": 0,
                "group": "easy",
                "usd": 0.1,
                "conversation": {"steps": [{"kind": "go", "message": "PRIVATE"}]},
            }
            report = {"arms": {"fusion-high": {"langfuse": {"receipts_not_in_langfuse": 1}, "trials": [old]}}}
            rows = publish_swebench.swebench_chat(report, runs)
            self.assertEqual(rows[0]["models"][0]["role"], "reviewer")
            self.assertEqual(rows[0]["models"][0]["usd"], 0.1)
            self.assertEqual(
                [rows[0]["details"][k] for k in ("workflow_single", "workflow_cascade", "workflow_critique")], [0, 0, 1]
            )
            self.assertNotIn("PRIVATE", json.dumps(rows))
            old["requests"] = 1
            with self.assertRaisesRegex(ValueError, "requests mismatch"):
                publish_swebench.swebench_chat(report, runs)


if __name__ == "__main__":
    unittest.main()
