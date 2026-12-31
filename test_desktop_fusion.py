import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop_fusion
from desktop_engine import Runtime, default_config, validate_config
from test_desktop import connection


class FusionTest(unittest.TestCase):
    def test_snapshot_routing_cuts_and_effective_qualities(self):
        import desktop_managed

        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            config["connections"] = [connection("small", 1), connection("large", 3)]
            config["connections"][1]["models"][0]["enabled"] = False
            runtime.save_config(config, 0)
            self.assertIsNone(runtime.snapshot()["routing"]["score_cuts"])
            self.assertEqual(runtime.snapshot()["routing"]["levels"], [1, 2, 3])
            self.assertEqual(
                runtime.snapshot()["routing"]["qualities"], {config["connections"][0]["models"][0]["id"]: 1}
            )
            runtime.config["decider"] = {"mode": "managed"}
            self.assertEqual(runtime.snapshot()["routing"]["score_cuts"], list(desktop_managed.SCORE_CUTS))
            for tier in desktop_fusion.TIERS:
                runtime.config["effort_tier"] = tier
                expected = [
                    x * runtime.fusion_policy["tiers"][tier]["cost_weight"]
                    for x in runtime.fusion_policy["decider_cut"]
                ]
                self.assertEqual(runtime.snapshot()["routing"]["score_cuts"], expected)
                levels = [
                    desktop_fusion.quality_for(runtime.fusion_policy, tier, None, level)[0] for level in (1, 2, 3)
                ]
                self.assertEqual(runtime.snapshot()["routing"]["levels"], levels)
            runtime.config["decider"] = {"mode": "byok"}
            self.assertIsNone(runtime.snapshot()["routing"]["score_cuts"])

    def test_route_quality_is_recorded_for_direct_and_automatic(self):
        with tempfile.TemporaryDirectory() as d:
            runtime = Runtime(Path(d), "k" * 48)
            config = default_config()
            c = connection("model", 2)
            config["connections"] = [c]
            runtime.save_config(config, 0)
            runtime.classifier = lambda *args: {"required_quality": 1, "reason": "simple"}
            for model in (f"direct/{c['id']}/{c['models'][0]['id']}", "omr/economy"):
                row = {"request_id": model, "usage": {}, "status": "completed"}
                runtime.select(
                    {"model": model, "messages": [{"role": "user", "content": "private prompt canary"}]},
                    "chat",
                    None,
                    row,
                    None,
                    0,
                )
                runtime.record(row)
                self.assertEqual(runtime.rows[-1]["route_quality"], 2)
                self.assertNotIn("private prompt canary", json.dumps(runtime.rows[-1]))
            runtime.config["connections"][0]["models"][0]["quality"] = 3
            reloaded = Runtime(Path(d), "k" * 48)
            self.assertEqual([r["route_quality"] for r in reloaded.rows], [2, 2])

    def test_policy_validation(self):
        policy = desktop_fusion.load_policy()
        for mutate in (
            lambda p: p.update(version=""),
            lambda p: p.update(decider_cut=[0.8, 0.2]),
            lambda p: p["tiers"]["high"].update(cost_weight=0),
            lambda p: p["tiers"]["max"].update(qualities=[3, 2]),
            lambda p: p["tiers"]["max"].update(cascade={}),
            lambda p: p["tiers"].update(high=None),
            lambda p: p["tiers"]["max"].update(cascade=[]),
            lambda p: p["tiers"]["max"].update(qualities=[True, 2, 3]),
        ):
            bad = copy.deepcopy(policy)
            mutate(bad)
            with self.assertRaises(ValueError):
                desktop_fusion.validate(bad)

    def test_tier_cuts_and_fallback(self):
        policy = desktop_fusion.load_policy()
        for tier, expected in [("standard", 1), ("high", 2), ("max", 2)]:
            self.assertEqual(desktop_fusion.quality_for(policy, tier, 0.15, 1)[0], expected)
        self.assertEqual(desktop_fusion.quality_for(policy, "standard", None, 3)[0], 3)
        self.assertEqual(desktop_fusion.quality_for(policy, "max", None, 1)[0], 2)

    def test_config_validation(self):
        validate_config(default_config())
        for key, value in [
            ("effort_tier", "turbo"),
            ("cascade_accept", 0),
            ("cascade_accept", 6),
            ("cascade_accept", True),
        ]:
            config = default_config()
            config[key] = value
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "invalid_config"):
                validate_config(config)

    def test_policy_loaded_once_and_invalid_fails_at_startup(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("desktop_fusion.load_policy", wraps=desktop_fusion.load_policy) as load:
                Runtime(Path(d), "k" * 48)
                self.assertEqual(load.call_count, 1)
            with patch("desktop_fusion.load_policy", side_effect=ValueError("invalid_fusion_policy")):  # noqa: SIM117 - Keep setup and assertion scopes distinct.
                with self.assertRaisesRegex(ValueError, "invalid_fusion_policy"):
                    Runtime(Path(d), "k" * 48)

    def test_engine_route_and_private_receipt(self):
        for tier, expected in [(None, "luna"), ("standard", "luna"), ("high", "terra"), ("max", "terra")]:
            with self.subTest(tier=tier), tempfile.TemporaryDirectory() as d:
                runtime = Runtime(Path(d), "k" * 48)
                config = default_config()
                config["effort_tier"] = tier
                config["connections"] = [connection("luna", 1, 1), connection("terra", 2, 2), connection("sol", 3, 3)]
                runtime.save_config(config, 0)
                runtime.classifier = lambda *args: {"required_quality": 1, "reason": "simple", "score": 0.15}
                row = {}
                _, route = runtime.select(
                    {"model": "omr/economy", "messages": [{"role": "user", "content": "private prompt canary"}]},
                    "chat",
                    "s",
                    row,
                    None,
                    0,
                )
                self.assertEqual(route["model"], expected)
                self.assertNotIn("private prompt canary", json.dumps(row))
                if tier is None:
                    for key in ("fusion_rule", "fusion_policy", "effort_tier"):
                        self.assertNotIn(key, row)
                else:
                    self.assertEqual(row["effort_tier"], tier)
                    self.assertEqual(row["fusion_policy"], runtime.fusion_policy["version"])
                    self.assertTrue(row["fusion_rule"])


if __name__ == "__main__":
    unittest.main()
