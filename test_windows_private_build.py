"""Private Windows builds must not silently construct a redistribution kit."""

import ast
from pathlib import Path
import unittest


class WindowsPrivateBuildTest(unittest.TestCase):
    def test_full_source_kit_preparation_remains_non_windows_only(self):
        tree = ast.parse(Path("desktop/scripts/build_sidecar.py").read_text())
        calls = [
            node
            for node in tree.body
            if isinstance(node, ast.If)
            and ast.unparse(node.test) == "os.name != 'nt'"
            and any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "prepare"
                for child in ast.walk(node)
            )
        ]
        self.assertEqual(
            len(calls),
            1,
            "private native testing must not claim a prepared distribution kit",
        )
