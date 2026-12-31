import json
import tempfile
import unittest
from pathlib import Path

from tools.savings import publish_claude as p


class PublishClaudeTests(unittest.TestCase):
    def test_receipt_pricing_is_per_request_and_never_copies_text(self):
        usage = {
            "input_tokens": 100001,
            "output_tokens": 100,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        receipts = [
            {"model_observed": "claude-haiku-5-5", "effort_transmitted": "low", "usage": usage, "prompt": "PRIVATE"}
        ]
        entries = p.receipt_usage(receipts, {})
        self.assertAlmostEqual(entries[0]["usd"], 100001 * 0.50 / 1000000 + 100 * 2.50 / 1000000)
        self.assertNotIn("PRIVATE", json.dumps(entries))

    def test_delegation_assigns_child_role(self):
        row = {
            "arm": "sonnet",
            "task": "public-task",
            "series": 1,
            "passed": True,
            "requests_by_model": {"claude-sonnet-5-6": 1, "claude-haiku-5-5": 2},
            "tokens_by_model": {"claude-sonnet-5-6": {}, "claude-haiku-5-5": {}},
            "usd_by_model": {"claude-sonnet-5-6": 1, "claude-haiku-5-5": 0.1},
            "usd": 1.1,
            "prompt": "PRIVATE",
        }
        with tempfile.TemporaryDirectory() as d:
            Path(d, "runs.jsonl").write_text(json.dumps(row) + "\n")
            out = p.claude_delegation({}, Path(d))
        child = next(m for m in out[0]["models"] if m["model"] == "claude-haiku-5-5")
        self.assertEqual((child["role"], child["effort"]), ("subagent", None))
        self.assertNotIn("PRIVATE", json.dumps(out))

    def test_hermes_cards_splits_provider_costs_and_keeps_discarded(self):
        row = {
            "name": "public-card",
            "arm": "direct",
            "trial": 1,
            "cls": "haiku",
            "started": 0,
            "seconds": 30,
            "success": True,
            "first_pass": False,
            "reprises": 1,
            "attempts": [{"seconds": 10, "exit": 0, "answer": "PRIVATE"}, {"seconds": 20, "exit": 0}],
            "usage": {
                "claude_usd": 1.0,
                "codex_usd": 0.5,
                "output_tokens": 7,
                "calls": {"claude-haiku-5-5[1m]": 2, "gpt-6.1-terra": 3},
            },
        }
        with tempfile.TemporaryDirectory() as d:
            for folder in ("results", "discarded"):
                Path(d, folder).mkdir()
                Path(d, folder, "public-card-direct-1.json").write_text(json.dumps(row))
            kept, dropped = p.hermes_cards({}, d)
        self.assertEqual(
            [(m["role"], m["model"], m["usd"], m["input_tokens"]) for m in kept["models"]],
            [("agent", "claude-haiku-5-5", 1.0, None), ("subagent", "gpt-6.1-terra", 0.5, None)],
        )
        self.assertEqual((kept["requests"], kept["usd"], kept["excluded"]), (5, 1.5, None))
        self.assertEqual((dropped["id"], bool(dropped["excluded"])), ("direct/public-card/1/2", True))
        self.assertNotIn("PRIVATE", json.dumps([kept, dropped]))

    def test_sdd_joins_receipts_by_session_without_writing_it(self):
        receipt = {
            "session": "SESSIONHASH",
            "model_observed": "claude-haiku-5-5",
            "effort_transmitted": "medium",
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        run = {
            "rep": 1,
            "case": "toy",
            "arm": "haiku",
            "tests": {"passed": 7, "total": 8},
            "seconds": 2,
            "po_questions": 3,
            "error": None,
            "sessions": ["SESSIONHASH"],
        }
        with tempfile.TemporaryDirectory() as d:
            Path(d, "state").mkdir()
            Path(d, "state/receipts.jsonl").write_text(json.dumps(receipt) + "\n")
            Path(d, "runs.jsonl").write_text(json.dumps(run) + "\n")
            Path(d, "infra.jsonl").write_text(
                json.dumps({"rep": 1, "case": "toy", "arm": "haiku", "error": "PRIVATE"}) + "\n"
            )
            done, infra = p.sdd({}, d)
        self.assertEqual((done["solved"], done["requests"], done["models"][0]["input_tokens"]), (False, 1, 10))
        self.assertEqual(
            (infra["id"], infra["solved"], infra["usd"], bool(infra["excluded"])), ("haiku/toy/1/2", None, None, True)
        )
        self.assertNotIn("SESSIONHASH", json.dumps([done, infra]))
        self.assertNotIn("PRIVATE", json.dumps([done, infra]))


if __name__ == "__main__":
    unittest.main()
