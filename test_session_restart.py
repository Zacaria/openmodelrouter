import hashlib
import json
import stat
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "tools" / "savings"))
import run as savings

from desktop_engine import Runtime


class ManagedStub:
    def __init__(self, root):
        self.score_cuts = (0.2, 0.625)
        self.directory = root / "managed-test"
        self.directory.mkdir(exist_ok=True)
        (self.directory / "model_int8.onnx").touch()

    def snapshot(self):
        return {"status": "ready"}

    def command(self, request):
        pass


class SessionRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.stack = patch("desktop_managed.ManagedModel", ManagedStub)
        self.stack.start()
        self.addCleanup(self.stack.stop)
        secret = patch.object(Runtime, "connection_secret", return_value="test-token")
        secret.start()
        self.addCleanup(secret.stop)
        credentials = patch.object(savings, "headless_codex")
        credentials.start()
        self.addCleanup(credentials.stop)

    def start(self, ladder=None):
        runtime, server, _ = savings.start("ladder", self.state, None, None, key="k" * 48, ladder=ladder)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return runtime

    def select(self, runtime, session, quality=2, continuation=False):
        runtime.classifier = unittest.mock.Mock(
            return_value={"required_quality": quality, "reason": "task_requirement"}
        )
        messages = [{"role": "user", "content": "task"}]
        if continuation:
            messages += [
                {"role": "assistant", "tool_calls": [{"id": "a"}]},
                {"role": "tool", "tool_call_id": "a", "content": "result"},
            ]
        row = {}
        model_id, route = runtime.select(
            {"model": "omr/economy", "messages": messages, "tools": [{"type": "function"}]},
            "chat",
            session,
            row,
            None,
            0,
        )
        return model_id, route, row

    def test_restart_continues_same_route(self):
        session = str(uuid.uuid4())
        first = self.start()
        model_id, route, _ = self.select(first, session)
        second = self.start()
        self.assertEqual(first.config["connections"], second.config["connections"])
        next_id, next_route, row = self.select(second, session, continuation=True)
        self.assertEqual((model_id, route["model"]), (next_id, next_route["model"]))
        self.assertEqual(row["reason"], "tool_continuity")
        second.classifier.assert_not_called()
        saved = self.state / "sessions.json"
        self.assertNotIn(session, saved.read_text())
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)

    def test_changed_route_refuses_but_other_level_survives(self):
        first = self.start()
        changed, unchanged = str(uuid.uuid4()), str(uuid.uuid4())
        self.select(first, changed, quality=2)
        other_id, other_route, _ = self.select(first, unchanged, quality=3)
        ladder = list(savings.LADDER)
        ladder[1] = ("replacement", 2, "medium", 1.0, 5.0)
        second = self.start(ladder)
        with self.assertRaisesRegex(ValueError, "^continuity_route_unavailable$"):
            self.select(second, changed, continuation=True)
        model_id, route, row = self.select(second, unchanged, continuation=True)
        self.assertEqual((model_id, route["model"], row["reason"]), (other_id, other_route["model"], "tool_continuity"))
        second.classifier.assert_not_called()

    def test_write_throttle_and_failed_write(self):
        runtime = self.start()
        session = str(uuid.uuid4())
        with patch("desktop_engine.atomic_json_bytes", wraps=__import__("desktop_engine").atomic_json_bytes) as write:
            self.select(runtime, session)
            self.select(runtime, session, continuation=True)
            self.assertEqual(write.call_count, 1)
            key = (hashlib.sha256(session.encode()).hexdigest(), "economy")
            runtime.sessions[key]["at"] -= 3601
            self.select(runtime, session, continuation=True)
            self.assertEqual(write.call_count, 2)
        with patch("desktop_engine.atomic_json_bytes", side_effect=OSError("disk error")):
            self.select(runtime, str(uuid.uuid4()))

    def test_model_identity_ignores_price(self):
        original = savings.subscription_model("model", 2, "low", 1, 2)["id"]
        self.assertEqual(original, savings.subscription_model("model", 2, "low", 9, 8)["id"])
        for model, level, effort in [("other", 2, "low"), ("model", 3, "low"), ("model", 2, "high")]:
            self.assertNotEqual(original, savings.subscription_model(model, level, effort, 1, 2)["id"])
        self.assertEqual(str(uuid.UUID(original)), original)

    def test_corrupt_expired_and_excess_sessions(self):
        path = self.state / "sessions.json"
        path.write_text("{bad")
        self.assertEqual(Runtime(self.state, "k" * 48).sessions, {})
        now = time.time()
        records = []
        for i in range(1100):
            records.append(
                {
                    "session": hashlib.sha256(str(i).encode()).hexdigest(),
                    "profile": "economy",
                    "route": ["c", "url", "http", "m", "upstream", None, "chat"],
                    "effort": None,
                    "level": 2,
                    "at": now - i,
                }
            )
        records.append({**records[0], "session": hashlib.sha256(b"old").hexdigest(), "at": now - 8 * 86400})
        path.write_text(json.dumps(records))
        sessions = Runtime(self.state, "k" * 48).sessions
        self.assertEqual(len(sessions), 1024)
        self.assertNotIn((hashlib.sha256(b"old").hexdigest(), "economy"), sessions)
        self.assertIn((hashlib.sha256(b"0").hexdigest(), "economy"), sessions)
        self.assertNotIn((hashlib.sha256(b"1099").hexdigest(), "economy"), sessions)
        self.assertIsInstance(next(iter(sessions.values()))["route"], tuple)


if __name__ == "__main__":
    unittest.main()
