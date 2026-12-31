import importlib.util
import json
import sys
import tempfile
import types
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).parent / "integrations/hermes-omr-decide/dashboard/omr_panel_stats.py"
spec = importlib.util.spec_from_file_location("omr_panel_stats", MODULE)
stats = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stats)
NOW = datetime.fromisoformat("2026-03-30T12:15:00+00:00")


def price(model, usage):
    rate = {"a": 1, "b": 2, "claude-opus-5-6": 4}.get(model)
    return (
        None
        if rate is None
        else rate * (usage["input"] + usage["cache_read"] * 0.1 + usage["cache_write"] * 0.5 + usage["output"] * 2)
    )


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = {s: Path(self.tmp.name) / s for s in ("chat", "engine", "journal")}
        self.write(
            "engine",
            [
                {
                    "request_id": "e1",
                    "ts": "2026-03-29T23:30:00+00:00",
                    "session": "SECRET-SESSION",
                    "model_observed": "a",
                    "effort_transmitted": "high",
                    "profile": "economy",
                    "status": "completed",
                    "decision_ms": 25,
                    "decision_score": 0.4,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 10,
                        "input_tokens_details": {"cached_tokens": 60, "cache_write_tokens": 20},
                        "output_tokens_details": {"reasoning_tokens": 3},
                    },
                },
                {
                    "request_id": "e2",
                    "ts": "2026-03-30T10:00:00+00:00",
                    "model_requested": "b",
                    "status": "completed",
                    "decision_ms": 0,
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
                {"request_id": "e3", "ts": "2026-03-30T11:00:00+00:00", "status": "timeout", "decision_ms": 101},
            ],
        )
        self.write(
            "chat",
            [
                {
                    "request_id": "c1",
                    "kind": "decide",
                    "ts": "2026-03-30T09:00:00+00:00",
                    "model_selected": "a",
                    "effort_selected": "high",
                    "status": "decided",
                    "decision_ms": 50,
                    "classification": {"complexity_score": 0.2},
                    "rule": "score<0.2",
                },
                {
                    "request_id": "c2",
                    "kind": "decide",
                    "ts": "2026-03-30T08:00:00+00:00",
                    "status": "invalid_request",
                    "decision_ms": 0,
                },
            ],
        )
        self.write(
            "journal",
            [
                {
                    "kind": "usage",
                    "ts": "2026-03-30T09:10:00+00:00",
                    "model": "a",
                    "effort": "high",
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_read_tokens": 10,
                    "cache_write_tokens": 0,
                },
                {"kind": "fallback", "ts": "2026-03-30T09:20:00+00:00"},
            ],
        )

    def write(self, source, rows):
        self.paths[source].write_text("".join(json.dumps(r) + "\n" for r in rows))

    def overview(self, q=None):
        return stats.overview(self.paths, q or {}, price, NOW)

    def test_choice_overrides_receipt_without_counting_and_unknown_cache_unpriced(self):
        rows = [json.loads(x) for x in self.paths["journal"].read_text().splitlines()]
        rows += [
            {"kind": "choice", "ts": "2026-03-30T09:00:00+00:00", "request_id": "c1", "model": "b", "effort": "low"},
            {
                "kind": "usage",
                "ts": "2026-03-30T09:05:00+00:00",
                "model": "b",
                "input_tokens": 10,
                "output_tokens": 2,
                "cache_read_tokens": None,
            },
        ]
        self.write("journal", rows)
        result = self.overview({"model": "b"})
        self.assertEqual(result["totals"]["requests"], 2)
        self.assertEqual(result["totals"]["unpriced"], 1)
        decision = next(r for r in stats.decisions(self.paths, {}, price, NOW)["rows"] if r["id"] == "c1")
        self.assertEqual((decision["model"], decision["effort"]), ("b", "low"))
        self.assertEqual(stats._load(self.paths["chat"], "chat")[1][0]["model"], "a")

    def test_totals_and_details(self):
        result = self.overview()
        t = result["totals"]
        self.assertEqual(
            (t["requests"], t["choices"], t["follow_ups"], t["ok"], t["errors"], t["fallbacks"]), (5, 3, 2, 3, 2, 1)
        )
        self.assertEqual(
            t["tokens"], {"input": 40, "cache_read": 70, "cache_write": 20, "output": 17, "reasoning": 3, "total": 147}
        )
        self.assertEqual((t["cost_usd"], t["reference_usd"], t["priced"], t["unpriced"]), (105, 364, 3, 0))
        self.assertEqual((t["saving_usd"], t["saving_ratio"]), (259, 259 / 364))
        self.assertEqual(t["decision_ms"], {"count": 3, "p50": 50, "p95": 101, "max": 101})
        self.assertEqual([x["requests"] for x in result["decision_histogram"]], [1, 1, 0, 1, 0, 0, 0])
        self.assertEqual(
            next(x for x in result["models"] if x["source"] == "engine" and x["model"] == "a")["cache_ratio"], 0.6
        )
        self.assertNotIn("SECRET-SESSION", json.dumps(result))
        self.assertNotIn(self.tmp.name, json.dumps(result))
        self.assertNotIn("SECRET-SESSION", json.dumps(stats.decisions(self.paths, {}, price, NOW)))

    def test_filters_and_journal(self):
        self.assertEqual(self.overview({"source": "engine"})["totals"]["requests"], 3)
        self.assertEqual(self.overview({"source": "chat"})["totals"]["cost_usd"], 21)
        self.assertEqual(self.overview({"model": "a"})["totals"]["fallbacks"], 0)
        self.assertEqual(self.overview({"effort": "unset"})["totals"]["requests"], 3)
        self.assertEqual(self.overview({"mode": "economy"})["totals"]["requests"], 1)
        self.assertEqual(self.overview({"mode": "economy"})["totals"]["fallbacks"], 0)
        self.assertEqual(self.overview({"status": "error"})["totals"]["requests"], 2)
        self.assertEqual(self.overview({"status": "error"})["totals"]["tokens"]["total"], None)
        self.assertEqual(self.overview({"status": "cancelled"})["totals"]["requests"], 0)
        self.assertEqual(self.overview({"model": "unknown"})["totals"]["requests"], 0)
        self.assertEqual(self.overview({"effort": "unknown"})["totals"]["requests"], 0)
        self.assertIn("a", self.overview({"model": "unknown"})["options"]["models"])
        for q in ({"days": "2"}, {"tz": "bad/zone"}, {"source": "x"}, {"mode": "x"}, {"status": "x"}):
            with self.subTest(q=q), self.assertRaises(stats.InvalidFilter):
                self.overview(q)

    def test_nulls_and_missing(self):
        self.paths["journal"].unlink()
        result = self.overview({"model": "unknown"})
        self.assertIsNone(result["totals"]["fallbacks"])
        self.assertIsNone(result["totals"]["cost_usd"])
        self.assertIsNone(result["totals"]["tokens"]["total"])
        self.assertIsNone(result["totals"]["decision_ms"]["p50"])
        self.assertEqual(result["totals"]["requests"], 0)
        self.assertFalse(result["sources"]["chat"]["readable"] is False)
        self.assertTrue(all(b["fallbacks"] is None for b in result["buckets"]))

    def test_paris_and_dst(self):
        result = self.overview({"days": "7", "tz": "Europe/Paris"})
        buckets = result["buckets"]
        march30 = next(b for b in buckets if b["start"].startswith("2026-03-30"))
        self.assertEqual(march30["requests"], 5)
        march29 = next(b for b in buckets if b["start"].startswith("2026-03-29"))
        self.assertTrue(march29["start"].endswith("+01:00"))
        self.assertTrue(march30["start"].endswith("+02:00"))
        self.assertEqual(
            stats.overview(self.paths, {"days": "1", "tz": "Europe/Paris"}, price, NOW)["period"]["unit"], "hour"
        )
        self.assertEqual(len(stats.overview(self.paths, {"days": "1"}, price, NOW)["buckets"]), 24)

    def test_pagination_and_append(self):
        first = stats.decisions(self.paths, {"limit": "2"}, price, NOW)
        with self.paths["engine"].open("a") as f:
            f.write(json.dumps({"request_id": "new", "ts": "2026-03-30T11:30:00+00:00", "status": "completed"}) + "\n")
        second = stats.decisions(self.paths, {"limit": "2", "before": first["next"]}, price, NOW)
        self.assertEqual(second["total"], 6)
        self.assertFalse({x["id"] for x in first["rows"]} & {x["id"] for x in second["rows"]})
        self.assertNotIn("new", [x["id"] for x in second["rows"]])
        for query in ({"before": "not-valid!"}, {"limit": "0"}, {"limit": "201"}, {"limit": "bad"}):
            with self.subTest(query=query), self.assertRaises(stats.InvalidFilter):
                stats.decisions(self.paths, query, price, NOW)

    def test_invalid_lines_cache_invalidation_and_helpers(self):
        with self.paths["engine"].open("a") as f:
            f.write('broken\n[]\n{}\n{"ts":"bad"}\n')
        self.assertEqual(self.overview()["totals"]["requests"], 5)
        self.assertEqual(stats.scores(self.paths, "chat", now=NOW), [0.2])
        self.assertEqual(stats.scores(self.paths, "engine", now=NOW), [0.4])
        self.assertEqual(stats.models_seen(self.paths, "engine"), ["a", "b"])
        self.write("engine", [])
        self.assertEqual(self.overview()["totals"]["requests"], 2)

    def test_unpriced_zero_price_and_duplicate_cursor(self):
        rows = [
            {
                "request_id": "same",
                "ts": "2026-03-30T10:00:00+00:00",
                "model_requested": "unknown",
                "status": "completed",
                "usage": {"input_tokens": 2, "output_tokens": 0},
            }
            for _ in range(3)
        ]
        self.write("engine", rows)
        self.write("chat", [])
        self.write("journal", [])
        result = self.overview()["totals"]
        self.assertEqual((result["priced"], result["unpriced"]), (0, 3))
        self.assertIsNone(result["cost_usd"])
        self.assertEqual(result["reference_usd"], 24)
        self.assertIsNone(result["saving_usd"])
        zero = stats.overview(self.paths, {}, lambda model, usage: 0, NOW)["totals"]
        self.assertEqual(zero["cost_usd"], 0)
        self.assertEqual(zero["saving_usd"], 0)
        self.assertIsNone(zero["saving_ratio"])
        cursor = None
        count = 0
        while True:
            page = stats.decisions(self.paths, {"limit": "1", "before": cursor or ""}, price, NOW)
            count += len(page["rows"])
            cursor = page["next"]
            if not cursor:
                break
        self.assertEqual(count, 3)

    def test_default_price_tiers_and_missing_rates(self):
        fields = {
            k + "_cost_per_million": Decimal(v)
            for k, v in [("input", "1"), ("output", "2"), ("cache_read", ".1"), ("cache_write", ".5")]
        }
        fields.update({k + "_cost_per_million_above": None for k in ("input", "output", "cache_read", "cache_write")})
        fields.update(
            input_cost_per_million_above=Decimal(3),
            source="test",
            request_cost=Decimal(".25"),
            tier_threshold_tokens=100,
        )
        entry = types.SimpleNamespace(**fields)
        calls = []
        module = types.ModuleType("agent.usage_pricing")
        module.get_pricing_entry = lambda name, provider=None: calls.append((name, provider)) or entry
        package = types.ModuleType("agent")
        package.__path__ = []
        with patch.dict(sys.modules, {"agent": package, "agent.usage_pricing": module}):
            stats._prices.clear()
            u = {"input": 80, "cache_read": 20, "cache_write": 1, "output": 10}
            self.assertAlmostEqual(stats._price("claude-test[1m]", u), 0.25 + (240 + 2 + 0.5 + 20) / 1e6)
            self.assertAlmostEqual(stats._price("claude-test", dict(u, cache_write=0)), 0.25 + (80 + 2 + 20) / 1e6)
            self.assertEqual(calls, [("claude-test", "anthropic")])
            entry.output_cost_per_million = None
            self.assertIsNone(stats._price("claude-test", u))
            entry.source = "none"
            self.assertIsNone(stats._price("claude-test", u))


if __name__ == "__main__":
    unittest.main()
