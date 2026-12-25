import json
import logging
import os
from pathlib import Path
import sys

try:
    from omr_v2 import BufferConfig, ContextBuffer, DelegationRouter, parse_routes, build_system_guidance
except ModuleNotFoundError as exc:
    if exc.name != 'omr_v2':
        raise
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here if (here / 'omr_v2').is_dir() else here.parents[1]))
    from omr_v2 import BufferConfig, ContextBuffer, DelegationRouter, parse_routes, build_system_guidance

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
        home = os.environ.get('HERMES_HOME', '~/.hermes')
    return Path(home).expanduser() / 'plugin-data' / 'omr-v2'


if DelegationProvider is not None:
    class OmrV2DelegationProvider(DelegationProvider):
        name = 'omr_v2'
        display_name = 'OMR v2'
        summary = 'Route bounded delegated tasks using configured OMR routes.'

        def router(self, config):
            settings = self.settings(config)
            return DelegationRouter(
                parse_routes(settings.get('routes', [])),
                settings.get('default_route', 'auto'),
                telemetry_path=data_dir() / 'delegation.jsonl',
            )

        def task_parameters(self, config):
            return {'route': {'type': 'string', 'enum': ['auto'] + [r.name for r in self.router(config).routes], 'description': 'Delegation route.'}}

        def description(self, config):
            return self.router(config).tool_description()

        def route_task(self, task, config):
            router = self.router(config)
            try:
                decision = router.route(task.get('goal', ''), task.get('context', ''), task.get('route'))
            except ValueError as exc:
                raise DelegationRouteError(str(exc)) from exc
            return router.to_hermes_route(decision)
else:
    OmrV2DelegationProvider = None


def register(ctx):
    buffer_enabled = ctx.get_config('buffer_enabled', True)
    delegation_enabled = ctx.get_config('delegation_enabled', True)
    if delegation_enabled:
        if OmrV2DelegationProvider is None or not hasattr(ctx, 'register_delegation_provider'):
            logging.getLogger(__name__).warning('OMR v2 delegation provider is unavailable in this Hermes version')
        else:
            ctx.register_delegation_provider(OmrV2DelegationProvider())
    if buffer_enabled:
        buffer = ContextBuffer(data_dir() / 'buffers.sqlite3', BufferConfig(threshold_chars=ctx.get_config('threshold_chars', 2500)))

        def hook(tool_name='', args=None, result='', session_id='', **_):
            summary, meta = buffer.intercept(tool_name, result, session_id)
            return summary if meta else None

        def handle(args: dict, session_id: str = '') -> str:
            allowed = ('buffer_id', 'query', 'regex', 'start_line', 'end_line', 'limit')
            return json.dumps(buffer.query(session_id=session_id, **{k: args[k] for k in allowed if k in args}), ensure_ascii=False)

        description = 'Query a buffered tool result by id, text, regex, or line range; use list to list buffers.'
        schema = {'name': 'omr_buffer_query', 'description': description, 'parameters': {'type': 'object', 'properties': {'buffer_id': {'type': 'string'}, 'query': {'type': 'string'}, 'regex': {'type': 'string'}, 'start_line': {'type': 'integer'}, 'end_line': {'type': 'integer'}, 'limit': {'type': 'integer'}}, 'required': ['buffer_id']}}
        ctx.register_tool(name='omr_buffer_query', toolset='omr_v2', schema=schema, handler=handle, description=description)
        ctx.register_hook('transform_tool_result', hook)
    delegation_policy = ctx.get_config('delegation_policy', 'balanced')
    def guidance(session_info):
        return build_system_guidance([], buffer_enabled, delegation_enabled, ctx.in_delegated_child(), delegation_policy)
    ctx.register_system_prompt_section(id='omr_v2_router', content=guidance, position='after_memory', max_chars=1800)
