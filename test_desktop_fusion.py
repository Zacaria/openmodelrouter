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
    def test_policy_validation(self):
        policy = desktop_fusion.load_policy()
        for mutate in (
            lambda p: p.update(version=''),
            lambda p: p.update(decider_cut=[0.8, 0.2]),
            lambda p: p['tiers']['high'].update(cost_weight=0),
            lambda p: p['tiers']['max'].update(qualities=[3, 2]),
            lambda p: p['tiers']['max'].update(cascade={}),
            lambda p: p['tiers'].update(high=None),
            lambda p: p['tiers']['max'].update(cascade=[]),
            lambda p: p['tiers']['max'].update(qualities=[True, 2, 3]),
        ):
            bad = copy.deepcopy(policy)
            mutate(bad)
            with self.assertRaises(ValueError):
                desktop_fusion.validate(bad)

    def test_tier_cuts_and_fallback(self):
        policy = desktop_fusion.load_policy()
        for tier, expected in [('standard', 1), ('high', 2), ('max', 2)]:
            self.assertEqual(desktop_fusion.quality_for(policy, tier, 0.15, 1)[0], expected)
        self.assertEqual(desktop_fusion.quality_for(policy, 'standard', None, 3)[0], 3)
        self.assertEqual(desktop_fusion.quality_for(policy, 'max', None, 1)[0], 2)

    def test_config_validation(self):
        validate_config(default_config())
        for key, value in [('effort_tier', 'turbo'), ('cascade_accept', 0), ('cascade_accept', 6), ('cascade_accept', True)]:
            config = default_config()
            config[key] = value
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'invalid_config'):
                validate_config(config)

    def test_policy_loaded_once_and_invalid_fails_at_startup(self):
        with tempfile.TemporaryDirectory() as d:
            with patch('desktop_fusion.load_policy', wraps=desktop_fusion.load_policy) as load:
                Runtime(Path(d), 'k' * 48)
                self.assertEqual(load.call_count, 1)
            with patch('desktop_fusion.load_policy', side_effect=ValueError('invalid_fusion_policy')):
                with self.assertRaisesRegex(ValueError, 'invalid_fusion_policy'):
                    Runtime(Path(d), 'k' * 48)

    def test_engine_route_and_private_receipt(self):
        for tier, expected in [(None, 'luna'), ('standard', 'luna'), ('high', 'terra'), ('max', 'terra')]:
            with self.subTest(tier=tier), tempfile.TemporaryDirectory() as d:
                runtime = Runtime(Path(d), 'k' * 48)
                config = default_config()
                config['effort_tier'] = tier
                config['connections'] = [connection('luna', 1, 1), connection('terra', 2, 2), connection('sol', 3, 3)]
                runtime.save_config(config, 0)
                runtime.classifier = lambda *args: {'required_quality': 1, 'reason': 'simple', 'score': 0.15}
                row = {}
                _, route = runtime.select({'model': 'omr/economy', 'messages': [{'role': 'user', 'content': 'private prompt canary'}]}, 'chat', 's', row, None, 0)
                self.assertEqual(route['model'], expected)
                self.assertNotIn('private prompt canary', json.dumps(row))
                if tier is None:
                    for key in ('fusion_rule', 'fusion_policy', 'effort_tier'):
                        self.assertNotIn(key, row)
                else:
                    self.assertEqual(row['effort_tier'], tier)
                    self.assertEqual(row['fusion_policy'], runtime.fusion_policy['version'])
                    self.assertTrue(row['fusion_rule'])


if __name__ == '__main__':
    unittest.main()
