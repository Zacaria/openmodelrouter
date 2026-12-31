import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "release_cache", Path(__file__).parent / "tools" / "savings" / "release_cache.py"
)
release_cache = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_cache)


class AllowedPathTest(unittest.TestCase):
    def test_serves_github_release_downloads(self):
        self.assertTrue(
            release_cache.ALLOWED.match("/astral-sh/uv/releases/download/0.9.5/uv-x86_64-unknown-linux-gnu.tar.gz")
        )
        self.assertTrue(
            release_cache.ALLOWED.match(
                "/astral-sh/python-build-standalone/releases/download/20251014/cpython-3.13.9%2B20251014-x86_64.tar.gz"
            )
        )

    def test_refuses_dot_segments_that_would_leave_the_cache(self):
        for path in (
            "/../uv/releases/download/0.9.5/x",
            "/astral-sh/../releases/download/0.9.5/x",
            "/astral-sh/uv/releases/download/../x",
            "/astral-sh/uv/releases/download/0.9.5/..",
            "/./uv/releases/download/0.9.5/x",
            "/astral-sh/uv/releases/download/0.9.5/.",
        ):
            with self.subTest(path=path):
                self.assertIsNone(release_cache.ALLOWED.match(path))


if __name__ == "__main__":
    unittest.main()
