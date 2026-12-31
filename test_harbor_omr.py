import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import harbor_omr


def receipt(status="completed", model="gpt-6.1-terra", error=None):
    return {"status": status, "model_observed": model, "error": error, "candidates": ["a", "b"]}


class Judge(unittest.TestCase):
    def test_pass_needs_reward_and_only_completed_receipts(self):
        row = harbor_omr.judge("hermes", "economy", [("economy", "fix-git", 1.0, None)], [receipt(), receipt()])
        self.assertEqual(row["verdict"], "pass")
        self.assertEqual(row["served"], {"gpt-6.1-terra": 2})
        self.assertEqual(row["candidates"], [2])

    def test_refused_request_fails_even_when_task_solved(self):
        row = harbor_omr.judge(
            "x",
            "economy",
            [("economy", "fix-git", 1.0, None)],
            [receipt(), receipt("invalid_request", None, "unsupported_pi_ai_option")],
        )
        self.assertEqual(row["verdict"], "fail")
        self.assertIn("unsupported_pi_ai_option x1", row["reason"])

    def test_no_receipt_fails(self):
        # an agent that fell back to another provider leaves no receipt
        row = harbor_omr.judge("x", "quality", [("quality", "fix-git", 1.0, None)], [])
        self.assertEqual(row["verdict"], "fail")
        self.assertIn("no OMR receipt", row["reason"])

    def test_unsolved_task_fails(self):
        row = harbor_omr.judge("aider", "balanced", [("balanced", "fix-git", 0.0, None)], [receipt()])
        self.assertEqual(row["verdict"], "fail")
        self.assertIn("task not solved (OMR served every request)", row["reason"])


if __name__ == "__main__":
    unittest.main()
