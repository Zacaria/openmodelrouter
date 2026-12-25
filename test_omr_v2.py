import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from omr_v2 import BufferConfig, ContextBuffer, DelegationRouter, parse_routes, summarize_text

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT / 'integrations' / 'hermes-omr-v2'


class BufferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'buffer.db'
        self.config = BufferConfig(threshold_chars=10, preview_chars=700)
        self.buffer = ContextBuffer(self.path, self.config)

    def test_thresholds_and_skips(self):
        self.assertEqual(self.buffer.intercept('terminal', 'short'), ('short', None))
        self.assertEqual(self.buffer.intercept('read_file', 'x' * 100), ('x' * 100, None))
        for name in self.config.skip_tools:
            self.assertEqual(self.buffer.intercept(name, 'x' * 100), ('x' * 100, None))
        self.assertEqual(self.buffer.intercept('terminal', 3), (3, None))

    def test_envelope_and_persistence(self):
        original = {'output': 'line\n' * 100, 'exit_code': 1, 'cwd': '.', 'hint': 'check'}
        result, meta = self.buffer.intercept('terminal', json.dumps(original), 'session')
        result = json.loads(result)
        self.assertEqual((result['exit_code'], result['cwd'], result['hint']), (1, '.', 'check'))
        other = ContextBuffer(self.path, self.config)
        self.assertIn('L1: line', other.query(meta['id'], 'session')['text'])
        self.assertIn('error', other.query(meta['id'], 'other'))
        self.assertEqual(len(other.query('list', 'session')['buffers']), 1)
        self.assertEqual(other.query('list', 'other')['buffers'], [])

    def test_anomalies_tail_and_cap(self):
        lines = [f'job {i} completed' for i in range(300)]
        lines[100] = 'unexpected mismatch in processing'
        lines[150] = 'special rare-template specimen'
        text = '\n'.join(lines)
        summary = summarize_text(text, 'b1', 'terminal', self.config)
        self.assertIn('unexpected mismatch', summary)
        self.assertIn('rare-template', summary)
        self.assertIn('L300: job 299', summary)
        self.assertLessEqual(len(summary), self.config.preview_chars)
        self.assertLessEqual(len(summarize_text('x' * 20000, 'b2', 'terminal', self.config)), self.config.preview_chars)

    def test_search_regex_and_slice(self):
        text = '\n'.join(['line ' + str(i) for i in range(30)] + ['PKG-0142 missing HUB-LYON', 'Error: broken'])
        _, meta = self.buffer.intercept('terminal', text, 's')
        ident = meta['id']
        for query in ('PKG-0142', 'HUB-LYON'):
            self.assertIn(query, self.buffer.query(ident, 's', query=query)['text'])
        self.assertIn('broken', self.buffer.query(ident, 's', regex='error.*broken')['text'])
        self.assertIn('error', self.buffer.query(ident, 's', regex='['))
        result = self.buffer.query(ident, 's', start_line=3, end_line=4)
        self.assertIn('L3: line 2', result['text'])
        self.assertNotIn('L5:', result['text'])
        self.assertTrue(self.buffer.query(ident, 's', regex='line', limit=2)['truncated'])
        self.buffer.fts = False
        self.assertIn('PKG-0142', self.buffer.query(ident, 's', query='PKG-0142')['text'])
        self.assertIn('error', self.buffer.query('missing', 's'))

    def test_query_size_cap(self):
        buffer = ContextBuffer(self.path, BufferConfig(threshold_chars=1, max_query_chars=20))
        _, meta = buffer.intercept('terminal', 'abc ' * 100, 's')
        result = buffer.query(meta['id'], 's')
        self.assertEqual(len(result['text']), 20)
        self.assertTrue(result['truncated'])

    def test_spill_file_is_indexed_in_full(self):
        spill = Path(self.tmp.name) / 'full.log'
        lines = [f'OK row {i}' for i in range(100)] + ['TAIL_SUMMARY count=100']
        spill.write_text('\n'.join(lines), encoding='utf-8')
        truncated = {'output': '\n'.join(lines[:30]), 'exit_code': 0, 'full_output_path': str(spill)}
        result, meta = self.buffer.intercept('terminal', json.dumps(truncated), 's')
        parsed = json.loads(result)
        self.assertEqual(meta['total_lines'], 101)
        self.assertIn('TAIL_SUMMARY count=100', parsed['output'])
        self.assertIn('TAIL_SUMMARY', self.buffer.query(meta['id'], 's', query='TAIL_SUMMARY')['text'])

    def test_threaded_writes(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = list(pool.map(lambda i: self.buffer.intercept('terminal', f'long output {i}', 's')[1]['id'], range(20)))
        self.assertEqual(len(set(entries)), 20)
        self.assertEqual(len(self.buffer.query('list', 's')['buffers']), 20)


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.routes = parse_routes([{'name': n, 'description': n, 'model': 'm', 'provider': 'p'} for n in ('scout', 'fast', 'deep')])
        self.router = DelegationRouter(self.routes)

    def test_parse(self):
        self.assertEqual(parse_routes([{}, {'name': 'local', 'description': 'local', 'model': 'x', 'base_url': 'http://127.0.0.1:8080/v1'}])[0].name, 'local')
        self.assertEqual(parse_routes(None), [])

    def test_routes(self):
        for goal, name in [('inspect logs', 'scout'), ('fix typo', 'fast'), ('security audit', 'deep'), ('unknown', 'scout')]:
            with self.subTest(goal=goal):
                self.assertEqual(self.router.route(goal).route, name)
        decision = self.router.route('fix typo', requested_route='deep')
        self.assertEqual(decision.mode, 'explicit')
        self.assertEqual(self.router.to_hermes_route(decision), {'model': 'm', 'provider': 'p', 'label': 'deep'})
        with self.assertRaises(ValueError):
            self.router.route('x', requested_route='wrong')

    def test_telemetry(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'routes.jsonl'
            router = DelegationRouter(self.routes, telemetry_path=path)
            router.route('private prompt', 'private context')
            content = path.read_text()
            self.assertNotIn('private', content)
            self.assertEqual(json.loads(content)['route'], 'scout')


class PluginTests(unittest.TestCase):
    def load_plugin(self):
        class Provider:
            def settings(self, config):
                return config.get('backends', {}).get(self.name, {})
        agent = types.ModuleType('agent')
        provider = types.ModuleType('agent.delegation_provider')
        provider.DelegationProvider = Provider
        provider.DelegationRouteError = type('DelegationRouteError', (ValueError,), {})
        with patch.dict(sys.modules, {'agent': agent, 'agent.delegation_provider': provider}):
            spec = importlib.util.spec_from_file_location('omr_test_plugin', PLUGIN / '__init__.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

    def test_registration_round_trip(self):
        module = self.load_plugin()
        class Context:
            child = False
            def get_config(self, key, default):
                return 10 if key == 'threshold_chars' else default
            def register_delegation_provider(self, provider):
                self.provider = provider
            def register_tool(self, **kw):
                self.tool = kw
            def register_hook(self, name, fn):
                self.hook = fn
            def register_system_prompt_section(self, **kw):
                self.section = kw
            def in_delegated_child(self):
                return self.child
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'HERMES_HOME': d}):
            ctx = Context()
            module.register(ctx)
            summary = ctx.hook(tool_name='terminal', result='hello world' * 10, session_id='s')
            self.assertIn('b1', summary)
            result = json.loads(ctx.tool['handler']({'buffer_id': 'b1'}, session_id='s'))
            self.assertIn('hello world', result['text'])
            main = ctx.section['content']({})
            self.assertEqual(main, ctx.section['content']({}))
            ctx.child = True
            self.assertNotEqual(main, ctx.section['content']({}))
            self.assertIn('omr_buffer_query', ctx.section['content']({}))
            config = {'backends': {'omr_v2': {'routes': [{'name': 'scout', 'description': 's', 'model': 'm', 'provider': 'p'}]}}}
            self.assertEqual(ctx.provider.task_parameters(config)['route']['enum'], ['auto', 'scout'])
            self.assertEqual(ctx.provider.route_task({'goal': 'inspect'}, config)['model'], 'm')

    def test_overlay_modes(self):
        with tempfile.TemporaryDirectory() as d:
            for mode in ('full', 'buffer-only', 'delegation-only'):
                out = Path(d) / mode
                subprocess.run([sys.executable, '-B', str(PLUGIN / 'overlay.py'), str(out), '--mode', mode], check=True, capture_output=True, text=True)
                config = (out / 'config.yaml').read_text()
                self.assertIn('bench-usage', config)
                self.assertIn('omr_v2', config)
                self.assertIn('"buffer_enabled": ' + ('false' if mode == 'delegation-only' else 'true'), config)
                self.assertIn('"delegation_enabled": ' + ('false' if mode == 'buffer-only' else 'true'), config)
                self.assertTrue((out / 'plugins/omr-v2/omr_v2/__init__.py').is_file())
                self.assertEqual('delegation: ' in config, mode != 'buffer-only')
                copied = out / 'plugins/omr-v2/__init__.py'
                code = 'import importlib.util; s=importlib.util.spec_from_file_location("plugin", %r); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); assert m.ContextBuffer.__module__ == "omr_v2.buffer"' % str(copied)
                subprocess.run([sys.executable, '-I', '-B', '-c', code], cwd=d, check=True, capture_output=True)

    def test_local_overlay(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'overlay'
            subprocess.run([sys.executable, '-B', str(PLUGIN / 'overlay.py'), str(out), '--delegation-policy', 'proactive', '--local-base-url', 'http://127.0.0.1:8080/v1', '--local-model', 'local-model'], check=True, capture_output=True)
            text = (out / 'config.yaml').read_text()
            self.assertIn('"delegation_policy": "proactive"', text)
            line = next(line for line in text.splitlines() if line.startswith('delegation: '))
            routes = json.loads(line[len('delegation: '):])['backends']['omr_v2']['routes']
            self.assertEqual([r['model'] for r in routes[:2]], ['local-model', 'local-model'])
            self.assertEqual(routes[0]['base_url'], 'http://127.0.0.1:8080/v1')
            self.assertIn('provider', routes[2])


if __name__ == '__main__':
    unittest.main()
