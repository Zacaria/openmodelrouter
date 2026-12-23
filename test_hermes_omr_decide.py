import copy
import hashlib
import importlib.util
import tempfile
import json
import logging
import os
import subprocess
import threading
import unittest
from unittest import mock
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Context:
    def __init__(self, url): self.url = url; self.origin = None; self.source = 'gui'; self.fork = ''; self.child = False; self.events = []; self.settings = {}
    def get_config(self, key, default): return self.url if key == 'url' else self.settings.get(key, default)
    def emit_to_session(self, session, event, payload): self.events.append((session, event, payload)); return True
    def register_middleware(self, name, fn): self.fn = fn
    def register_hook(self, name, fn):
        if not hasattr(self, 'hooks'): self.hooks = {}
        self.hooks[name] = fn
        if name == 'pre_llm_call': self.hook = fn
    def turn_origin(self): return self.origin
    def session_source(self): return self.source
    def fork_origin(self): return self.fork
    def in_delegated_child(self): return self.child


HARD = 'design a multi-region payment system that never loses a write'
SCORES = {HARD: ('opus', 0.7), 'refais tout le site': ('sonnet', 0.4)}


class DesktopLabelTests(unittest.TestCase):
    def test_desktop_registration_and_session_display(self):
        subprocess.run(['node', 'integrations/hermes-omr-decide/test-desktop.cjs'], check=True, timeout=15)


class PluginTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop); os.environ.pop('HERMES_KANBAN_TASK', None)
        spec = importlib.util.spec_from_file_location('omr_decide_plugin', Path('integrations/hermes-omr-decide/__init__.py'))
        self.plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.plugin)
        self.seen = []
        seen = self.seen
        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append((body['prompt'], self.headers.get('X-OMR-Session')))
                route, score = SCORES.get(body['prompt'], ('haiku', 0.02))
                data = json.dumps({'model':f'claude-{route}', 'effort':'low', 'route':route, 'rule':'test', 'score':score}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
        self.server = HTTPServer(('127.0.0.1', 0), Stub)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.ctx = Context(f'http://127.0.0.1:{self.server.server_port}/v1/decide')
        # Never the real journal of the machine running the tests.
        journal = tempfile.TemporaryDirectory(); self.addCleanup(journal.cleanup)
        self.ctx.settings['decide_config'] = str(Path(journal.name) / 'decide.json')
        self.plugin.register(self.ctx)
        self.turns = 0

    def tearDown(self): self.server.shutdown(); self.server.server_close()

    def turn(self, text, platform='desktop', session='session', model='claude-opus-5-6[1m]', first=False, requests=1, **kw):
        """One Hermes turn: the hook sees the typed text, the request carries it with injected context."""
        self.turns += 1
        turn_id = str(self.turns)
        self.ctx.hook(session_id=session, turn_id=turn_id, user_message=text, platform=platform, model=model, is_first_turn=first)
        request = {'model':model, 'messages':[{'role':'user','content':f'{text}\n\n<memory-context>recalled</memory-context>'}]}
        for _ in range(requests):
            result = self.ctx.fn(request, session_id=session, turn_id=turn_id, platform=platform, model=model,
                                 **{'provider':'claude-subscription-directsdk-experimental', **kw})
        self.assertEqual(request['model'], model)
        if result and model.endswith('[1m]'):
            self.assertTrue(result['request']['model'].endswith('[1m]'))  # long chats keep their context window
        return result and result['request']['model'].removesuffix('[1m]')

    def test_live_disable_and_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.ctx.settings['decide_config'] = str(Path(tmp) / 'decide.json')
            self.ctx.settings['enabled'] = False
            self.assertIsNone(self.turn(HARD))
            self.assertEqual(self.seen, [])
            self.assertEqual(self.ctx.events[-1][2], {'model': None, 'effort': None})
            self.ctx.settings['enabled'] = True
            self.assertEqual(self.turn(HARD), 'claude-opus')
            self.ctx.hooks['post_api_request'](session_id='session', turn_id=str(self.turns),
                usage={'input_tokens': 2, 'output_tokens': 3, 'cache_read_tokens': 4, 'cache_write_tokens': 5})
            rows = [json.loads(line) for line in (Path(tmp) / 'usage.jsonl').read_text().splitlines()]
            self.assertEqual(rows[0]['model'], 'claude-opus')
            self.assertEqual(rows[0]['session'], self.seen[0][1])
            self.assertNotIn(HARD, json.dumps(rows))
            self.assertEqual((Path(tmp) / 'usage.jsonl').stat().st_mode & 0o777, 0o600)

    def test_journal_fallback_and_live_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.ctx.settings['decide_config'] = str(Path(tmp) / 'decide.json')
            self.ctx.settings['providers'] = 'another-provider'
            self.assertIsNone(self.turn(HARD))
            self.assertFalse((Path(tmp) / 'usage.jsonl').exists())
            self.ctx.settings['providers'] = 'claude-subscription-directsdk-experimental'
            with mock.patch.object(self.plugin.json, 'load', side_effect=ValueError('bad')):
                with self.assertLogs(self.plugin.__name__, level=logging.WARNING):
                    self.assertIsNone(self.turn(HARD))
            row = json.loads((Path(tmp) / 'usage.jsonl').read_text())
            self.assertEqual(row['kind'], 'fallback')
            self.assertEqual(row['session'], self.seen[-1][1])
            self.assertNotIn(HARD, json.dumps(row))

    def test_selection_events_per_turn_and_scoped(self):
        self.turn(HARD, requests=3)
        self.turn(HARD)
        self.turn('a longer question that stands on its own, with details')
        self.turn(HARD, session='other')
        self.assertEqual(self.ctx.events, [
            ('session', 'selection', {'model': 'claude-opus', 'effort': 'low'}),
            ('session', 'selection', {'model': 'claude-opus', 'effort': 'low'}),
            ('session', 'selection', {'model': 'claude-haiku', 'effort': 'low'}),
            ('other', 'selection', {'model': 'claude-opus', 'effort': 'low'}),
        ])
        self.turn(HARD, model='claude-sonnet-5-6')
        self.assertEqual(self.ctx.events[-1], ('session', 'selection', {'model': None, 'effort': None}))

    def test_selection_logging_optout_and_display_failures_do_not_change_routing(self):
        self.ctx.settings['log_selection'] = False
        self.plugin.register(self.ctx)
        self.ctx.emit_to_session = mock.Mock(side_effect=RuntimeError('display failure'))
        with mock.patch.object(logging.getLogger(self.plugin.__name__), 'info') as info:
            self.assertEqual(self.turn(HARD), 'claude-opus')
            info.assert_not_called()
        self.assertEqual(self.ctx.emit_to_session.call_count, 1)

    def test_failure_clears_previous_label(self):
        self.turn(HARD)
        self.server.shutdown(); self.server.server_close()
        with self.assertLogs(self.plugin.__name__, level=logging.WARNING):
            self.assertIsNone(self.turn(HARD))
        self.assertEqual(self.ctx.events[-1], ('session', 'selection', {'model': None, 'effort': None}))

    def test_one_decision_per_turn_on_the_typed_text(self):
        self.assertEqual(self.turn(HARD, requests=3), 'claude-opus')
        self.assertEqual(self.seen, [(HARD, str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:session')))])
        self.assertIsNone(self.turn(HARD, provider='other'))
        self.assertEqual(len(self.seen), 1)

    def test_effort_reaches_the_request(self):
        self.ctx.hook(session_id='s', turn_id='t', user_message=HARD, platform='cli', model='claude-opus-5-6', is_first_turn=True)
        result = self.ctx.fn({'messages':[]}, session_id='s', turn_id='t', provider='claude-subscription-directsdk-experimental')
        self.assertEqual(result['request']['extra_body']['reasoning']['effort'], 'low')

    def test_decision_effort_falls_back_to_request(self):
        for reasoning, expected in (({'effort':'high'}, 'high'), ({'enabled':False, 'effort':'high'}, None), ('bad', None)):
            with self.subTest(reasoning=reasoning):
                self.plugin.register(self.ctx)
                self.ctx.hook(session_id='s', turn_id='t', user_message=HARD, platform='cli', model='opus')
                request = {'model':'opus[1m]', 'extra_body':{'reasoning':reasoning}}
                with mock.patch.object(self.plugin.json, 'load', return_value={'model':'claude-opus', 'effort':None}):
                    result = self.ctx.fn(request, session_id='s', turn_id='t', provider='claude-subscription-directsdk-experimental')
                self.assertEqual(result['request']['model'], 'claude-opus[1m]')
                self.assertEqual(self.ctx.events[-1][2], {'model':'claude-opus', 'effort':expected})

    def test_proxy_receipts_and_identical_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'receipts.jsonl'
            self.ctx.settings['proxy_receipts'] = str(path); self.plugin.register(self.ctx)
            header = 'gwk_example'
            session = hashlib.sha256(str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:' + header)).encode()).hexdigest()[:16]
            rows = [{'session':session, 'timestamp':9, 'model_observed':'old'},
                    {'session':'other', 'timestamp':11, 'model_observed':'wrong'},
                    {'session':session, 'timestamp':11, 'model_observed':'first', 'effort_transmitted':'low'},
                    {'session':session, 'timestamp':12, 'model_observed':'actual', 'effort_transmitted':'high'}]
            path.write_text('broken\n' + ''.join(json.dumps(row) + '\n' for row in rows))
            request = {'model':'omr/economy', 'extra_headers':{'SESSION_ID':header}}
            original = copy.deepcopy(request)
            for turn_id in ('1', '2'):
                before = list(self.ctx.events)
                self.ctx.hook(session_id='s', turn_id=turn_id, user_message=HARD, platform='desktop', model='omr/economy')
                self.assertEqual(self.ctx.events, before)
                self.assertIsNone(self.ctx.fn(request, session_id='s', turn_id=turn_id, provider='custom', base_url='http://127.0.0.1:8766/v1/'))
                self.assertEqual(request, original)
                self.ctx.hooks['post_api_request'](session_id='s', turn_id=turn_id, started_at=10)
                self.assertEqual(self.ctx.events[-1][2], {'model':'actual', 'effort':'high'})
            self.assertTrue(all(event[2]['model'] == 'actual' for event in self.ctx.events))
            self.assertEqual(self.seen, [])

    def test_proxy_receipt_retry_uuid_and_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'receipts.jsonl'
            header = '{AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE}'
            session = hashlib.sha256(str(uuid.UUID(header)).encode()).hexdigest()[:16]
            older = {'session':session, 'timestamp':9, 'model_observed':'old'}
            path.write_bytes(b'x' * (256 * 1024) + b'\n' + json.dumps(older).encode() + b'\n')
            self.ctx.settings['proxy_receipts'] = str(path); self.plugin.register(self.ctx)
            self.ctx.hook(session_id='s', turn_id='t', user_message=HARD, platform='desktop', model='omr/economy')
            self.ctx.fn({'extra_headers':{'session_id':header}}, session_id='s', turn_id='t', provider='custom', base_url='http://127.0.0.1:8766/v1')
            def append(_):
                self.assertEqual(self.ctx.events, [])
                with path.open('a') as f:
                    f.write(json.dumps({'session':session, 'timestamp':10, 'model_requested':'fallback', 'effort_transmitted':'invalid'}) + '\n')
            with mock.patch.object(self.plugin.time, 'sleep', side_effect=append) as sleep:
                self.ctx.hooks['post_api_request'](session_id='s', turn_id='t', started_at=10)
            self.assertEqual(sleep.call_count, 1)
            self.assertEqual(self.ctx.events[-1][2], {'model':'fallback', 'effort':None})

    def test_proxy_scope_and_missing_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'receipts.jsonl'
            header = 'gwk_example'
            session = hashlib.sha256(str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:' + header)).encode()).hexdigest()[:16]
            path.write_text(json.dumps({'session':session, 'timestamp':11, 'model_observed':'wrong'}) + '\n')
            self.ctx.settings['proxy_receipts'] = str(path); self.plugin.register(self.ctx)
            request = {'extra_headers':{'session_id':header}}
            for turn_id, source, child in (('1', 'kanban', False), ('2', 'gui', True)):
                self.ctx.source, self.ctx.child = source, child
                self.ctx.hook(session_id='s', turn_id=turn_id, user_message=HARD, platform='desktop', model='omr/economy')
                self.assertIsNone(self.ctx.fn(request, session_id='s', turn_id=turn_id, provider='custom', base_url='http://127.0.0.1:8766/v1'))
                self.ctx.hooks['post_api_request'](session_id='s', turn_id=turn_id, started_at=10)
            self.ctx.source, self.ctx.child = 'gui', False
            self.ctx.hook(session_id='s', turn_id='3', user_message=HARD, platform='desktop', model='omr/economy')
            self.ctx.fn(request, session_id='s', turn_id='3', provider='custom', base_url='http://127.0.0.1:9999/v1')
            self.ctx.hooks['post_api_request'](session_id='s', turn_id='3', started_at=10)
            path.unlink()
            self.ctx.fn(request, session_id='s', turn_id='3', provider='custom', base_url='http://127.0.0.1:8766/v1')
            self.ctx.hooks['post_api_request'](session_id='s', turn_id='3', started_at=10)
            self.assertEqual(self.ctx.events, [])
            self.assertEqual(self.seen, [])

    def test_only_chats_are_routed(self):
        for platform in ('kanban', 'cron', 'subagent', ''):
            self.assertIsNone(self.turn('work kanban task t_1', platform=platform), platform)
        for source in ('kanban', 'cron', 'tool', 'oneshot', 'bot_room'):  # a card worker's platform is 'cli'
            self.ctx.source = source
            self.assertIsNone(self.turn('work kanban task t_1', platform='cli'), source)
        self.ctx.source = 'gui'
        with mock.patch.dict(os.environ, HERMES_KANBAN_TASK='t_1'):
            self.assertIsNone(self.turn('work kanban task t_1', platform='cli'))
        self.assertEqual(self.seen, [])
        for platform in ('desktop', 'discord', 'cli', 'tui'):
            self.assertEqual(self.turn(HARD, platform=platform), 'claude-opus', platform)

    def test_forks_and_delegated_agents_are_not_routed(self):
        self.ctx.fork = 'background_review'
        self.assertIsNone(self.turn(HARD))
        self.ctx.fork, self.ctx.child = '', True
        self.assertIsNone(self.turn(HARD))
        self.assertEqual(self.seen, [])

    def test_request_without_a_chat_turn_is_unchanged(self):
        request = {'messages':[{'role':'user','content':'review this conversation'}]}
        self.assertIsNone(self.ctx.fn(request, session_id='session', turn_id='fork', platform='desktop',
                                      provider='claude-subscription-directsdk-experimental'))
        self.assertEqual(self.seen, [])

    def test_hand_picked_model_is_kept(self):
        for model in ('claude-sonnet-5-6[1m]', 'claude-fable-5-2', 'claude-haiku-5-5'):
            self.assertIsNone(self.turn(HARD, model=model), model)
        self.assertEqual(self.turn(HARD, model='anthropic/claude-opus-5.6'), 'claude-opus')

    def test_short_reply_never_goes_below_the_previous_route(self):
        self.assertEqual(self.turn(HARD), 'claude-opus')
        self.assertEqual(self.turn('oui'), 'claude-opus')
        self.assertEqual(self.turn('continue'), 'claude-opus')
        self.assertEqual(self.turn('a longer question that stands on its own, with details'), 'claude-haiku')
        self.assertEqual(self.turn('oui'), 'claude-haiku')
        self.assertEqual(self.turn('refais tout le site'), 'claude-sonnet')
        self.assertEqual(self.turn('oui', session='other', first=True), 'claude-haiku')

    def test_short_reply_with_unknown_previous_route_keeps_the_session_model(self):
        self.assertIsNone(self.turn('oui'))
        self.assertEqual(self.seen, [])

    def test_automatic_wake_never_goes_below_the_previous_route(self):
        self.turn(HARD)
        self.ctx.origin = 'kanban_wake'
        self.assertEqual(self.turn('card finished, here is a long notice written by the gateway'), 'claude-opus')

    def test_clearing_the_label_logs_nothing(self):
        with self.assertLogs(self.plugin.__name__, level=logging.INFO) as logs:
            self.turn(HARD, model='claude-haiku')
            self.turn(HARD)
        self.assertEqual([r.getMessage() for r in logs.records], ['OMR selected claude-opus; effort low'])

    def test_utf8_limit(self):
        self.turn([{'type':'text','text':'é' * 9000}, {'type':'image','text':'ignored'}])
        self.assertEqual(len(self.seen[0][0].encode()), 16000)

    def test_failure_logs_no_prompt_and_rejects_remote(self):
        self.server.shutdown(); self.server.server_close()
        with self.assertLogs(self.plugin.__name__, level=logging.WARNING) as logs:
            self.assertIsNone(self.turn('private prompt', first=True))
        self.assertNotIn('private prompt', str(logs.output))
        with self.assertRaises(ValueError): self.plugin.register(Context('http://example.com/v1/decide'))

if __name__ == '__main__': unittest.main()
