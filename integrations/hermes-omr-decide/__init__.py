"""Select a model locally; Hermes still calls the subscription provider directly."""
import hashlib
from datetime import datetime, timezone
import json
import logging
import os
import threading
import time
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
    proxy_url = ctx.get_config('proxy_url', 'http://127.0.0.1:8766/v1').rstrip('/')
    proxy_receipts = os.path.expanduser(ctx.get_config('proxy_receipts', '~/.local/share/omr/hermes-engine/receipts.jsonl'))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    turns, previous, displayed = OrderedDict(), OrderedDict(), OrderedDict()
    lock = threading.Lock()

    def journal(kind, session_id, **fields):
        try:
            config = os.path.expanduser(ctx.get_config('decide_config', '~/.local/share/omr/decide/decide.json'))
            directory = os.path.dirname(config)
            if not os.path.isdir(directory): return
            row = {'kind': kind, 'ts': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                   'session': str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:' + session_id)) if session_id else None, **fields}
            data = (json.dumps(row, ensure_ascii=False) + '\n').encode()
            fd = os.open(os.path.join(directory, 'usage.jsonl'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try: os.write(fd, data)
            finally: os.close(fd)
        except Exception:
            pass  # The journal must never affect routing.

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
        if ctx.get_config('log_selection', True) is not False and changed and model:
            logging.getLogger(__name__).info('OMR selected %s', model if effort is None else f'{model}; effort {effort}')

    def on_turn(session_id='', turn_id='', user_message=None, platform='', model='', is_first_turn=False, **_):
        """Runs once per turn with the text as typed, before memory and plugin context are added."""
        if platform in NOT_CHAT_PLATFORMS or ctx.session_source() not in CHAT_SOURCES or os.environ.get('HERMES_KANBAN_TASK'): return
        if ctx.fork_origin() or ctx.in_delegated_child(): return  # background review, side question, delegated agent
        if ctx.get_config('enabled', True) is False:
            with lock:
                turns.pop((session_id, turn_id), None)
                publish(session_id, None, None)
            return
        if isinstance(model, str) and model.startswith('omr/'):
            with lock: remember(turns, (session_id, turn_id), {'proxy': True})
            return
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

    def middleware(request, provider=None, session_id='', turn_id='', base_url='', **_):
        if not isinstance(request, dict): return None
        with lock:
            turn = turns.get((session_id, turn_id))
            if turn is None: return None
            if turn.get('proxy'):
                try:
                    headers = request.get('extra_headers')
                    if isinstance(base_url, str) and base_url.rstrip('/') == proxy_url and isinstance(headers, dict):
                        header = next((v for k, v in headers.items() if isinstance(k, str) and k.lower() == 'session_id'), None)
                        if isinstance(header, str) and header:
                            try: session = str(uuid.UUID(header))
                            except ValueError: session = str(uuid.uuid5(uuid.NAMESPACE_URL, 'omr-native-session:' + header))
                            turn['receipt_session'] = hashlib.sha256(session.encode()).hexdigest()[:16]
                except Exception: pass
                return None
            providers = {p.strip() for p in ctx.get_config('providers', DEFAULT_PROVIDERS).split(',') if p.strip()}
            if provider not in providers: return None
            if 'result' not in turn:
                turn['result'] = None  # a failure also holds for the whole turn: no model change halfway
                try: turn['result'] = decide(session_id, turn)
                except Exception:
                    journal('fallback', session_id)
                    logging.getLogger(__name__).warning('OMR decision unavailable; using session model')
                result = turn['result']
                selected = result['model'].removesuffix('[1m]') if result else None
                effort = result.get('effort') if result else None
                if result and effort is None:
                    extra = request.get('extra_body')
                    reasoning = extra.get('reasoning') if isinstance(extra, dict) else None
                    if isinstance(reasoning, dict) and reasoning.get('enabled') is not False:
                        effort = reasoning.get('effort')
                        if effort not in EFFORTS: effort = None
                turn['applied_effort'] = effort
                publish(session_id, selected, effort)
            result = turn['result']
        if result is None: return None
        new = dict(request)
        new['model'] = result['model']
        if str(request.get('model', '')).endswith('[1m]') and not new['model'].endswith('[1m]'): new['model'] += '[1m]'
        if result.get('effort') is not None:
            extra = dict(new['extra_body']) if isinstance(new.get('extra_body'), dict) else {}
            reasoning = dict(extra['reasoning']) if isinstance(extra.get('reasoning'), dict) else {}
            reasoning['effort'] = result['effort']
            if result['effort'] == 'none': reasoning['enabled'] = False
            extra['reasoning'] = reasoning
            new['extra_body'] = extra
        return {'request': new, 'source': 'omr-decide', 'reason': f"{result.get('route', '')} {result.get('rule', '')}"}

    def post_request(session_id='', turn_id='', started_at=None, usage=None, **_):
        try:
            with lock:
                turn = turns.get((session_id, turn_id))
                receipt_session = turn.get('receipt_session') if turn else None
                result = turn.get('result') if turn else None
                if result is not None and isinstance(usage, dict):
                    journal('usage', session_id, route=result.get('route'), model=result['model'].removesuffix('[1m]'),
                            effort=turn.get('applied_effort'), **{k: usage.get(k) for k in
                            ('input_tokens', 'output_tokens', 'cache_read_tokens', 'cache_write_tokens')})
            if not receipt_session or not isinstance(started_at, (int, float)): return
            deadline = time.monotonic() + 0.5
            while True:
                with open(proxy_receipts, 'rb') as f:
                    f.seek(0, os.SEEK_END)
                    offset = max(0, f.tell() - 256 * 1024)
                    f.seek(offset)
                    data = f.read(256 * 1024)
                if offset: data = data.partition(b'\n')[2]
                for line in reversed(data.splitlines()):
                    try: receipt = json.loads(line)
                    except (ValueError, UnicodeError): continue
                    if not isinstance(receipt, dict) or receipt.get('session') != receipt_session: continue
                    timestamp = receipt.get('timestamp')
                    if not isinstance(timestamp, (int, float)) or not timestamp >= started_at: continue
                    model = receipt.get('model_observed') or receipt.get('model_requested')
                    if not isinstance(model, str) or not model: return
                    effort = receipt.get('effort_transmitted')
                    if effort not in EFFORTS: effort = None
                    with lock:
                        if turns.get((session_id, turn_id)) is turn: publish(session_id, model, effort)
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0: return
                time.sleep(min(0.1, remaining))
        except Exception:
            pass

    ctx.register_hook('pre_llm_call', on_turn)
    ctx.register_hook('post_api_request', post_request)
    ctx.register_middleware('llm_request', middleware)
