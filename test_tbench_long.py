import hashlib
import json
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / "tools" / "savings"))
import tbench_long as longbench


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value))


class LongBench(unittest.TestCase):
    def test_offline_report(self):
        with tempfile.TemporaryDirectory() as temp:
            runs = Path(temp)
            write(runs / "groups.json", {"alpha": "both"})
            write(
                runs / "quota-before.json", {"x-codex-secondary-used-percent": "40", "x-codex-credits-balance": "500.5"}
            )
            for arm in ("sol", "fusion-high"):
                job = runs / "jobs" / arm / "alpha"
                write(job / "result.json", {})
                state = runs / "state" / arm / "alpha"
                write(
                    state / "config.json", {"connections": [{"models": [{"id": "route1", "upstream": "gpt-6.1-sol"}]}]}
                )
                receipts = []
                fusion = []
                for i in range(2):
                    thread = f"{arm}-{i}"
                    session = hashlib.sha256(thread.encode()).hexdigest()[:16]
                    trial = job / f"trial{i}"
                    write(
                        trial / "result.json",
                        {
                            "task_name": "alpha",
                            "started_at": "2026-01-01T00:00:00+00:00",
                            "finished_at": "2026-01-01T00:01:00+00:00",
                            "verifier_result": {"rewards": {"reward": int(i == 0)}},
                        },
                    )
                    write(trial / "agent" / "codex.txt", json.dumps({"thread_id": thread}, separators=(",", ":")))
                    receipts.append(
                        {
                            "request_id": thread,
                            "session": session,
                            "route": "route1",
                            "status": "completed",
                            "model_observed": "gpt-6.1-sol",
                            "usage": {"input_tokens": 1000, "output_tokens": 100},
                        }
                    )
                    if arm == "fusion-high" and i == 0:
                        fusion.append(
                            {
                                "session": session,
                                "workflow": "Cascade",
                                "accepted": True,
                                "judge_score": 4,
                                "reviewers": [{"cost_usd": 0.25}],
                                "private_text": "never expose",
                            }
                        )
                write(state / "receipts.jsonl", "".join(json.dumps(r) + "\n" for r in receipts))
                if fusion:
                    write(state / "fusion.jsonl", "".join(json.dumps(r) + "\n" for r in fusion))
            out = runs / "report.json"
            longbench.report(Namespace(runs=runs, out=out, arms="sol,fusion-high", offline=True))
            result = json.loads(out.read_text())
            sol = result["arms"]["sol"]["summary"]
            fused = result["arms"]["fusion-high"]["summary"]
            self.assertEqual(sol["solved"], 1)
            self.assertEqual(sol["tasks"]["alpha"], "1/2")
            self.assertEqual(fused["fusion"]["workflows"], {"Cascade": 1})
            self.assertEqual(fused["fusion"]["trials_with_workflow"], 1)
            self.assertAlmostEqual(fused["usd"] - sol["usd"], 0.25)
            self.assertEqual(fused["groups"]["both"]["solved"], 1)
            self.assertNotIn("never expose", out.read_text())
            self.assertEqual(result["quota"], {"before": {"x-codex-secondary-used-percent": "40"}})

    def test_task_major_launch_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write(root / "tasks.txt", "alpha\tboth\nbeta\n")
            args = Namespace(
                runs=root / "runs", dataset=root / "dataset", tasks=root / "tasks.txt", arms="sol,fusion-high"
            )
            write(args.runs / "parallel", "1")
            write(args.runs / "jobs" / "sol" / "alpha" / "old.txt", "old")
            events = []

            class Process:
                def __init__(self, command):
                    self.command = command
                    events.append(("launch", command[3], command[command.index("--name") + 1]))

                def poll(self):
                    return 0

            def clean(path):
                events.append(("clean", path.name))

            with (
                patch.object(longbench, "weekly_quota", return_value=(10, None)),
                patch.object(longbench.swebench, "quota"),
                patch("omr_langfuse.load_credentials", return_value={}),
                patch.object(longbench.subprocess, "Popen", side_effect=Process),
                patch.object(longbench, "remove_images", side_effect=clean),
                patch.object(longbench.shutil, "disk_usage", return_value=Namespace(used=0)),
            ):
                longbench.drive(args)
            self.assertEqual(
                events,
                [
                    ("launch", "sol", "alpha"),
                    ("launch", "fusion-high", "alpha"),
                    ("clean", "alpha"),
                    ("launch", "sol", "beta"),
                    ("launch", "fusion-high", "beta"),
                    ("clean", "beta"),
                ],
            )
            self.assertEqual(len(list((args.runs / "aborted" / "sol").glob("alpha-*"))), 1)
            self.assertEqual(json.loads((args.runs / "groups.json").read_text()), {"alpha": "both", "beta": None})

    def test_quota_guard_before_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write(root / "tasks.txt", "alpha\tboth\n")
            args = Namespace(runs=root / "runs", dataset=root / "dataset", tasks=root / "tasks.txt", arms="sol")
            with (
                patch.object(longbench, "weekly_quota", return_value=(80, None)),
                patch.object(longbench.swebench, "quota"),
                patch("omr_langfuse.load_credentials", return_value={}),
                patch.dict(os.environ, {"OMR_MAX_WEEKLY_PCT": "75"}),
                patch.object(longbench.subprocess, "Popen", side_effect=AssertionError("must not launch")) as popen,
                patch.object(longbench.shutil, "disk_usage", return_value=Namespace(used=0)),
                self.assertRaises(SystemExit) as exc,
            ):
                longbench.drive(args)
            self.assertEqual(exc.exception.code, 4)
            self.assertIn("80", (args.runs / "STOPPED-quota").read_text())
            popen.assert_not_called()

    def test_full_five_hour_window_waits_for_reset(self):
        readings = [
            {
                "x-codex-primary-used-percent": "100",
                "x-codex-primary-reset-after-seconds": "600",
                "x-codex-secondary-used-percent": "40",
            },
            {
                "x-codex-primary-used-percent": "3",
                "x-codex-primary-reset-after-seconds": "18000",
                "x-codex-secondary-used-percent": "41",
            },
        ]
        with (
            patch.object(longbench, "read_quota", side_effect=readings),
            patch.object(longbench.time, "sleep") as sleep,
        ):
            self.assertEqual(longbench.weekly_quota(), (41, None))
        sleep.assert_called_once_with(630)

    def test_credits_skip_window_wait(self):
        reading = {
            "x-codex-primary-used-percent": "100",
            "x-codex-primary-reset-after-seconds": "600",
            "x-codex-secondary-used-percent": "100",
            "x-codex-credits-has-credits": "True",
            "x-codex-credits-balance": "500.5",
        }
        with (
            patch.object(longbench, "read_quota", return_value=reading),
            patch.object(longbench.time, "sleep") as sleep,
        ):
            self.assertEqual(longbench.weekly_quota(), (100, 500.5))
        sleep.assert_not_called()

    def test_credit_cap_stops_past_weekly_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write(root / "tasks.txt", "alpha\tboth\nbeta\n")
            args = Namespace(runs=root / "runs", dataset=root / "dataset", tasks=root / "tasks.txt", arms="sol")
            launched = []

            class Process:
                def __init__(self, command):
                    launched.append(command[command.index("--name") + 1])

                def poll(self):
                    return 0

            clock = iter(range(0, 100000, 700))
            with (
                patch.object(longbench, "weekly_quota", side_effect=[(100, 1000.0), (100, 1000.0), (100, 850.0)]),
                patch.object(longbench.swebench, "quota"),
                patch("omr_langfuse.load_credentials", return_value={}),
                patch.dict(os.environ, {"OMR_MAX_WEEKLY_PCT": "75", "OMR_MAX_CREDITS_SPENT": ""}),
                patch.object(longbench.time, "monotonic", side_effect=lambda: next(clock)),
                patch.object(longbench.subprocess, "Popen", side_effect=Process),
                patch.object(longbench, "remove_images"),
                patch.object(longbench.shutil, "disk_usage", return_value=Namespace(used=0)),
                self.assertRaises(SystemExit) as exc,
            ):
                longbench.drive(args)
            self.assertEqual(exc.exception.code, 5)
            self.assertEqual(launched, ["alpha"])
            self.assertIn("150.0 credits spent (cap 100.0)", (args.runs / "STOPPED-credits").read_text())


if __name__ == "__main__":
    unittest.main()
