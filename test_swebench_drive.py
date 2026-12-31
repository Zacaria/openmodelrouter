import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools" / "savings"))
import swebench


def job(root, *exceptions):
    path = Path(root) / "django__django-1"
    path.mkdir()
    (path / "result.json").write_text("{}")
    for i, exception in enumerate(exceptions):
        trial = path / f"django__django-1__t{i}"
        trial.mkdir()
        info = {"exception_type": exception[0], "exception_message": exception[1]} if exception else None
        (trial / "result.json").write_text(json.dumps({"exception_info": info}))
    return path


class Finished(unittest.TestCase):
    def test_two_trials_finish_a_job_even_when_the_model_failed(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(swebench.finished(job(root, None, ("NonZeroAgentExitCodeError", "exit 1"))))

    def test_a_trial_whose_environment_never_built_is_replayed(self):
        # a registry lookup timeout says nothing about the model: the job must run again
        with tempfile.TemporaryDirectory() as root:
            failed = ("RuntimeError", "Docker compose command failed for environment x. ... build. Return code: 17")
            self.assertFalse(swebench.finished(job(root, None, failed)))

    def test_a_cancelled_trial_is_replayed(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(swebench.finished(job(root, None, ("CancelledError", ""))))

    def test_one_trial_is_not_enough(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(swebench.finished(job(root, None)))


class Delegation(unittest.TestCase):
    def test_back_to_sol_counts_only_returns(self):
        self.assertEqual(
            swebench.back_to_sol(
                ["gpt-6.1-sol", "gpt-6.1-terra", "gpt-6.1-terra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6.1-sol"]
            ),
            2,
        )
        self.assertEqual(swebench.back_to_sol(["gpt-6.1-sol"]), 0)

    def test_receipt_stats_sorts_and_resolves_routes_and_reasons(self):
        receipts = [
            {"timestamp": "3", "route": "s", "reason": "tool_failure"},
            {"timestamp": "1", "route": "s"},
            {"timestamp": "2", "route": "unknown", "model_observed": "gpt-6.1-terra", "reason": None},
        ]
        models = {"s": {"upstream": "gpt-6.1-sol"}}
        self.assertEqual(swebench.receipt_stats(receipts, models), (1, {"none": 2, "tool_failure": 1}))

    def test_comparison_uses_shared_selected_tasks_and_weighted_request_share(self):
        baseline = {
            "a": {"sol": [{"solved": True, "usd": 2.0}]},
            "baseline-only": {"sol": [{"solved": True, "usd": 100.0}]},
        }

        def row(task, solved, usd, counts):
            return {
                "task": task,
                "started_at": "2026",
                "solved": solved,
                "usd": usd,
                "requests": sum(counts.values()),
                "requests_by_model": counts,
                "back_to_sol": 1,
                "reasons": {"none": 1},
                "cached_input": None,
                "exception": None,
                "agent_seconds": 10,
            }

        rows = [
            row("a", True, 0.5, {"gpt-6.1-terra medium": 3, "gpt-6.1-sol": 1}),
            row("a", False, 1.0, {}),
            row("run-only", True, 10.0, {"gpt-6.1-terra": 1}),
        ]
        tasks, totals = swebench.delegation_data(baseline, rows, {"a": "hard"}, {"a", "run-only"}, "sol-terra")
        self.assertEqual(list(tasks), ["a"])
        self.assertEqual([r["terra_share"] for r in tasks["a"]["sol-terra"]], [0.75, None])
        self.assertEqual(totals["sol"], {"trials": 1, "solved": 1, "usd": 2.0, "mean_usd": 2.0})
        self.assertEqual(
            totals["sol-terra"],
            {"trials": 2, "solved": 1, "usd": 1.5, "mean_usd": 0.75, "requests": 4, "terra_share": 0.75},
        )


if __name__ == "__main__":
    unittest.main()
