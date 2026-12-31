import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.savings import claude_swebench as b


class ClaudeSwebenchTests(unittest.TestCase):
    def test_quota_and_fail_closed(self):
        data = {
            "type": "control_response",
            "response": {
                "response": {
                    "rate_limits": {
                        "limits": [
                            {"scope": None, "percent": 45},
                            {"scope": "model", "percent": 99},
                            {"scope": None, "percent": 70},
                        ]
                    }
                }
            },
        }
        self.assertEqual(b.parse_quota(json.dumps(data)), 70)
        for value in ("", "{}", "{broken"):
            with self.assertRaises(ValueError):
                b.parse_quota(value)

    def test_wrapper_refuses_empty_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrapper"
            path.write_text(b.WRAPPER)
            result = subprocess.run(
                ["bash", str(path), "true"], env={"PATH": "/usr/bin:/bin"}, capture_output=True, check=False
            )
            self.assertNotEqual(result.returncode, 0)

    def test_resume_ignores_null(self):
        rows = [
            {"task": "x", "series": 1, "arm": "haiku", "passed": None},
            {"task": "x", "series": 1, "arm": "opus", "passed": False},
        ]
        self.assertEqual(b.completed(rows), {(1, "opus", "x")})

    def test_report_paired_subset_and_escalation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = []
            for task, series in [("a", 1), ("a", 2), ("b", 1)]:
                for arm in b.ARMS:
                    if task == "b" and arm == "omr":
                        continue
                    session = f"{task}-{series}-{arm}"
                    rows.append(
                        {
                            "task": task,
                            "series": series,
                            "arm": arm,
                            "session": session,
                            "group": "easy",
                            "passed": not (arm == "haiku" and series == 1),
                            "seconds": 2,
                            "agent": "exit 0",
                            "turns": 2,
                        }
                    )
                    receipt = {
                        "session": session,
                        "model_observed": "claude-opus-5-6",
                        "status": "completed",
                        "effort_transmitted": "medium",
                        "usage": {"input_tokens": 1000000},
                    }
                    with (root / f"receipts-{arm}.jsonl").open("a") as f:
                        f.write(json.dumps(receipt) + "\n")
            (root / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            with patch.object(b.c, "claude_version", return_value="test"):
                report = b.report(root)
            self.assertEqual(report["excluded_cells"], [{"task": "b", "series": 1}])
            self.assertEqual(report["tasks_haiku_failed"], ["a"])
            self.assertTrue(report["haiku_failed_subset_selected_after_observation"])
            self.assertEqual(report["haiku_then_opus"]["all"]["usd"], 12)
            self.assertEqual(report["haiku_then_opus"]["all"]["solved"], 2)
            self.assertNotIn("session", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
