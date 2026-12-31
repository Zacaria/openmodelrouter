import unittest
from pathlib import Path

from tools.savings import hermes_cards as h

CASE = {
    "name": "a",
    "repo": "r",
    "commit": "c",
    "cls": "sonnet",
    "tests": ["tests/test_secret.py"],
    "cmd": "python -m pytest tests/test_x.py",
    "title": "T",
    "body": "B",
}


def row(name, arm, trial, ok, first=None, usd=1.0):
    return {
        "name": name,
        "arm": arm,
        "trial": trial,
        "cls": "sonnet",
        "first_pass": ok if first is None else first,
        "success": ok,
        "reprises": int(first is False),
        "seconds": 60,
        "usage": {"claude_usd": usd, "codex_usd": 0.0, "calls": {"m": 2}},
    }


class HermesCards(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(
            h.parse("x pytest", "PASSED t.py::A::b\nFAILED t.py::A::c - AssertionError: 1\nERROR t.py::d[1-a b] - x\n"),
            {"t.py::A::b": True, "t.py::A::c": False, "t.py::d[1-a b]": False},
        )
        self.assertEqual(
            h.parse("node --test", "ok 1 - one\n    not ok 1 - inner\nnot ok 2 - two # time\n"),
            {"one": True, "two": False},
        )
        self.assertEqual(h.parse("cargo test", "test a ... ok\ntest b ... FAILED\n"), {"a": True, "b": False})

    def test_absent_or_regressed_test_fails_the_run(self):
        valid = {"must_pass": ["new"], "keep": ["old"]}
        self.assertEqual(h.judge(valid, {"new": True, "old": True, "other": False}), [])
        self.assertEqual(h.judge(valid, {"old": False}), ["new", "old"])

    def test_stops(self):
        start, q = {"credits": 500}, {"claude_pct": 10, "credits": 450}
        self.assertIsNone(h.stop_reason(q, start, 90, 100))
        self.assertIn("Claude", h.stop_reason({**q, "claude_pct": 90}, start, 90, 100))
        self.assertIn("credits", h.stop_reason({**q, "credits": 400}, start, 90, 100))
        self.assertIsNotNone(h.stop_reason({**q, "claude_pct": None}, start, 90, 100))

    def test_only_paired_trials_are_compared(self):
        out = h.aggregate(
            [row("a", "direct", 1, True), row("a", "omr", 1, True, first=False), row("b", "omr", 1, False)]
        )
        self.assertEqual(
            (
                out["arms"]["omr"]["runs"],
                out["arms"]["omr"]["success"],
                out["arms"]["omr"]["first_pass"],
                out["unpaired_runs"],
            ),
            (1, 1, 0, 1),
        )

    def test_prompt_never_names_the_hidden_tests(self):
        self.assertNotIn("test_secret", h.prompt(CASE))

    def test_sandbox_hides_the_solution_and_credentials(self):
        argv = h.sandbox(Path("/r"), Path("/r/home"), Path("/r/w"), Path("/r/t"), Path("/r/s"))
        rw = [argv[i + 1] for i, x in enumerate(argv) if x == "--bind"]
        self.assertFalse([p for p in rw if p.startswith(str(h.H / "repos")) or p == str(h.HERMES)])
        masked = [argv[i + 1] for i, x in enumerate(argv) if x == "--tmpfs"]
        self.assertTrue({"/srv", "/tmp", "/run"} <= set(masked))
        self.assertIn("--clearenv", argv)


if __name__ == "__main__":
    unittest.main()
