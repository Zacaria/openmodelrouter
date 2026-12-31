import unittest

from tools.savings import publish


class ReceiptUsageTest(unittest.TestCase):
    def test_usage_and_cache_are_disjoint_and_priced(self):
        rows = publish.receipt_usage(
            [
                {
                    "request_id": "a",
                    "route": "x",
                    "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 80}, "output_tokens": 10},
                }
            ],
            {"x": {"upstream": "gpt-6.1-sol"}},
        )
        self.assertEqual(rows[0]["input_tokens"], 20)
        self.assertEqual(rows[0]["cache_read_tokens"], 80)
        self.assertIsNone(rows[0]["cache_write_tokens"])
        self.assertAlmostEqual(rows[0]["usd"], 0.000148)

    def test_langfuse_cost_wins_over_fallback(self):
        import omr_langfuse

        receipt = {"request_id": "a", "route": "x", "usage": {"input_tokens": 100, "output_tokens": 10}}
        gen = {omr_langfuse._hex("a", 16): {"totalCost": 0.75}}
        rows = publish.receipt_usage([receipt], {"x": {"upstream": "gpt-6.1-sol"}}, gen)
        self.assertEqual(rows[0]["usd"], 0.75)

    def test_failed_and_missing_usage(self):
        rows = publish.receipt_usage(
            [{"request_id": "a", "route": "x", "status": "failed"}], {"x": {"upstream": "gpt-6.1-sol"}}
        )
        self.assertIsNone(rows[0]["model"])
        self.assertEqual(rows[0]["requests_without_usage"], 1)


class ShapeTest(unittest.TestCase):
    def test_tbench_report_with_no_requests(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            job = runs / "jobs" / "sol-1" / "one"
            job.mkdir(parents=True)
            (job / "result.json").write_text(
                json.dumps(
                    {
                        "task_name": "example",
                        "started_at": "2026-01-01T00:00:00Z",
                        "finished_at": "2026-01-01T00:00:01Z",
                        "verifier_result": {"rewards": {"reward": 1}},
                    }
                )
            )
            state = runs / "sol-1"
            state.mkdir()
            (state / "config.json").write_text('{"connections": []}')
            (state / "receipts.jsonl").write_text("")
            report = {
                "arms": {
                    "sol": {
                        "series": [
                            {
                                "series": 1,
                                "tasks": [
                                    {
                                        "task": "example",
                                        "solved": True,
                                        "exception": None,
                                        "agent_seconds": None,
                                        "requests": 0,
                                        "usd": 0.0,
                                        "unpriced_requests": 0,
                                    }
                                ],
                            }
                        ]
                    }
                }
            }
            rows = publish.tbench(report, runs)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "sol/example/1")
            self.assertEqual(rows[0]["models"], [])
            self.assertTrue(rows[0]["solved"])


if __name__ == "__main__":
    unittest.main()
