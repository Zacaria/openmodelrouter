"""Offline tests for the mirror launcher and publisher."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('mirror_bench', ROOT / 'bench/hermes-mirror/bench.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class MirrorLauncherTests(unittest.TestCase):
    def test_prices(self):
        def cost(model, **usage):
            return bench.price_call({'model': model, 'usage': usage})
        self.assertAlmostEqual(cost('claude-opus-5-6[1m]', input_tokens=1000000), 4)
        self.assertAlmostEqual(cost('claude-sonnet-5-6', cache_write_tokens=1000000,
                                    cache_write_by_ttl=[['5m', 500000], ['1h', 300000]]), 3.25)
        self.assertAlmostEqual(cost('claude-haiku-5-5', prompt_tokens=100001, output_tokens=1000000), 2.5)
        self.assertIsNone(cost('other', input_tokens=1))
        self.assertIsNone(bench.price_call({'model': 'claude-opus-5-6'}))

    def test_launch_passes_token_only_on_stdin_and_refuses_partial_run(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            (root / 'conversations.json').write_text(json.dumps([
                {'name': 'case', 'group': 'code', 'turns': [{'kind': 'fix'}]}]))
            (root / 'checks.py').write_text('')
            args = SimpleNamespace(conversations='all', arm='baseline', series=1, env=[],
                                   credentials=root / 'unused', out_dir=root / 'runs',
                                   force=False, overlay=None, extra_host=[], image='image')
            with patch.object(bench, 'BENCH', root), \
                 patch.dict(bench.os.environ, {'CLAUDE_CODE_OAUTH_TOKEN': 'secret'}), \
                 patch.object(bench.subprocess, 'run') as docker:
                bench.run(args)
                self.assertNotIn('secret', str(docker.call_args.args))
                self.assertEqual(json.loads(docker.call_args.kwargs['input'])['token'], 'secret')
                (root / 'runs/baseline/case/s1/calls.jsonl').write_text('')
                with self.assertRaises(ValueError):
                    bench.run(args)

    def test_publish_validates_and_preserves_other_arms(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            conversation = {'name': 'case', 'group': 'code', 'turns': [{'kind': 'fix'}]}
            (root / 'conversations.json').write_text(json.dumps([conversation]))
            path = root / 'runs/baseline/case/s1'
            path.mkdir(parents=True)
            calls = [{'kind': 'main', 'session_id': 'main', 'model': 'claude-opus-5-6[1m]',
                      'usage': {'input_tokens': 100, 'cache_read_tokens': 200, 'cache_write_tokens': 50,
                                'output_tokens': 10, 'cache_write_by_ttl': [['5m', 30], ['1h', 20]]}},
                     {'kind': 'aux', 'session_id': 'sub', 'model': 'claude-sonnet-5-6',
                      'usage': {'input_tokens': 20, 'output_tokens': 2}}]
            row = {'turn': 1, 'kind': 'fix', 'session': 'main', 'started_at': '2026-01-01T00:00:00+00:00',
                   'seconds': 1.2, 'exit': 0, 'failed': [], 'tools': 1, 'calls': calls}
            (path / 'turns.jsonl').write_text(json.dumps(row) + '\n')
            dest = root / 'benchmark/2026-01-01__campaign'
            dest.mkdir(parents=True)
            campaign = {'schema': 1, 'benchmark': 'benchmark', 'campaign': 'campaign', 'date': '2026-01-01',
                        'title': 'Test', 'question': 'Test', 'verdict': 'Test', 'method': 'Test',
                        'limits': [], 'missing': [], 'task_set': {'count': 1, 'source': 'Test', 'selection': 'Test'},
                        'arms': {'baseline': 'Test'}, 'versions': {}, 'prices_usd_per_million': {},
                        'cost_source': 'Test', 'quota': None, 'details_fields': dict.fromkeys(
                            ('turns', 'turns_passed', 'fix_passed', 'tools', 'peak_context_tokens', 'cache_hit_ratio', 'per_turn'), 'Test'),
                        'published': []}
            (dest / 'campaign.json').write_text(json.dumps(campaign))
            with patch.object(bench, 'BENCH', root):
                summary = bench.summarize_run(path, conversation)
                self.assertTrue(summary['solved'])
                self.assertEqual(summary['peak_context_tokens'], 350)
                self.assertEqual(sum(m['requests'] for m in summary['models']), 2)
                self.assertAlmostEqual(sum(m['usd'] for m in summary['models']), summary['usd'], delta=0.000001)
                bench.publish(root / 'runs', dest)
                self.assertEqual(bench.results.validate(dest), [])
                self.assertEqual(bench.publish(root / 'runs', dest, 'baseline')[0]['models'][0]['effort'], 'medium')
                row['calls'][0]['model'] = 'unknown'
                (path / 'turns.jsonl').write_text(json.dumps(row) + '\n')
                self.assertIsNone(bench.summarize_run(path)['usd'])


if __name__ == '__main__':
    unittest.main()
