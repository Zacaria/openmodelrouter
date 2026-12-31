import json  # noqa: N999 - Hermes loads this hyphenated plugin name
import logging
import os
import sys
from pathlib import Path

try:
    from omr_v2 import (
        BufferConfig,
        ContextBuffer,
        DelegationRouter,
        build_system_guidance,
        parse_routes,
    )
except ModuleNotFoundError as exc:
    if exc.name != "omr_v2":
        raise
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here if (here / "omr_v2").is_dir() else here.parents[1]))
    from omr_v2 import (
        BufferConfig,
        ContextBuffer,
        DelegationRouter,
        build_system_guidance,
        parse_routes,
    )

try:
    from agent.delegation_provider import DelegationProvider, DelegationRouteError
except ImportError:
    DelegationProvider = None
    DelegationRouteError = ValueError


def data_dir():
    try:
        from hermes_constants import get_hermes_home

        home = get_hermes_home()
    except ImportError:
        home = os.environ.get("HERMES_HOME", "~/.hermes")
    return Path(home).expanduser() / "plugin-data" / "omr-v2"


if DelegationProvider is not None:

    class OmrV2DelegationProvider(DelegationProvider):
        name = "omr_v2"
        display_name = "OMR v2"
        summary = "Route bounded delegated tasks using configured OMR routes."

        def router(self, config):
            settings = self.settings(config)
            return DelegationRouter(
                parse_routes(settings.get("routes", [])),
                settings.get("default_route", "auto"),
                telemetry_path=data_dir() / "delegation.jsonl",
            )

        def task_parameters(self, config):
            return {
                "route": {
                    "type": "string",
                    "enum": ["auto"] + [r.name for r in self.router(config).routes],
                    "description": "Delegation route.",
                }
            }

        def description(self, config):
            return self.router(config).tool_description()

        def route_task(self, task, config):
            router = self.router(config)
            try:
                decision = router.route(task.get("goal", ""), task.get("context", ""), task.get("route"))
            except ValueError as exc:
                raise DelegationRouteError(str(exc)) from exc
            return router.to_hermes_route(decision)
else:
    OmrV2DelegationProvider = None


CHAT_SOURCES = {"", "local", "cli", "tui", "gui", "desktop", "acp", "oneshot"}


def register(ctx):
    delegation_enabled = ctx.get_config("delegation_enabled", False)
    if delegation_enabled:
        if OmrV2DelegationProvider is None or not hasattr(ctx, "register_delegation_provider"):
            logging.getLogger(__name__).warning("OMR v2 delegation provider is unavailable in this Hermes version")
        else:
            ctx.register_delegation_provider(OmrV2DelegationProvider())
    buffer = None
    offered_sessions = set()

    def observe(request=None, session_id="", **_):
        # shortcut: collapsed server catalogs hide tool names; upgrade when Hermes exposes their contents.
        if "omr_buffer_query" in json.dumps((request or {}).get("tools") or [], default=str):
            offered_sessions.add(session_id)
        else:
            offered_sessions.discard(session_id)

    ctx.register_middleware("llm_request", observe)

    def get_buffer():
        nonlocal buffer
        if buffer is None:
            buffer = ContextBuffer(
                data_dir() / "buffers.sqlite3", BufferConfig(threshold_chars=ctx.get_config("threshold_chars", 2500))
            )
        return buffer

    def hook(tool_name="", args=None, result="", session_id="", conversation_id="", tool_call_id="", **_):
        if session_id not in offered_sessions or ctx.get_config("buffer_enabled", True) is False:
            return None
        # Nested RPC calls must return raw data to the calling script.
        if not tool_call_id:
            return None
        # Kanban workers and non-chat sources may not have the query tool.
        if os.environ.get("HERMES_KANBAN_TASK") or getattr(ctx, "session_source", lambda: "")() not in CHAT_SOURCES:
            return None
        # Forks and cron jobs may depend on exact tool output.
        if (
            getattr(ctx, "fork_origin", lambda: "")()
            or getattr(ctx, "current_cron_execution", lambda: None)() is not None
        ):
            return None
        # Only OMR delegation routes guarantee the buffer toolset in children.
        if ctx.in_delegated_child() and not ctx.get_config("delegation_enabled", False):
            return None
        try:
            summary, meta = get_buffer().intercept(tool_name, result, conversation_id or session_id)
            return summary if meta else None
        except Exception as exc:  # noqa: BLE001 - a buffer failure must not block the tool result
            logging.getLogger(__name__).warning("OMR buffer failed: %s", type(exc).__name__)
            return None

    def handle(args: dict, session_id: str = "", conversation_id: str = "") -> str:
        allowed = ("buffer_id", "query", "regex", "start_line", "end_line", "limit")
        return json.dumps(
            get_buffer().query(session_id=conversation_id or session_id, **{k: args[k] for k in allowed if k in args}),
            ensure_ascii=False,
        )

    description = "Query a buffered tool result by id, text, regex, or line range; use list to list buffers."
    schema = {
        "name": "omr_buffer_query",
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {
                "buffer_id": {"type": "string"},
                "query": {"type": "string"},
                "regex": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
                "limit": {"type": "integer"},
            },
            "required": ["buffer_id"],
        },
    }
    ctx.register_tool(name="omr_buffer_query", toolset="omr_v2", schema=schema, handler=handle, description=description)
    ctx.register_hook("transform_tool_result", hook)
    delegation_policy = ctx.get_config("delegation_policy", "balanced")

    def guidance(session_info):
        return build_system_guidance(
            [],
            ctx.get_config("buffer_enabled", True) is not False,
            delegation_enabled,
            ctx.in_delegated_child(),
            delegation_policy,
        )

    ctx.register_system_prompt_section(id="omr_v2_router", content=guidance, position="after_memory", max_chars=1800)
