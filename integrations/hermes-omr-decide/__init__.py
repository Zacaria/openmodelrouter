"""Choose models locally; Hermes calls the selected provider directly."""  # noqa: N999 - Hermes loads this hyphenated plugin name

import copy
import hashlib
import importlib.util
import json
import logging
import os
import re
import threading
import time
import urllib.request
import uuid
from collections import OrderedDict
from datetime import UTC, datetime, timezone  # noqa: F401 - preserve module export
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:8767/v1/decide"
DEFAULT_PROVIDERS = "claude-subscription-directsdk-experimental"
# Kanban workers run with platform 'cli', so the session source has to be checked too. '' is a messaging chat.
NOT_CHAT_PLATFORMS = {"", "cron", "kanban", "subagent"}
CHAT_SOURCES = {"", "local", "cli", "tui", "gui", "desktop", "acp"}
# "oui", "continue": the score of the text alone says nothing about the work it starts.
SHORT_REPLY = 40
EFFORTS = (None, "none", "low", "medium", "high", "xhigh", "max")
_grid_spec = importlib.util.spec_from_file_location(
    "omr_panel_grid", os.path.join(os.path.dirname(__file__), "dashboard", "omr_panel_grid.py")
)
_grid = importlib.util.module_from_spec(_grid_spec)
_grid_spec.loader.exec_module(_grid)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def register(ctx):
    url = ctx.get_config("url", DEFAULT_URL)
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "::1", "localhost")
        or parsed.username
        or parsed.password
    ):
        raise ValueError("OMR decide URL must be loopback HTTP")
    proxy_url = ctx.get_config("proxy_url", "http://127.0.0.1:8766/v1").rstrip("/")
    proxy_receipts = os.path.expanduser(
        ctx.get_config("proxy_receipts", "~/.local/share/omr/hermes-engine/receipts.jsonl")
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    turns, previous, displayed = OrderedDict(), OrderedDict(), OrderedDict()
    lock = threading.Lock()

    def journal(kind, session_id, **fields):
        try:
            config = os.path.expanduser(ctx.get_config("decide_config", "~/.local/share/omr/decide/decide.json"))
            directory = os.path.dirname(config)
            if not os.path.isdir(directory):
                return
            row = {
                "kind": kind,
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "session": str(uuid.uuid5(uuid.NAMESPACE_URL, "omr-native-session:" + session_id))
                if session_id
                else None,
                **fields,
            }
            data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
            fd = os.open(os.path.join(directory, "usage.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, data)
            finally:
                os.close(fd)
        except Exception:  # noqa: BLE001, S110 - journaling must not interrupt routing
            pass  # The journal must never affect routing.

    def remember(store, key, value):
        store[key] = value
        store.move_to_end(key)
        if len(store) > 256:
            store.popitem(last=False)

    def publish(session_id, model, effort):
        if not session_id:
            return
        if model is not None:
            model = "".join(c if c.isascii() and (c.isalnum() or c in "-._/:+[]") else "?" for c in model)
        value = (model, effort)
        changed = displayed.get(session_id) != value
        if changed:
            remember(displayed, session_id, value)
        payload = {"model": model, "effort": effort}
        try:
            emitter = getattr(ctx, "emit_to_session", None)
            if emitter:
                emitter(session_id, "selection", payload)
        except Exception:  # noqa: BLE001, S110 - display failures must not interrupt routing
            pass  # A display failure must never affect routing.
        if ctx.get_config("log_selection", True) is not False and changed and model:
            logging.getLogger(__name__).info(
                "OMR selected %s", model if effort is None else f"{model}; effort {effort}"
            )

    def on_turn(session_id="", turn_id="", user_message=None, platform="", model="", is_first_turn=False, **_):
        """Runs once per turn with the text as typed, before memory and plugin context are added."""
        if (
            platform in NOT_CHAT_PLATFORMS
            or ctx.session_source() not in CHAT_SOURCES
            or os.environ.get("HERMES_KANBAN_TASK")
        ):
            return
        if ctx.fork_origin() or ctx.in_delegated_child():
            return  # background review, side question, delegated agent
        if ctx.get_config("enabled", True) is False:
            with lock:
                turns.pop((session_id, turn_id), None)
                publish(session_id, None, None)
            return
        if isinstance(model, str) and model.startswith("omr/"):
            with lock:
                remember(turns, (session_id, turn_id), {"proxy": True})
            return
        if "opus" not in (model or ""):  # another model was picked by hand for this chat
            with lock:
                publish(session_id, None, None)
            return
        if isinstance(user_message, list):
            user_message = "\n".join(
                part["text"]
                for part in user_message
                if isinstance(part, dict)
                and part.get("type") in ("text", "input_text")
                and isinstance(part.get("text"), str)
            )
        if not isinstance(user_message, str) or not user_message.strip():
            return
        with lock:
            remember(
                turns,
                (session_id, turn_id),
                {
                    "prompt": user_message.encode("utf-8")[:16000].decode("utf-8", "ignore"),
                    "first": is_first_turn,
                    "follows": len(user_message.strip()) <= SHORT_REPLY or ctx.turn_origin() is not None,
                },
            )

    def decide(session_id, turn):
        last = previous.get(session_id)
        if turn["follows"] and last is None and not turn["first"]:
            return None  # after a restart: keep the session model
        headers = {"Content-Type": "application/json"}
        if session_id:
            headers["X-OMR-Session"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "omr-native-session:" + session_id))
        req = urllib.request.Request(url, json.dumps({"prompt": turn["prompt"]}).encode(), headers)
        with opener.open(req, timeout=5) as response:
            result = json.load(response)
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("model"), str)
            or not 1 <= len(result["model"]) <= 256
            or result.get("effort") not in EFFORTS
        ):
            raise ValueError("invalid decision")
        turn["decision"] = result
        if turn["follows"] and last is not None and (result.get("score") or 0) < (last.get("score") or 0):
            result = last
        remember(previous, session_id, result)
        return result

    def reasoning_for(request, effort):
        extra = request.get("extra_body")
        reasoning = extra.get("reasoning") if isinstance(extra, dict) else None
        reasoning = dict(reasoning) if isinstance(reasoning, dict) else {}
        if effort is not None:
            reasoning["effort"] = effort
            if effort == "none":
                reasoning["enabled"] = False
        return reasoning

    def resolved_effort(choice, reasoning):
        effort = choice.get("effort") if choice else None
        if effort is None and reasoning.get("enabled") is not False:
            effort = reasoning.get("effort")
            if effort not in EFFORTS:
                effort = None
        return effort

    def middleware(request, provider=None, session_id="", turn_id="", base_url="", **_):
        if not isinstance(request, dict):
            return None
        with lock:
            turn = turns.get((session_id, turn_id))
            if turn is None:
                return None
            if turn.get("proxy"):
                try:
                    headers = request.get("extra_headers")
                    if isinstance(base_url, str) and base_url.rstrip("/") == proxy_url and isinstance(headers, dict):
                        header = next(
                            (v for k, v in headers.items() if isinstance(k, str) and k.lower() == "session_id"), None
                        )
                        if isinstance(header, str) and header:
                            try:
                                session = str(uuid.UUID(header))
                            except ValueError:
                                session = str(uuid.uuid5(uuid.NAMESPACE_URL, "omr-native-session:" + header))
                            turn["receipt_session"] = hashlib.sha256(session.encode()).hexdigest()[:16]
                except Exception:  # noqa: BLE001, S110 - receipt metadata is optional
                    pass
                return None
            providers = {p.strip() for p in ctx.get_config("providers", DEFAULT_PROVIDERS).split(",") if p.strip()}
            if provider not in providers:
                return None
            if "result" not in turn:
                turn["result"] = None  # a failure also holds for the whole turn: no model change halfway
                try:
                    turn["result"] = decide(session_id, turn)
                except Exception:  # noqa: BLE001 - any decision failure preserves the session model
                    journal("fallback", session_id)
                    logging.getLogger(__name__).warning("OMR decision unavailable; using session model")
                result = turn["result"]
                grid = None
                if result:
                    try:
                        grid = _grid.load_grid(ctx.get_config("grid", "~/.hermes/routing-grid.json"))
                    except ValueError:
                        logging.getLogger(__name__).warning("OMR routing grid invalid; using OMR choice")
                turn["cell"] = grid.get(result.get("route")) if grid and result else None
                cell = turn["cell"]
                choice = cell or result
                selected = choice["model"].removesuffix("[1m]") if choice else None
                effort = choice.get("effort") if choice else None
                decision = turn.get("decision")
                if (
                    decision
                    and decision.get("request_id")
                    and choice
                    and (selected, choice.get("effort"))
                    != (decision["model"].removesuffix("[1m]"), decision.get("effort"))
                ):
                    journal(
                        "choice",
                        session_id,
                        request_id=decision["request_id"],
                        route=result.get("route"),
                        model=selected,
                        effort=choice.get("effort"),
                    )
                turn["chat_reasoning"] = reasoning_for(request, None)
                effort = resolved_effort(choice, turn["chat_reasoning"]) if result else None
                turn["applied_model"] = selected
                turn["applied_effort"] = effort
                publish(session_id, selected, effort)
            result = turn["result"]
            cell = turn.get("cell")
            selected_result = cell if cell and cell["provider"] == provider and not turn.get("failed") else result
        if result is None:
            return None
        new = dict(request)
        new["model"] = selected_result["model"]
        if str(request.get("model", "")).endswith("[1m]") and not new["model"].endswith("[1m]"):
            new["model"] += "[1m]"
        if selected_result.get("effort") is not None:
            extra = dict(new["extra_body"]) if isinstance(new.get("extra_body"), dict) else {}
            extra["reasoning"] = reasoning_for(new, selected_result["effort"])
            new["extra_body"] = extra
        return {"request": new, "source": "omr-decide", "reason": f"{result.get('route', '')} {result.get('rule', '')}"}

    def execution(request, next_call, session_id="", turn_id="", provider="", api_mode="", **_):
        with lock:
            turn = turns.get((session_id, turn_id))
            providers = {p.strip() for p in ctx.get_config("providers", DEFAULT_PROVIDERS).split(",") if p.strip()}
            cell = turn.get("cell") if turn else None
            concerned = bool(
                ctx.get_config("enabled", True) is not False
                and turn
                and not turn.get("proxy")
                and turn.get("result")
                and cell
                and provider in providers
                and cell["provider"] != provider
                and not turn.get("failed")
            )
        if not concerned:
            return next_call(request)
        try:
            if api_mode not in ("", "chat_completions"):
                raise ValueError("unsupported API mode")
            from agent.auxiliary_client import resolve_provider_client

            client, _ = resolve_provider_client(cell["provider"], cell["model"])
            if client is None:
                raise ValueError("provider unavailable")
            messages = copy.deepcopy(request.get("messages"))
            for message in messages:
                if (
                    isinstance(message, dict)
                    and message.get("role") == "system"
                    and isinstance(message.get("content"), str)
                ):
                    for key, value in (("Model", cell["model"]), ("Provider", cell["provider"])):
                        matches = list(re.finditer(r"(?m)^" + key + r": .*$", message["content"]))
                        if matches:
                            match = matches[-1]
                            message["content"] = (
                                message["content"][: match.start()]
                                + key
                                + ": "
                                + value
                                + message["content"][match.end() :]
                            )
            reasoning = reasoning_for({"extra_body": {"reasoning": turn["chat_reasoning"]}}, cell["effort"])
            kwargs = {
                "model": cell["model"],
                "messages": messages,
                "extra_body": {"reasoning": reasoning},
                "timeout": 600,
            }
            if "tools" in request:
                kwargs["tools"] = request["tools"]
            if type(client).__name__ == "CodexAuxiliaryClient":
                kwargs["no_progress_timeout"] = 300
            response = client.chat.completions.create(**kwargs)
        except InterruptedError:
            return next_call(request)
        except Exception as exc:  # noqa: BLE001 - provider failures fall back to the session model
            with lock:
                turn["failed"] = True
                result = turn["result"]
                effort = resolved_effort(result, turn["chat_reasoning"])
                turn["applied_model"] = result["model"].removesuffix("[1m]")
                turn["applied_effort"] = effort
                publish(session_id, turn["applied_model"], effort)
                decision = turn.get("decision")
                if decision and decision.get("request_id"):
                    journal(
                        "choice",
                        session_id,
                        request_id=decision["request_id"],
                        route=result.get("route"),
                        model=turn["applied_model"],
                        effort=result.get("effort"),
                    )
                journal("fallback", session_id, reason="provider")
                logging.getLogger(__name__).warning("OMR provider %s failed: %s", cell["provider"], type(exc).__name__)
            return next_call(request)
        try:
            usage = getattr(response, "usage", None)
            try:
                from agent.aux_accounting import record_aux_usage

                record_aux_usage(response, "omr_chat", provider=cell["provider"])
            except Exception:  # noqa: BLE001, S110 - accounting must not interrupt a response
                pass
            if usage is not None:
                details = getattr(usage, "prompt_tokens_details", None)
                cached = getattr(details, "cached_tokens", None)
                prompt = getattr(usage, "prompt_tokens", None)
                journal(
                    "usage",
                    session_id,
                    route=turn["result"].get("route"),
                    model=cell["model"],
                    effort=turn["applied_effort"],
                    input_tokens=prompt - cached if prompt is not None and cached is not None else prompt,
                    output_tokens=getattr(usage, "completion_tokens", None),
                    cache_read_tokens=cached,
                    cache_write_tokens=None,
                )
                response.usage = None
        except Exception:  # noqa: BLE001, S110 - usage metadata must not interrupt a response
            pass
        return response

    def post_request(session_id="", turn_id="", started_at=None, usage=None, **_):
        try:
            with lock:
                turn = turns.get((session_id, turn_id))
                receipt_session = turn.get("receipt_session") if turn else None
                result = turn.get("result") if turn else None
                if result is not None and isinstance(usage, dict):
                    journal(
                        "usage",
                        session_id,
                        route=result.get("route"),
                        model=turn.get("applied_model"),
                        effort=turn.get("applied_effort"),
                        **{
                            k: usage.get(k)
                            for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
                        },
                    )
            if not receipt_session or not isinstance(started_at, (int, float)):
                return
            deadline = time.monotonic() + 0.5
            while True:
                with open(proxy_receipts, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    offset = max(0, f.tell() - 256 * 1024)
                    f.seek(offset)
                    data = f.read(256 * 1024)
                if offset:
                    data = data.partition(b"\n")[2]
                for line in reversed(data.splitlines()):
                    try:
                        receipt = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(receipt, dict) or receipt.get("session") != receipt_session:
                        continue
                    timestamp = receipt.get("timestamp")
                    if not isinstance(timestamp, (int, float)) or not timestamp >= started_at:
                        continue
                    model = receipt.get("model_observed") or receipt.get("model_requested")
                    if not isinstance(model, str) or not model:
                        return
                    effort = receipt.get("effort_transmitted")
                    if effort not in EFFORTS:
                        effort = None
                    with lock:
                        if turns.get((session_id, turn_id)) is turn:
                            publish(session_id, model, effort)
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                time.sleep(min(0.1, remaining))
        except Exception:  # noqa: BLE001, S110 - post-request telemetry is best effort
            pass

    ctx.register_hook("pre_llm_call", on_turn)
    ctx.register_hook("post_api_request", post_request)
    ctx.register_middleware("llm_request", middleware)
    ctx.register_middleware("llm_execution", execution)
