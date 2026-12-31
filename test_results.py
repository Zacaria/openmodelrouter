import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools import results


class ResultsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "results" / "bench" / "2026-01-01__sample"
        self.folder.mkdir(parents=True)
        (self.root / "results" / "README.md").write_text("[sample](bench/2026-01-01__sample/)")
        (self.root / "doc.md").write_text("| 1 | **0,38 $** |")
        self.campaign = {
            "schema": 1,
            "benchmark": "bench",
            "campaign": "sample",
            "date": "2026-01-01",
            "title": "Sample",
            "question": "Why?",
            "verdict": "Yes.",
            "method": "Test.",
            "limits": [],
            "missing": [],
            "task_set": {"count": 1, "source": "test", "selection": "all"},
            "arms": {"a": "Control", "b": "Other"},
            "versions": {},
            "prices_usd_per_million": {},
            "cost_source": "Test.",
            "quota": None,
            "details_fields": {"kind": "Type"},
            "published": [
                {
                    "doc": "doc.md",
                    "text": "| 1 | **0,38 $** |",
                    "where": {"arm": "a"},
                    "values": {"solved": "1", "usd": "0.38"},
                }
            ],
        }
        self.row = results.trial(
            id="a/task/1",
            task="task",
            client="codex",
            arm="a",
            series=1,
            solved=True,
            duration_s=60,
            requests=1,
            usd=0.38,
            models=[results.usage(model="test", requests=1, usd=0.38, requests_without_usage=0)],
            details={"kind": "easy"},
        )
        self.save()

    def save(self, rows=None):
        (self.folder / "campaign.json").write_text(json.dumps(self.campaign), encoding="utf-8")
        results.write_trials(self.folder, [self.row] if rows is None else rows)

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return results.check(self.root)

    def test_valid(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(results.measure([self.row], "minutes"), 1)

    def test_wrong_total_and_gap(self):
        self.campaign["published"][0]["values"]["usd"] = "0.39"
        (self.root / "doc.md").write_text("| 1 | **0,39 $** |")
        self.campaign["published"][0]["text"] = "| 1 | **0,39 $** |"
        self.save()
        self.assertTrue(any("usd published" in e for e in self.check()))
        self.campaign["published"][0]["gap"] = {"usd": {"computed": "0.38", "why": "Rounding source differs"}}
        self.save()
        self.assertEqual(self.check(), [])
        self.campaign["published"][0]["values"]["usd"] = "0.38"
        (self.root / "doc.md").write_text("| 1 | **0,38 $** |")
        self.campaign["published"][0]["text"] = "| 1 | **0,38 $** |"
        self.save()
        self.assertTrue(any("stale gap" in e for e in self.check()))

    def test_replays_and_first_view(self):
        replay = dict(self.row, id="a/task/1/2", replays=self.row["id"], solved=False)
        excluded = dict(self.row, id="a/task/1/3", replays=replay["id"], excluded="discarded")
        self.assertEqual(results.counted([self.row, replay, excluded]), [replay])
        self.assertEqual(results.counted([self.row, replay, excluded], "first"), [self.row])
        self.save([self.row, replay, excluded])
        self.assertEqual(results.validate(self.folder), [])
        replay["replays"] = "missing"
        self.save([self.row, replay])
        self.assertTrue(any("missing trial" in e for e in results.validate(self.folder)))

    def test_null_is_not_zero(self):
        self.row["usd"] = None
        self.row["models"][0]["usd"] = None
        self.save()
        self.assertIsNone(results.measure([self.row], "usd"))
        self.assertTrue(any("usd published" in e for e in self.check()))
        self.campaign["published"][0]["gap"] = {"usd": {"computed": "null", "why": "Unknown"}}
        self.save()
        self.assertEqual(self.check(), [])

    def test_privacy_and_missing_link(self):
        (self.root / "results" / "README.md").write_text("/home/private")
        errors = self.check()
        self.assertTrue(any("private material" in e for e in errors))
        self.assertTrue(any("missing README link" in e for e in errors))

    def test_wrong_model_total(self):
        self.row["models"][0]["usd"] = 1
        self.save()
        self.assertTrue(any("usd mismatch" in e for e in results.validate(self.folder)))

    def test_compare(self):
        other = dict(self.row, id="b/task/1", arm="b", solved=False)
        self.save([self.row, other])
        data = results.compare(self.folder, "a", "b")
        self.assertEqual(data["pairs"], 1)
        self.assertEqual(data["arms"]["a"]["solved_only"], ["task/1"])
        self.assertIsNone(data["arms"]["b"]["tokens"]["input_tokens"])

    def test_aggregate_and_formatting(self):
        (self.folder / "trials.jsonl").unlink()
        self.campaign["aggregates"] = {"total": {"count": 1142}}
        self.campaign["published"] = [{"doc": "doc.md", "text": "**1 142**", "values": {"total.count": "1142"}}]
        (self.root / "doc.md").write_text("**1 142**")
        (self.folder / "campaign.json").write_text(json.dumps(self.campaign))
        self.assertEqual(self.check(), [])

    def test_boolean_and_model_requests(self):
        self.row["requests"] = True
        self.save()
        self.assertTrue(any("invalid requests" in e for e in results.validate(self.folder)))
        self.row["requests"] = 2
        self.save()
        self.assertTrue(any("requests mismatch" in e for e in results.validate(self.folder)))

    def test_real_dataset(self):
        if not (results.ROOT / "results").exists():
            self.skipTest("results/ not present yet")
        self.assertEqual(results.check(), [])


if __name__ == "__main__":
    unittest.main()
