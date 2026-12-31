"""Offline checks for the Hermes mirror benchmark."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

BENCH = Path(__file__).resolve().parent / "bench" / "hermes-mirror"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestDrive(unittest.TestCase):
    def test_redacts_all_nonempty_values(self):
        with patch.dict(os.environ, {"HERMES_HOME": "unused"}):
            drive = load("mirror_drive", BENCH / "drive.py")
        self.assertEqual(drive.redact("alpha beta gamma", ["alpha", "beta", ""]), "*** *** gamma")

    def test_runs_and_resumes_with_redacted_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(os.environ, {"HERMES_HOME": str(root / "hermes"), "HOME": str(root / "home")}):
                drive = load("mirror_drive_main", BENCH / "drive.py")
                drive.OUT = root / "out"
                commands = []

                def fake_chat(argv, cwd, timeout, env=None):
                    commands.append((argv, timeout))
                    with (drive.OUT / "calls.jsonl").open("a") as out:
                        out.write(json.dumps({"session_id": "session"}) + "\n")
                    return (
                        0,
                        json.dumps({"type": "result", "session_id": "session", "text": "ok alpha beta"}) + "\n",
                        "alpha beta",
                    )

                job = {
                    "token": "alpha",
                    "env": {"EXTRA": "beta"},
                    "checks": "",
                    "conversation": {
                        "turns": [
                            {"kind": "simple", "ask": "question", "expect": ["ok"]},
                            {"kind": "simple", "ask": "question", "expect": ["ok"]},
                        ]
                    },
                }
                with (
                    patch.object(drive.sys, "stdin", io.StringIO(json.dumps(job))),
                    patch.object(drive.shutil, "copytree"),
                    patch.object(drive.subprocess, "run") as git,
                    patch.object(drive, "run", side_effect=fake_chat),
                ):
                    git.return_value.stdout = ""
                    drive.main()
                rows = [json.loads(line) for line in (drive.OUT / "turns.jsonl").read_text().splitlines()]
                self.assertEqual(len(rows), 2)
                self.assertEqual([len(row["calls"]) for row in rows], [1, 1])
                self.assertEqual(commands[0][1], 600)
                self.assertEqual(commands[1][0][-2:], ["--resume", "session"])
                for name in ("01-events.jsonl", "01-stderr.txt"):
                    text = (drive.OUT / name).read_text()
                    self.assertNotIn("alpha", text)
                    self.assertNotIn("beta", text)

    def test_named_repo_is_copied_from_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(os.environ, {"HERMES_HOME": str(root / "hermes"), "HOME": str(root / "home")}):
                drive = load("mirror_drive_named", BENCH / "drive.py")
                drive.OUT = root / "out"
                job = {"token": "token", "checks": "", "conversation": {"repo": "tornado", "turns": []}}
                with (
                    patch.object(drive.sys, "stdin", io.StringIO(json.dumps(job))),
                    patch.object(drive.shutil, "copytree") as copy,
                    patch.object(drive.subprocess, "run") as git,
                ):
                    git.return_value.stdout = ""
                    drive.main()
                copy.assert_any_call("/opt/repos/tornado", drive.HOME / "workspace" / "tornado")

    def test_waits_for_a_late_usage_record(self):
        with patch.dict(os.environ, {"HERMES_HOME": "unused"}):
            drive = load("mirror_drive_late", BENCH / "drive.py")
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp) / "calls.jsonl"
            calls.write_text("{}\n")
            late = threading.Timer(0.3, lambda: calls.write_text("{}\n{}\n"))
            late.start()
            self.assertEqual(len(drive.usage_lines(calls, 1, wait=5, quiet=0.5)), 2)
            late.join()

    def test_env_rejects_newlines_and_invalid_keys(self):
        with patch.dict(os.environ, {"HERMES_HOME": "unused"}):
            drive = load("mirror_drive", BENCH / "drive.py")
        with self.assertRaises(ValueError):
            drive.env_lines({"BAD KEY": "value"})
        with self.assertRaises(ValueError):
            drive.env_lines({"KEY": "value\nOTHER=bad"})
        self.assertEqual(drive.env_lines({"KEY": "value"}), 'KEY="value"\n')


class TestUsageHook(unittest.TestCase):
    def test_records_allowlisted_fields_to_configured_path(self):
        plugin = load("bench_usage", BENCH / "home/plugins/bench-usage/__init__.py")

        class Context:
            def __init__(self):
                self.hooks = {}

            def register_hook(self, name, hook):
                self.hooks[name] = hook

        context = Context()
        plugin.register(context)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "calls.jsonl"
            with patch.dict(os.environ, {"OMR_BENCH_CALLS": str(output)}):
                context.hooks["post_api_request"](
                    session_id="session",
                    api_duration=1.5,
                    usage={"input_tokens": 3},
                    prompt="private",
                    response="private",
                )
            record = json.loads(output.read_text())
        self.assertEqual(record["api_duration"], 1.5)
        self.assertEqual(record["usage"]["input_tokens"], 3)
        self.assertNotIn("prompt", record)
        self.assertNotIn("response", record)


class TestFixtureAndSpecs(unittest.TestCase):
    def test_conversations_and_dockerfile_hygiene(self):
        convs = json.loads((BENCH / "conversations.json").read_text(encoding="utf-8"))
        self.assertEqual([c["name"] for c in convs], ["tarifs", "routage", "journal", "tornado", "more-itertools"])
        for conv in convs:
            turns = conv["turns"]
            self.assertTrue(10 <= len(turns) <= 15, conv["name"])
            self.assertEqual({t["kind"] for t in turns}, {"simple", "explore", "verbose", "fix"})
            self.assertEqual(sum(bool(t.get("check")) for t in turns), 1)
        dockerfile = (BENCH / "Dockerfile").read_text(encoding="utf-8")
        for forbidden in ("CLAUDE_CODE_OAUTH_TOKEN", "credentials.json", "COPY ", "ADD "):
            self.assertNotIn(forbidden, dockerfile)

    def test_fixture_baseline_passes_and_hidden_checks_fail(self):
        repo = BENCH / "repo"
        base = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(base.returncode, 0, base.stderr)
        env = {**os.environ, "PYTHONPATH": f"{repo}:{BENCH}", "PYTHONDONTWRITEBYTECODE": "1"}
        for suite in ("TestTarifs", "TestRoutage", "TestJournal"):
            res = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", f"checks.{suite}"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0, f"{suite} should fail on unfixed fixture")

    def test_diagnostics_verbose_and_deterministic(self):
        repo = BENCH / "repo"
        expected = {
            "pricing-audit": ("PKG-0142", "PKG-0219", "PKG-0287", "discrepancies=3"),
            "promo-matrix": ("FRAGILE15", "failures=1"),
            "routing-trace": ("SHP-0088", "SHP-0164", "SHP-0241", "violations=3"),
            "hub-load": ("HUB-LYON", "482"),
            "scan-stream": ("TRK-4012", "TRK-4189", "TRK-4255"),
            "manifest-audit": ("batches=48", "errors=19", "CARRIER-NORD"),
        }
        for name, needles in expected.items():
            out = subprocess.check_output(
                [sys.executable, "-B", "-m", "colis.diagnostics", "--dump", name], cwd=repo, text=True
            )
            self.assertGreaterEqual(len(out), 20000, name)
            for needle in needles:
                self.assertIn(needle, out, (name, needle))


if __name__ == "__main__":
    unittest.main()
