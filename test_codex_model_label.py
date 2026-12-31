import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "integrations" / "codex-model-label" / "omr_model_label.py"
HOOKS = SCRIPT.with_name("hooks.json")
SESSION = "01234567-89ab-cdef-0123-456789abcdef"
HASH = hashlib.sha256(SESSION.encode()).hexdigest()[:16]


class ModelLabelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.receipts = self.home / "receipts.jsonl"
        self.state = self.home / "omr-model-label.json"
        self.env = dict(os.environ, CODEX_HOME=str(self.home))

    def receipt(self, model="gpt-6-luna", effort="high", session=HASH, status="completed"):
        row = {
            "request_id": str(uuid.uuid4()),
            "session": session,
            "status": status,
            "model_requested": model,
            "effort_transmitted": effort,
        }
        with self.receipts.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        return row

    def run_hook(self, payload=None, path=True):
        if payload is None:
            payload = json.dumps({"session_id": SESSION, "model": "omr/economy"}).encode()
        cmd = [sys.executable, str(SCRIPT)]
        if path:
            cmd.append(str(self.receipts))
        result = subprocess.run(cmd, input=payload, capture_output=True, env=self.env, timeout=4, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertEqual(result.stderr, b"")
        return result.stdout.decode("utf-8")

    def test_first_choice_shown(self):
        self.receipt()
        self.assertEqual(json.loads(self.run_hook()), {"systemMessage": "gpt-6-luna · high"})

    def test_choice_changes_and_request_is_always_remembered(self):
        first = self.receipt()
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "gpt-6-luna · high")
        same = self.receipt()
        self.assertEqual(self.run_hook(), "")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))[HASH][0], same["request_id"])
        self.assertNotEqual(first["request_id"], same["request_id"])
        self.receipt(model="other-model")
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "other-model · high")
        self.receipt(model="other-model", effort="low")
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "other-model · low")
        self.receipt(model="other-model", effort=None)
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "other-model")

    def test_other_session_and_failed_receipts_ignored(self):
        self.receipt()
        self.receipt(model="wrong-session", session="another")
        self.receipt(model="failed", status="failed")
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "gpt-6-luna · high")

    def test_delayed_atomic_receipt(self):
        self.receipt()
        self.run_hook()

        def publish():
            time.sleep(0.4)
            row = {
                "request_id": str(uuid.uuid4()),
                "session": HASH,
                "status": "completed",
                "model_requested": "new",
                "effort_transmitted": "low",
            }
            tmp = self.home / "replacement"
            tmp.write_bytes(self.receipts.read_bytes() + (json.dumps(row) + "\n").encode())
            os.replace(str(tmp), str(self.receipts))

        thread = threading.Thread(target=publish)
        thread.start()
        try:
            self.assertEqual(json.loads(self.run_hook())["systemMessage"], "new · low")
        finally:
            thread.join()

    def test_no_new_receipt_exits_silently(self):
        self.receipt()
        self.run_hook()
        start = time.monotonic()
        self.assertEqual(self.run_hook(), "")
        self.assertLess(time.monotonic() - start, 3)

    def test_missing_receipts_and_non_omr_are_silent(self):
        start = time.monotonic()
        self.assertEqual(self.run_hook(), "")
        self.assertLess(time.monotonic() - start, 1)
        self.receipt()
        self.assertEqual(self.run_hook(b'{"model":"other"}'), "")

    def test_corrupt_inputs(self):
        self.assertEqual(self.run_hook(b"\xffgarbage"), "")
        self.receipts.write_bytes(b"garbage\n" + HASH.encode() + b"\xff\n")
        self.state.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_hook(), "")
        self.receipt()
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "gpt-6-luna · high")

    def test_tail_and_partial_line(self):
        self.receipts.write_bytes(b"x" * (2 * 1024 * 1024 + 30) + b"\xff\n")
        self.receipt()
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "gpt-6-luna · high")

    def test_state_limit_and_failed_save(self):
        existing = {f"s{i:03d}": ["id", "label"] for i in range(200)}
        self.state.write_text(json.dumps(existing), encoding="utf-8")
        self.receipt()
        self.run_hook()
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(len(state), 200)
        self.assertNotIn("s000", state)
        self.assertIn(HASH, state)
        self.state.unlink()
        self.state.mkdir()
        self.receipt(model="still-visible")
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "still-visible · high")

    def test_default_xdg_receipts_path(self):
        if sys.platform == "darwin" or os.name == "nt":
            self.skipTest("XDG path is used on non-macOS Unix")
        directory = self.home / "data" / "io.havesomecode.omr"
        directory.mkdir(parents=True)
        self.env["XDG_DATA_HOME"] = str(directory.parent)
        self.receipt()
        os.replace(str(self.receipts), str(directory / "receipts.jsonl"))
        self.assertEqual(json.loads(self.run_hook(path=False))["systemMessage"], "gpt-6-luna · high")

    def test_hooks_config(self):
        hooks = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(list(hooks), ["Stop"])
        command = hooks["Stop"][0]["hooks"][0]
        self.assertEqual(command["type"], "command")
        self.assertIn("omr_model_label.py", command["command"])
        self.assertEqual(command["timeout"], 5)

    def test_engine_record_session_hash(self):
        import desktop_engine

        runtime = desktop_engine.Runtime.__new__(desktop_engine.Runtime)
        runtime.lock = threading.RLock()
        runtime.rows = []
        runtime.directory = self.home
        runtime.record(
            {
                "session": SESSION,
                "request_id": str(uuid.uuid4()),
                "status": "completed",
                "model_requested": "engine-model",
                "effort_transmitted": "high",
            }
        )
        row = json.loads(self.receipts.read_text(encoding="utf-8"))
        self.assertEqual(row["session"], HASH)
        self.assertEqual(json.loads(self.run_hook())["systemMessage"], "engine-model · high")
