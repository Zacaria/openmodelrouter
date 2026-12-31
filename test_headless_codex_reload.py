"""Headless engines (tools/savings/run.py, tools/hermes_omr.py) reload ~/.codex/auth.json when the copied JWT expires."""

import base64
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "tools" / "savings"))


def jwt(exp):
    claims = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


class HeadlessCodexReload(unittest.TestCase):
    def test_expired_token_in_memory_reloads_auth_json_without_waiting(self):
        import run as savings

        from desktop_engine import Runtime, default_config
        from test_desktop import connection

        config = default_config()
        c = connection()
        c.update(url="https://chatgpt.com/backend-api/codex", transport="pi-ai", subscription="codex")
        config["connections"] = [c]
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as state:
            auth = Path(home, ".codex", "auth.json")
            auth.parent.mkdir()
            fresh = jwt(int(time.time()) + 3600)
            auth.write_text(json.dumps({"tokens": {"access_token": fresh, "account_id": "acct"}}))
            runtime = Runtime(Path(state), "k" * 48)
            runtime.save_config(config, 0)
            with patch.dict(os.environ, HOME=home):
                savings.headless_codex(runtime, c["id"])
            expired = json.loads(runtime.secrets[c["id"]])
            runtime.secrets[c["id"]] = json.dumps({**expired, "access": jwt(1), "expires": 1000})
            direct = f"direct/{c['id']}/{c['models'][0]['id']}"
            with patch.dict(os.environ, HOME=home):
                started = time.monotonic()
                _, route = runtime.select(
                    {"model": direct, "messages": [{"role": "user", "content": "hello"}]},
                    "chat",
                    None,
                    {},
                    None,
                    time.monotonic() + 60,
                    refresh=True,
                )
            self.assertLess(time.monotonic() - started, 1)
            self.assertEqual(route["_secret"], fresh)
            self.assertEqual(json.loads(runtime.secrets[c["id"]])["refresh"], "not-used-in-this-run")

            # auth.json itself expired: fail at once instead of waiting 30 s for a Desktop refresh.
            auth.write_text(json.dumps({"tokens": {"access_token": jwt(1), "account_id": "acct"}}))
            runtime.secrets[c["id"]] = json.dumps({**expired, "access": jwt(1), "expires": 1000})
            with patch.dict(os.environ, HOME=home):
                started = time.monotonic()
                with self.assertRaisesRegex(ValueError, "subscription_expired"):
                    runtime.select(
                        {"model": direct, "messages": [{"role": "user", "content": "hello"}]},
                        "chat",
                        None,
                        {},
                        None,
                        time.monotonic() + 60,
                        refresh=True,
                    )
            self.assertLess(time.monotonic() - started, 1)


if __name__ == "__main__":
    unittest.main()
