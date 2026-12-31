import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.savings import claude_delegation as d


def event(model, ident, parent, inp=1):
    return {
        "type": "assistant",
        "parent_tool_use_id": parent,
        "message": {"id": ident, "model": model, "usage": {"input_tokens": inp}, "content": []},
    }


def result(model, main_input, child_input, main_output=0, child_output=0):
    return {
        "type": "result",
        "is_error": False,
        "subtype": "success",
        "modelUsage": {
            model: {
                "provider": "firstParty",
                "inputTokens": main_input,
                "outputTokens": main_output,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "cacheCreationEphemeral5mInputTokens": 0,
                "cacheCreationEphemeral1hInputTokens": 0,
            },
            d.HAIKU: {
                "provider": "firstParty",
                "inputTokens": child_input,
                "outputTokens": child_output,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "cacheCreationEphemeral5mInputTokens": 0,
                "cacheCreationEphemeral1hInputTokens": 0,
            },
        },
    }


class DelegationTests(unittest.TestCase):
    def test_sonnet_solo_does_not_require_reader(self):
        main = event("claude-sonnet-5-6", "a", None)
        done = result("claude-sonnet-5-6", 1, 0)
        del done["modelUsage"][d.HAIKU]
        data = d.telemetry([main, done], "sonnet-solo")
        self.assertEqual(data["child_requests"], 0)
        command = d.claude_command("sonnet-solo", "issue")
        self.assertNotIn("--agents", command)
        self.assertNotIn("Agent", command[command.index("--tools") + 1])

    def test_pilot_selects_only_exact_published_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = next(iter(d.tasks()))
            args = ["bench", "run", tmp, "--dataset", tmp, "--task", name]
            with patch.object(sys, "argv", args), patch.object(d.b, "run", return_value=0) as run:
                self.assertEqual(d.main(), 0)
                self.assertEqual(run.call_args.args[0].tasks.read_text(), f"{name}\t{d.tasks()[name]}\n")

    def test_full_series_uses_all_tasks_and_three_arms(self):
        with tempfile.TemporaryDirectory() as tmp:  # noqa: SIM117 - Temporary directory must exist before argv is patched.
            with (
                patch.object(sys, "argv", ["bench", "run", tmp, "--dataset", tmp]),
                patch.object(d.b, "run", return_value=0) as run,
            ):
                self.assertEqual(d.main(), 0)
                self.assertEqual(len(run.call_args.args[0].tasks.read_text().splitlines()), 15)
                self.assertEqual(run.call_args.args[0].arms, "opus,sonnet,sonnet-solo")

    def test_exact_published_tasks(self):
        _, rows = d.results.load(Path(__file__).resolve().parent / "results/swebench/2026-12-22__claude-hard")
        published = {row["task"] for row in d.results.counted(rows)}
        self.assertEqual(set(d.tasks()), set(published))
        self.assertEqual(len(d.tasks()), 15)

    def test_telemetry_counts_and_prices_each_model(self):
        main = event("claude-opus-5-6", "a", None, 1000000)
        child = event(d.HAIKU, "b", "tool-1", 1000000)
        events = [main, child, child, result("claude-opus-5-6", 1000000, 1000000)]
        main["message"]["content"] = [
            {"type": "tool_use", "name": "Agent", "id": "tool-1", "input": {"subagent_type": "reader"}}
        ]
        actual = d.telemetry(events, "opus")
        self.assertEqual(actual["delegations"], 1)
        self.assertEqual(actual["requests_by_model"], {"claude-opus-5-6": 1, d.HAIKU: 1})
        self.assertAlmostEqual(actual["usd"], 4.5)
        self.assertEqual(actual["child_requests"], 1)

    def test_reader_bash_and_disallowed_tools_are_counted_not_rejected(self):
        main = event("claude-opus-5-6", "a", None)
        main["message"]["content"] = [
            {"type": "tool_use", "name": "Agent", "id": "t", "input": {"subagent_type": "reader"}}
        ]
        child = event(d.HAIKU, "b", "t")
        child["message"]["content"] = [
            {"type": "tool_use", "name": "Bash", "input": {"command": "cat > /tmp/repro.py << EOF\nprint(1)\nEOF"}}
        ]
        events = [main, child, result("claude-opus-5-6", 1, 1)]
        self.assertEqual(d.telemetry(events, "opus")["reader_deviations"], 0)
        child["message"]["content"].append({"type": "tool_use", "name": "Write", "id": "w", "input": {}})
        self.assertEqual(d.telemetry(events, "opus")["reader_deviations"], 1)

    def test_shell_allowed_and_other_tools_counted(self):
        main = event("claude-opus-5-6", "a", None)
        main["message"]["content"] = [
            {"type": "tool_use", "name": "Agent", "id": "t", "input": {"subagent_type": "reader"}}
        ]
        child = event(d.HAIKU, "b", "t")
        block = {
            "type": "tool_use",
            "name": "Bash",
            "input": {"command": "PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider tests/test_a.py::test_a"},
        }
        child["message"]["content"] = [block]
        events = [main, child, result("claude-opus-5-6", 1, 1)]
        self.assertEqual(d.telemetry(events, "opus")["reader_delegations"], 1)
        for command in (
            "PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider; touch x",
            "PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider /tmp/repro.py",
            "PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider tests/../x.py",
        ):
            block["input"]["command"] = command
            self.assertEqual(d.telemetry(events, "opus")["reader_deviations"], 0)
        block["name"] = "Write"
        self.assertEqual(d.telemetry(events, "opus")["reader_deviations"], 1)

    def test_refuses_unattributed_child(self):
        with self.assertRaisesRegex(ValueError, "reader"):
            d.telemetry(
                [event("claude-opus-5-6", "a", None), event(d.HAIKU, "b", "t"), result("claude-opus-5-6", 1, 1)], "opus"
            )

    def test_refuses_missing_child_wrong_model_and_incomplete_result(self):
        main = event("claude-sonnet-5-6", "a", None)
        child = event("claude-opus-5-6", "b", "t")
        for events in ([main], [main, child], [main, event(d.HAIKU, "b", "t")]):
            with self.assertRaises(ValueError):
                d.telemetry(events, "sonnet")

    def test_uses_result_output_not_partial_stream_output(self):
        main = event("claude-sonnet-5-6", "a", None)
        main["message"]["content"] = [
            {"type": "tool_use", "name": "Agent", "id": "t", "input": {"subagent_type": "reader"}}
        ]
        child = event(d.HAIKU, "b", "t")
        main["message"]["usage"]["output_tokens"] = 1
        data = d.telemetry([main, child, result("claude-sonnet-5-6", 1, 1, 100, 50)], "sonnet")
        self.assertEqual(data["tokens_by_model"]["claude-sonnet-5-6"]["output_tokens"], 100)
        self.assertAlmostEqual(data["usd"], (2 + 0.1 + 1000 + 25) / 1000000)

    def test_direct_command_and_environment(self):
        args = d.claude_command("sonnet", "issue")
        self.assertIn("claude-sonnet-5-6", args)
        self.assertNotIn("--safe-mode", args)
        agents = json.loads(args[args.index("--agents") + 1])
        self.assertEqual(agents["reader"]["model"], "haiku")
        self.assertNotIn("Edit", agents["reader"]["tools"])
        with patch.dict(
            "os.environ", {"ANTHROPIC_BASE_URL": "http://example", "ANTHROPIC_API_KEY": "secret", "CLAUDECODE": "1"}
        ):
            env = d.direct_env()
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("CLAUDECODE", env)

    def test_quota_guard_stops_before_direct_trial_or_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasklist = root / "tasks.txt"
            tasklist.write_text("example\teasy\n")
            args = SimpleNamespace(
                runs=root,
                tasks=tasklist,
                arms="opus,sonnet",
                dataset=root,
                min_free_gb=20,
                stop_at=92,
                parallel=1,
                series=1,
                timeout=1,
            )
            with (
                patch.object(d.b, "docker", return_value=SimpleNamespace(stdout="/")),
                patch.object(d.b.shutil, "disk_usage", return_value=SimpleNamespace(free=100 * 2**30)),
                patch.object(d.b, "quota", return_value=92),
                patch.object(d.b.c, "start_gateway") as gateway,
                patch.object(d.b, "trial") as trial,
            ):
                self.assertEqual(d.b.run(args, direct=d), 3)
                gateway.assert_not_called()
                trial.assert_not_called()

    def test_resume_skips_completed_and_runs_missing_arms_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasklist = root / "tasks.txt"
            tasklist.write_text("example\teasy\n")
            env = root / "example" / "environment"
            env.mkdir(parents=True)
            (env / "Dockerfile").write_text("FROM base\n")
            (root / "runs.jsonl").write_text(
                json.dumps({"task": "example", "series": 1, "arm": "opus", "passed": True}) + "\n"
            )
            args = SimpleNamespace(
                runs=root,
                tasks=tasklist,
                arms="opus,sonnet,sonnet-solo",
                dataset=root,
                min_free_gb=20,
                stop_at=92,
                parallel=1,
                series=1,
                timeout=1,
            )

            def fake_trial(root, task, group, image, arm, series, port, timeout, wrapper, direct):
                return {"task": task.name, "arm": arm, "series": series, "passed": True}

            with (
                patch.object(d.b, "docker", return_value=SimpleNamespace(stdout="/")),
                patch.object(d.b.shutil, "disk_usage", return_value=SimpleNamespace(free=100 * 2**30)),
                patch.object(d.b, "quota", return_value=10),
                patch.object(d.b.subprocess, "run", return_value=SimpleNamespace(returncode=1)),
                patch.object(d.b.c, "start_gateway") as gateway,
                patch.object(d.b, "trial", side_effect=fake_trial) as trial,
            ):
                self.assertEqual(d.b.run(args, direct=d), 0)
                self.assertEqual({call.args[4] for call in trial.call_args_list}, {"sonnet", "sonnet-solo"})
                gateway.assert_not_called()

    def test_report_excludes_incomplete_and_strips_private_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = next(iter(d.tasks()))
            rows = []
            for arm in d.ARMS:
                rows.append(
                    {
                        "task": name,
                        "series": 1,
                        "arm": arm,
                        "passed": True,
                        "seconds": 2,
                        "usd": 1,
                        "reader_check": "restricted-tools-v1",
                        "usd_by_model": {d.HAIKU: 1},
                        "requests_by_model": {d.HAIKU: 2},
                        "tokens_by_model": {d.HAIKU: {"input_tokens": 10}},
                        "child_requests": 2,
                        "delegations": 1,
                        "reader_delegations": 1,
                        "session": "private",
                    }
                )
            rows.append({**rows[0], "series": 2})
            (root / "runs.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            report = d.report(root)
            self.assertEqual(report["paired_cells"], 1)
            self.assertEqual(report["reader_read_only"], "Bash writes and test side effects not verified")
            self.assertEqual(report["excluded_cells"], [{"task": name, "series": 2}])
            self.assertEqual(report["arms"]["opus"]["requests_by_model"][d.HAIKU], 2)
            self.assertNotIn("private", json.dumps(report))
            (root / "runs.jsonl").write_text(json.dumps({**rows[0], "reader_check": None}) + "\n")
            with self.assertRaisesRegex(ValueError, "Unverified reader trial"):
                d.report(root)
            (root / "runs.jsonl").write_text(json.dumps({"passed": None}) + "\n")
            self.assertEqual(d.report(root)["paired_cells"], 0)


if __name__ == "__main__":
    unittest.main()
