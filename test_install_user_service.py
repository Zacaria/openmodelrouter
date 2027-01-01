"""Test the user-service installer in a temporary HOME, without systemd."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


@unittest.skipUnless(sys.platform.startswith("linux"), "systemd user installation is Linux-only")
class UserServiceInstallTests(unittest.TestCase):
    def test_langfuse_exporter_and_prices_installed_without_enabling_export(self):
        with tempfile.TemporaryDirectory(prefix="omr installer ") as directory:
            home = Path(directory)
            bin_dir = home / "bin"
            bin_dir.mkdir()
            systemctl = bin_dir / "systemctl"
            systemctl.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/systemctl.log"\n', encoding="utf-8")
            systemctl.chmod(0o700)
            env = {"HOME": str(home), "PATH": str(bin_dir) + os.pathsep + os.defpath}

            data = home / ".local/share/omr"
            data.mkdir(parents=True)
            config = data / "hermes.json"
            config.write_text('{"operator_config": true}', encoding="utf-8")

            subprocess.run(
                ["sh", str(ROOT / "deploy/install-user-service.sh"), "install"],
                env=env,
                check=True,
                capture_output=True,
            )

            for name in ("omr.py", "omr_langfuse.py", "langfuse-prices.json"):
                self.assertTrue((data / name).is_file(), f"{name} is missing from installed data")
                self.assertEqual((data / name).read_bytes(), (ROOT / name).read_bytes(), name)
            self.assertEqual(config.read_text(encoding="utf-8"), '{"operator_config": true}')
            self.assertEqual(
                (home / "systemctl.log").read_text(encoding="utf-8").splitlines(),
                ["--user daemon-reload", "--user enable --now omr.service"],
            )

            # Starting the installed exporter, not the copy in the checkout,
            # verifies it is a usable standalone script. Help never needs credentials.
            result = subprocess.run(
                [sys.executable, "-B", str(data / "omr_langfuse.py"), "export", "--help"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("--receipts", result.stdout)


if __name__ == "__main__":
    unittest.main()
