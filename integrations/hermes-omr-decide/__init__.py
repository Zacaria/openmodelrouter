"""Select a model locally; Hermes still calls the subscription provider directly."""
import json
import logging
import os
import threading
import urllib.request
import uuid
from collections import OrderedDict
from urllib.parse import urlsplit

DEFAULT_URL = 'http://127.0.0.1:8767/v1/decide'
DEFAULT_PROVIDERS = 'claude-subscription-directsdk-experimental'
# Kanban workers run with platform 'cli', so the session source has to be checked too. '' is a messaging chat.
NOT_CHAT_PLATFORMS = {'', 'cron', 'kanban', 'subagent'}
CHAT_SOURCES = {'', 'local', 'cli', 'tui', 'gui', 'desktop', 'acp'}
# "oui", "continue": the score of the text alone says nothing about the work it starts.
SHORT_REPLY = 40
EFFORTS = (None, 'none', 'low', 'medium', 'high', 'xhigh', 'max')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def register(ctx):
    url = ctx.get_config('url', DEFAULT_URL)
    parsed = urlsplit(url)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', '::1', 'localhost') or parsed.username or parsed.password:
        raise ValueError('OMR decide URL must be loopback HTTP')
    providers = {p.strip() for p in ctx.get_config('providers', DEFAULT_PROVIDERS).split(',') if p.strip()}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    turns, previous, displayed = OrderedDict(), OrderedDict(), OrderedDict()
    log_selection = ctx.get_config('log_selection', True) is not False
    lock = threading.Lock()

    def remember(store, key, value):
        store[key] = value; store.move_to_end(key)
        if len(store) > 256: store.popitem(last=False)

    def publish(session_id, model, effort):
        if not session_id:
            return
        if model is not None:
            model = ''.join(c if c.isascii() and (c.isalnum() or c in '-._/:+[]') else '?' for c in model)
        value = (model, effort)
        changed = displayed.get(session_id) != value
        if changed:
            remember(displayed, session_id, value)
        payload = {'model': model, 'effort': effort}
        try:
            emitter = getattr(ctx, 'emit_to_session', None)
            if emitter:
                emitter(session_id, 'selection', payload)
        except Exception:
            pass  # A display failure must never affect routing.
        if log_selection and changed:
            logging.getLogger(__name__).info('OMR selected %s; effort %s', model or 'unavailable', effort or 'unspecified')

    def on_turn(session_id='', turn_id='', user_message=None, platform='', model='', is_first_turn=False, **_):
        """Runs once per turn with the text as typed, before memory and plugin context are added."""
        if platform in NOT_CHAT_PLATFORMS or ctx.session_source() not in CHAT_SOURCES or os.environ.get('HERMES_KANBAN_TASK'): return
        if ctx.fork_origin() or ctx.in_delegated_child(): return  # background review, side question, delegated agent
        if 'opus' not in (model or ''):  # another model was picked by hand for this chat
            with lock: publish(session_id, None, None)
            return
        if isinstance(user_message, list):
            user_message = '\n'.join(part['text'] for part in user_message if isinstance(part, dict) and part.get('type') in ('text', 'input_text') and isinstance(part.get('text'), str))
        if not isinstance(user_message, str) or not user_message.strip(): return
        with lock:
            remember(turns, (session_id, turn_id), {
                'prompt': user_message.encode('utf-8')[:16000].decode('utf-8', 'ignore'), 'first': is_first_turn,
                'follows': len(user_message.strip()) <= SHORT_REPLY or ctx.turn_origin() is not None})

    def decide(session_id, turn):
        last = previous.get(session_id)
        if turn['follows'] and last is None and not turn['first']: return None  # after a restart: keep the session model
        headers = {'Content-Type': 'application/json'}
        if session_id: headers['X-OMR-Session'] = str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:' + session_id))
        req = urllib.request.Request(url, json.dumps({'prompt': turn['prompt']}).encode(), headers)
        with opener.open(req, timeout=5) as response:
            result = json.load(response)
        if not isinstance(result, dict) or not isinstance(result.get('model'), str) or not 1 <= len(result['model']) <= 256 or result.get('effort') not in EFFORTS:
            raise ValueError('invalid decision')
        if turn['follows'] and last is not None and (result.get('score') or 0) < (last.get('score') or 0): result = last
        remember(previous, session_id, result)
        return result

    def middleware(request, provider=None, session_id='', turn_id='', **_):
        if provider not in providers or not isinstance(request, dict): return None
        with lock:
            turn = turns.get((session_id, turn_id))
            if turn is None: return None
            if 'result' not in turn:
                turn['result'] = None  # a failure also holds for the whole turn: no model change halfway
                try: turn['result'] = decide(session_id, turn)
                except Exception: logging.getLogger(__name__).warning('OMR decision unavailable; using session model')
                result = turn['result']
                selected = result['model'] if result else None
                if selected and str(request.get('model', '')).endswith('[1m]') and not selected.endswith('[1m]'):
                    selected += '[1m]'
                publish(session_id, selected, result.get('effort') if result else None)
            result = turn['result']
        if result is None: return None
        new = dict(request)
        new['model'] = result['model']
        if str(request.get('model', '')).endswith('[1m]') and not new['model'].endswith('[1m]'): new['model'] += '[1m]'
        if result.get('effort') is not None:
            extra = dict(new.get('extra_body') or {})
            reasoning = dict(extra.get('reasoning') or {})
            reasoning['effort'] = result['effort']
            if result['effort'] == 'none': reasoning['enabled'] = False
            extra['reasoning'] = reasoning
            new['extra_body'] = extra
        return {'request': new, 'source': 'omr-decide', 'reason': f"{result.get('route', '')} {result.get('rule', '')}"}

    ctx.register_hook('pre_llm_call', on_turn)
    ctx.register_middleware('llm_request', middleware)
