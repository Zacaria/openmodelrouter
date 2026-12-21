import importlib.util
import json
import logging
import os
import threading
import unittest
from unittest import mock
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Context:
    def __init__(self, url): self.url = url; self.origin = None; self.source = 'gui'; self.fork = ''; self.child = False
    def get_config(self, key, default): return self.url if key == 'url' else default
    def register_middleware(self, name, fn): self.fn = fn
    def register_hook(self, name, fn): self.hook = fn
    def turn_origin(self): return self.origin
    def session_source(self): return self.source
    def fork_origin(self): return self.fork
    def in_delegated_child(self): return self.child


HARD = 'design a multi-region payment system that never loses a write'
SCORES = {HARD: ('opus', 0.7), 'refais tout le site': ('sonnet', 0.4)}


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
        self.ctx = Context(f'http://127.0.0.1:{self.server.server_port}/v1/decide'); self.plugin.register(self.ctx)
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

    def test_one_decision_per_turn_on_the_typed_text(self):
        self.assertEqual(self.turn(HARD, requests=3), 'claude-opus')
        self.assertEqual(self.seen, [(HARD, str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:session')))])
        self.assertIsNone(self.turn(HARD, provider='other'))
        self.assertEqual(len(self.seen), 1)

    def test_effort_reaches_the_request(self):
        self.ctx.hook(session_id='s', turn_id='t', user_message=HARD, platform='cli', model='claude-opus-5-6', is_first_turn=True)
        result = self.ctx.fn({'messages':[]}, session_id='s', turn_id='t', provider='claude-subscription-directsdk-experimental')
        self.assertEqual(result['request']['extra_body']['reasoning']['effort'], 'low')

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
