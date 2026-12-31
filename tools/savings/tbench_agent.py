"""Any Harbor agent, reaching OMR on the host through a mounted Unix socket.

OMR listens on 127.0.0.1 of the host only. tbench.py and tools/harbor_omr.py mount, read-only:
  /omr        a directory holding omr.sock, a socket that forwards to OMR;
  /omr-node   the host's Node, only to run the forwarder below;
  /omr-bin/*  optional prebuilt agent binaries (Claude Code, OpenCode), linked into /usr/local/bin before Harbor's own
              install, which then finds the agent and skips apt + npm (they overran Harbor's setup timeout here);
  /omr-codex  (OmrCodex) the host's Codex CLI, static musl build with its bundled rg;
  the host's Hermes checkout and its Python (OmrHermes), at their own paths.
Before the agent runs, a Node forwarder 127.0.0.1:PORT -> /omr/omr.sock (PORT = the engine's own port, because the
engine checks the Host header) starts inside the task container. The subscription login never enters the container:
the agent only gets the engine's local key.

Import paths: `tbench_agent:OmrCodex`, `OmrHermes`, `OmrOpenCode`, or `tbench_agent:<harbor agent name>` (for example
`tbench_agent:goose`) for any other built-in Harbor agent, wrapped unchanged apart from the two steps above.
"""

import os
import uuid

from harbor.agents.factory import AgentFactory
from harbor.agents.installed.codex import Codex
from harbor.agents.installed.hermes import Hermes
from harbor.agents.installed.opencode import OpenCode
from harbor.models.agent.name import AgentName
from harbor.utils.import_path import import_class

PORT = int(os.environ["OMR_TBENCH_PORT"])
FORWARD = (
    "const n=require('net');n.createServer(c=>{const u=n.connect('/omr/omr.sock');c.pipe(u);u.pipe(c);"
    "c.on('error',()=>u.destroy());u.on('error',()=>c.destroy())}).listen(" + str(PORT) + ",'127.0.0.1')"
)
START = (
    f'(setsid nohup /omr-node/bin/node -e "{FORWARD}" >/dev/null 2>&1 &); '
    f"for i in $(seq 100); do (exec 3<>/dev/tcp/127.0.0.1/{PORT}) 2>/dev/null && exit 0; sleep 0.1; done; "
    "echo 'OMR forwarder did not start' >&2; exit 1"
)


class Bridged:
    async def install(self, environment):
        await self.exec_as_root(
            environment, command=('for f in /omr-bin/*; do [ -e "$f" ] && ln -sf "$f" /usr/local/bin/; done; true')
        )
        return await super().install(environment)

    async def run(self, instruction, environment, context):
        await self.exec_as_root(environment, command=START)
        return await super().run(instruction, environment, context)


class OmrCodex(Bridged, Codex):
    """Installing Codex through apt + nvm + npm took over seven minutes per container on this VM: mount it instead."""

    async def install(self, environment):
        await self.exec_as_root(
            environment,
            command=(
                "ln -sf /omr-codex/bin/codex /usr/local/bin/codex && "
                "{ command -v rg >/dev/null || ln -sf /omr-codex/codex-path/rg /usr/local/bin/rg; } && codex --version"
            ),
        )


class OmrHermes(Bridged, Hermes):
    """Harbor's custom Hermes profile, plus the session header OMR uses for continuity (USE-WITH-HERMES.md §4).

    The host's Hermes checkout and its managed CPython are mounted read-only at their own paths (harbor_omr.py):
    install.sh takes 6-10 minutes per container. HERMES_HOME stays /tmp/hermes, so no host config or secret is read.
    """

    async def install(self, environment):
        hermes = os.environ["OMR_HERMES_DIR"] + "/venv/bin/hermes"
        await self.exec_as_root(environment, command=f"ln -sf {hermes} /usr/local/bin/hermes && hermes --version")

    def get_version_command(self):
        return "hermes --version | head -1"

    @staticmethod
    def _build_config_yaml(model, max_turns=None, *, connection=None):
        import yaml

        config = yaml.safe_load(Hermes._build_config_yaml(model, max_turns, connection=connection))
        for profile in config.get("custom_providers", []):
            profile["session_affinity_header"] = "session_id"
        return yaml.dump(config, default_flow_style=False)


class OmrOpenCode(Bridged, OpenCode):
    """OpenCode sends no session header; OMR refuses a tool continuation it cannot tie to a session. One UUID per
    trial (one OpenCode conversation) goes in the provider's `session_id` header."""

    def __init__(self, *args, opencode_config=None, **kwargs):
        provider = (kwargs.get("model_name") or "omr/").split("/")[0]
        session = {"provider": {provider: {"options": {"headers": {"session_id": str(uuid.uuid4())}}}}}
        super().__init__(*args, opencode_config=OpenCode._deep_merge(session, opencode_config or {}), **kwargs)


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    try:
        base = import_class(AgentFactory._AGENT_MAP[AgentName(name)])
    except (KeyError, ValueError) as exc:
        raise AttributeError(name) from exc
    return type(f"Omr{base.__name__}", (Bridged, base), {"__module__": __name__})
