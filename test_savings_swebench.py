import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import results
from tools.savings import swebench


class SwebenchBaselineTests(unittest.TestCase):
    def test_delegation_reads_counted_dataset_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = root / "baseline"
            baseline.mkdir()
            (baseline / "campaign.json").write_text(json.dumps({"quota": None}))
            rows = [
                results.trial(
                    id="sol/example/1",
                    task="example",
                    arm="sol",
                    series=1,
                    solved=True,
                    usd=0.25,
                    requests=3,
                    duration_s=10,
                    details={"cached_input": 0.9},
                ),
                results.trial(id="sol/example/1/1", task="example", arm="sol", series=1, excluded="aborted"),
            ]
            results.write_trials(baseline, rows)
            tasks = root / "tasks.txt"
            tasks.write_text("example\ttier\n")
            args = SimpleNamespace(baseline=baseline, tasks=tasks, runs=root, arm="sol-terra", out=root / "out.json")
            trial = {
                "task": "example",
                "started_at": None,
                "solved": True,
                "usd": 0.1,
                "requests": 1,
                "requests_by_model": {"gpt-terra": 1},
                "back_to_sol": 0,
                "reasons": {},
                "cached_input": None,
                "exception": None,
                "agent_seconds": 4,
            }
            with (
                patch.object(swebench, "read_list", return_value=[("example", "tier")]),
                patch.object(swebench, "arm_rows", return_value=([trial], {})),
                patch("omr_langfuse.load_credentials", return_value={}),
            ):
                swebench.delegation(args)
            report = json.loads(args.out.read_text())
            self.assertEqual(report["totals"]["sol"]["trials"], 1)
            self.assertEqual(report["totals"]["sol"]["usd"], 0.25)
            self.assertEqual(report["tasks"]["example"]["sol"][0]["cached_input"], 0.9)


if __name__ == "__main__":
    unittest.main()
