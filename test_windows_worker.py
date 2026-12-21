"""Windows worker and packaging regressions; mocks are not native evidence."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


class WindowsContractTest(unittest.TestCase):
    def test_process_lifetime_owner_job_exists_before_any_child(self):
        import ast
        import desktop_windows

        self.assertTrue(hasattr(desktop_windows, "ensure_owner_job"))
        tree = ast.parse((ROOT / "desktop_windows.py").read_text())
        spawn = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "spawn"
        )
        self.assertEqual(ast.unparse(spawn.body[0]), "ensure_owner_job()")

    def test_windows_freeze_collects_runtime_dlls_and_uses_native_lock(self):
        build = (ROOT / "desktop/scripts/build_sidecar.py").read_text()
        self.assertIn("s1d1-windows-requirements.lock", build)
        import ast

        collections = [
            ast.literal_eval(node)
            for node in ast.walk(ast.parse(build))
            if isinstance(node, ast.List)
            and node.elts
            and isinstance(node.elts[0], ast.Constant)
            and node.elts[0].value == "--collect-all"
        ]
        self.assertEqual(
            collections,
            [
                [
                    "--collect-all",
                    "onnxruntime",
                    "--collect-all",
                    "tokenizers",
                    "--collect-all",
                    "numpy",
                ]
            ],
        )
        lock = (ROOT / "desktop/s1d1-windows-requirements.lock").read_text()
        for requirement in (
            "numpy==2.5.4",
            "onnxruntime==1.31.1",
            "tokenizers==0.23.3",
            "colorama==0.4.6",
        ):
            self.assertIn(requirement, lock)

    def test_workflow_selects_windows_without_losing_default_targets_or_quota(self):
        workflow = (ROOT / ".github/workflows/desktop-build.yml").read_text()
        self.assertIn("target_filter:", workflow)
        self.assertIn("inputs.existing_quota_confirmed", workflow)
        self.assertIn("inputs.target_filter == 'windows'", workflow)
        for target in (
            "x86_64-unknown-linux-gnu",
            "x86_64-pc-windows-msvc",
        ):
            self.assertIn(target, workflow)
        self.assertIn("ci/windows_replay.py", workflow)


@unittest.skipUnless(os.name == "nt", "real Windows Job Object execution required")
class WindowsJobTest(unittest.TestCase):
    def test_parent_crash_between_creation_and_nested_assignment_reaps_child(self):
        import ctypes
        import time

        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "child.pid"
            code = (
                "import os,sys;from pathlib import Path;"
                f"sys.path.insert(0,{str(ROOT)!r});"
                "from desktop_windows import Job,spawn,ensure_owner_job;ensure_owner_job();"
                "Job.assign=lambda self,p:(Path(sys.argv[1]).write_text(str(p.pid)),os._exit(31));"
                "spawn([sys.executable,'-I','-c','import time;time.sleep(60)'])"
            )
            parent = subprocess.run(
                [sys.executable, "-I", "-c", code, str(marker)], timeout=15
            )
            self.assertEqual(parent.returncode, 31)
            pid = int(marker.read_text())
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x1000, False, pid)
            if handle:
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        exit_code = ctypes.c_ulong()
                        self.assertTrue(
                            kernel.GetExitCodeProcess(
                                ctypes.c_void_p(handle), ctypes.byref(exit_code)
                            )
                        )
                        if exit_code.value != 259:
                            break
                        self.assertLess(
                            time.monotonic(),
                            deadline,
                            "suspended child survived parent crash",
                        )
                        time.sleep(0.01)
                finally:
                    kernel.CloseHandle(ctypes.c_void_p(handle))

    def test_stop_reaps_descendant_even_after_leader_exit(self):
        from desktop_windows import spawn, terminate

        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "child.pid"
            code = (
                "import subprocess,sys; from pathlib import Path; "
                "p=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(60)']); "
                f"Path({str(marker)!r}).write_text(str(p.pid))"
            )
            process = spawn(
                [sys.executable, "-I", "-c", code], stdout=subprocess.DEVNULL
            )
            try:
                process.wait(timeout=10)
                pid = int(marker.read_text())
                terminate(process)
                import ctypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.restype = ctypes.c_void_p
                handle = kernel.OpenProcess(0x1000, False, pid)
                if handle:
                    try:
                        exit_code = ctypes.c_ulong()
                        self.assertTrue(
                            kernel.GetExitCodeProcess(
                                ctypes.c_void_p(handle), ctypes.byref(exit_code)
                            )
                        )
                        self.assertNotEqual(exit_code.value, 259, "orphaned descendant")
                    finally:
                        kernel.CloseHandle(ctypes.c_void_p(handle))
            finally:
                terminate(process)

    def test_failed_assignment_never_resumes_child(self):
        from desktop_windows import spawn, ensure_owner_job

        ensure_owner_job()

        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "must-not-exist"
            with patch(
                "desktop_windows.Job.assign",
                side_effect=OSError("synthetic assignment failure"),
            ):
                with self.assertRaises(OSError):
                    spawn(
                        [
                            sys.executable,
                            "-I",
                            "-c",
                            f"from pathlib import Path;Path({str(marker)!r}).touch()",
                        ]
                    )
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
