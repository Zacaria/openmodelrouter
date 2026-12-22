import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path


class SidecarEncodingTests(unittest.TestCase):
    def test_accented_names_survive_saves_on_a_windows_code_page(self):
        """The shell writes UTF-8; Windows would otherwise decode it as cp1252."""
        env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
        env["PYTHONIOENCODING"] = "cp1252"
        env["OMR_PRICE_REFRESH"] = "off"
        name = "Codex · abonnement ChatGPT"
        with tempfile.TemporaryDirectory() as directory:
            process = subprocess.Popen(
                [sys.executable, "-B", "desktop_sidecar.py", directory],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                cwd=Path(__file__).parent,
            )

            def send(**request):
                process.stdin.write(
                    json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n"
                )
                process.stdin.flush()
                return json.loads(process.stdout.readline())

            try:
                snapshot = send(command="init", key="x" * 64)["ok"]
                config = snapshot["config"]
                config["connections"] = [
                    {
                        "id": str(uuid.uuid4()),
                        "name": name,
                        "url": "https://chatgpt.com/backend-api/codex",
                        "transport": "pi-ai",
                        "subscription": "codex",
                        "models": [],
                    }
                ]
                for _ in range(8):
                    reply = send(
                        command="save_config",
                        config=config,
                        revision=snapshot["revision"],
                    )
                    self.assertNotIn("error", reply)
                    snapshot = reply["ok"]
                    config = snapshot["config"]
                    self.assertEqual(config["connections"][0]["name"], name)
                send(command="shutdown")
            finally:
                process.stdin.close()
                process.stdout.close()
                process.kill()
                process.wait()


if __name__ == "__main__":
    unittest.main()
