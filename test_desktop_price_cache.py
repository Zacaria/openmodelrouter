"""Offline checks for the automatic price scheduler and overlay."""

import copy
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop_prices as prices
from desktop_engine import Runtime, default_config
from test_desktop import connection


class PriceCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runtime = Runtime(self.tmp.name, "x" * 64)
        self.runtime.prices.pause = 0
        self.config = default_config()
        self.remote = connection("example", price=None)
        self.remote["url"] = "https://example.test/v1"
        self.manual = connection("manual", price=7)
        self.manual["url"] = "https://manual.test/v1"
        self.local = connection("private", price=None)
        self.config["connections"] = [self.remote, self.manual, self.local]
        self.config["baseline"] = self.remote["models"][0]["id"]
        self.runtime.save_config(self.config, 0)
        self.offer = {
            "provider": "Example",
            "name": "Example",
            "input": 2,
            "output": 4,
            "checked_at": "2026-01-01",
            "stale": False,
        }

    def lookup(self, term, context):
        return {"models": [{"id": "vendor/" + term}]}

    def halt(self, cache):
        # stop() does not wait: the thread may still be writing its file.
        cache.stop()
        cache.thread.join(4)
        self.assertFalse(cache.thread.is_alive())

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail("scheduler did not reach expected state")

    def test_round_overlay_baseline_manual_persistence_and_stale(self):
        cache = self.runtime.prices
        before = (
            copy.deepcopy(self.runtime.config),
            self.runtime.revision,
            copy.deepcopy(self.runtime.history),
        )
        with (
            patch.object(prices, "search", side_effect=self.lookup),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            self.assertIsNone(cache.round(sorted(cache.wanted())))
        self.assertEqual(set(cache.entries), {"example", "manual"})
        models = [m for _, _, m in self.runtime.routes()]
        self.assertEqual(
            [(m["input_price"], m["output_price"]) for m in models],
            [(2, 4), (7, 7), (None, None)],
        )
        row = {}
        model = self.remote["models"][0]
        self.runtime.select(
            {"model": f"direct/{self.remote['id']}/{model['id']}"},
            "chat",
            None,
            row,
            None,
            0,
        )
        self.assertEqual(row["prices"], {"input_price": 2, "output_price": 4})
        self.assertEqual(row["baseline"]["input_price"], 2)
        self.assertEqual(
            before, (self.runtime.config, self.runtime.revision, self.runtime.history)
        )
        with (
            patch.object(prices, "search", side_effect=self.lookup),
            patch.object(prices, "offers", side_effect=ValueError("price_pending")),
        ):
            cache.round(["example"])
        self.assertTrue(cache.entries["example"]["stale"])
        self.assertEqual(cache.entries["example"]["input"], 2)
        restarted = Runtime(self.tmp.name, "x" * 64)
        self.assertEqual(restarted.prices.entries, cache.entries)
        self.assertEqual(
            restarted.snapshot()["prices"]["models"][self.local["models"][0]["id"]][
                "status"
            ],
            "local",
        )

    def test_scheduler_debounces_retries_offline_and_force(self):
        cache = self.runtime.prices
        cache.debounce = 0.15
        cache.day = 86400
        calls = []

        def search(term, context):
            calls.append(term)
            if term == "offline":
                raise ValueError("price_unavailable")
            return self.lookup(term, context)

        with (
            patch.object(prices, "search", side_effect=search),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            cache.start()
            self.addCleanup(self.halt, cache)
            self.wait(lambda: len(cache.entries) == 2)
            self.assertNotIn("private", calls)
            calls.clear()
            config = copy.deepcopy(self.runtime.config)
            config["connections"][0]["models"][0]["upstream"] = "half"
            self.runtime.save_config(config, self.runtime.revision)
            time.sleep(0.03)
            config["connections"][0]["models"][0]["upstream"] = "offline"
            self.runtime.save_config(config, self.runtime.revision)
            self.wait(lambda: cache.error == "price_unavailable")
            self.assertNotIn("half", calls)
            self.assertIn("manual", cache.entries)
            config["connections"][0]["models"][0]["upstream"] = "new"
            self.runtime.save_config(config, self.runtime.revision)
            cache.force()
            self.assertTrue(cache.snapshot()["refreshing"])
            self.wait(
                lambda: (
                    "new" in cache.entries
                    and cache.error is None
                    and not cache.refreshing
                )
            )
            self.assertNotIn("example", cache.entries)
            self.assertGreaterEqual(calls.count("manual"), 1)

    def test_fresh_restart_and_corrupt_file(self):
        cache = self.runtime.prices
        with (
            patch.object(prices, "search", side_effect=self.lookup),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            cache.round(sorted(cache.wanted()))
        restarted = Runtime(self.tmp.name, "x" * 64)
        restarted.prices.debounce = 0.05
        with patch.object(prices, "search") as search:
            restarted.prices.start()
            time.sleep(0.25)
            self.halt(restarted.prices)
            search.assert_not_called()
        Path(self.tmp.name, "token-ledger-prices.json").write_text(
            "{bad", encoding="utf-8"
        )
        self.assertEqual(Runtime(self.tmp.name, "x" * 64).prices.entries, {})

    def test_due_age_future_and_new_id(self):
        cache = self.runtime.prices
        now = [1_000_000.0]
        cache.clock = lambda: now[0]
        cache.debounce = 0.05
        cache.tick = 0.02
        calls = []

        def search(term, context):
            calls.append(term)
            return self.lookup(term, context)

        with (
            patch.object(prices, "search", side_effect=search),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            cache.start()
            self.addCleanup(self.halt, cache)
            self.wait(lambda: len(cache.entries) == 2)
            self.wait(lambda: not cache.refreshing)
            calls.clear()
            now[0] += 86399
            time.sleep(0.1)
            self.assertEqual(calls, [])
            now[0] += 1
            self.wait(lambda: len(calls) >= 2)
            self.wait(lambda: not cache.refreshing)
            calls.clear()
            now[0] -= 10
            self.wait(lambda: len(calls) >= 2)
            self.wait(lambda: not cache.refreshing)
            calls.clear()
            config = copy.deepcopy(self.runtime.config)
            config["connections"][0]["models"].append(
                connection("added", price=None)["models"][0]
            )
            self.runtime.save_config(config, self.runtime.revision)
            self.wait(lambda: "added" in calls)
            self.assertNotIn("private", calls)

    def test_stop_does_not_wait_for_network(self):
        cache = self.runtime.prices
        cache.debounce = 0
        arrived = threading.Event()
        release = threading.Event()

        def block(term, context):
            arrived.set()
            release.wait(3)
            raise ValueError("price_unavailable")

        with patch.object(prices, "search", side_effect=block):
            cache.start()
            self.assertTrue(arrived.wait(2))
            started = time.monotonic()
            cache.stop()
            self.assertLess(time.monotonic() - started, 0.1)
            release.set()
            cache.thread.join(2)
            self.assertFalse(cache.thread.is_alive())

    def test_local_ranges_and_subscriptions(self):
        for host in (
            "localhost",
            "a.localhost",
            "a.local",
            "127.2.3.4",
            "0.0.0.0",
            "10.0.0.1",
            "172.16.0.1",
            "172.31.255.255",
            "192.168.3.4",
            "[::1]",
            "169.254.1.2",
            "100.64.0.1",
            "[fd00::1]",
            "[fe80::1]",
            "nas",
            "ollama.lan",
            "box.home.arpa",
            "gpu.internal",
        ):
            self.assertTrue(prices.local({"url": "http://" + host}))
            self.assertFalse(
                prices.local({"url": "http://" + host, "subscription": "codex"})
            )
        for host in ("172.32.0.1", "example.test", "8.8.8.8"):
            self.assertFalse(prices.local({"url": "https://" + host}))

    def test_rate_limited_refresh_resumes_with_remaining_models(self):
        cache = self.runtime.prices
        now = [1_000_000.0]
        cache.clock = lambda: now[0]
        cache.debounce, cache.tick = 0, 0.02
        with (
            patch.object(prices, "search", side_effect=self.lookup),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            cache.round(["example", "manual"])
        calls, limited = [], [True]

        def search(term, context):
            calls.append(term)
            if term == "manual" and limited[0]:
                raise ValueError("price_rate_limited")
            return self.lookup(term, context)

        with (
            patch.object(prices, "search", side_effect=search),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            now[0] += 10
            cache.force()
            cache.start()
            self.addCleanup(self.halt, cache)
            self.wait(
                lambda: cache.error == "price_rate_limited" and not cache.refreshing
            )
            self.assertEqual(calls, ["example", "manual"])
            self.assertEqual(cache.entries["manual"]["input"], 2)
            time.sleep(0.1)
            self.assertEqual(len(calls), 2)
            limited[0] = False
            now[0] += 60
            self.wait(lambda: cache.error is None and not cache.refreshing)
            self.assertEqual(calls, ["example", "manual", "manual"])

    def test_round_spaces_models_and_stop_interrupts_the_wait(self):
        cache = self.runtime.prices
        waits = []

        class Halt:
            def wait(self, seconds):
                waits.append(seconds)
                return len(waits) > 1

        cache.pause, cache.halt = 5, Halt()
        with (
            patch.object(prices, "search", side_effect=self.lookup),
            patch.object(prices, "offers", return_value={"offers": [self.offer]}),
        ):
            cache.round(["example", "manual"])
            self.assertEqual(waits, [5])
            self.assertEqual(set(cache.entries), {"example", "manual"})
            cache.entries.clear()
            cache.round(["example", "manual"])
            self.assertEqual(waits, [5, 5])
            self.assertEqual(set(cache.entries), {"example"})
