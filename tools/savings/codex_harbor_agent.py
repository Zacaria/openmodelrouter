"""Harbor Codex agent isolated from container networks during execution."""

import json
import os
import subprocess

from tbench_agent import OmrCodex

PROMPT = (
    "Fix the issue below in this repository (the current directory). Its Python environment is active in Bash; "
    "there is no network. Change the source code so the issue is solved; hidden tests will check the result.\n\n"
)
DELEGATION = (
    "The reader subagent uses a small, fast, inexpensive model. Invoke it with spawn_agent using agent_type reader. "
    "Delegate investigation (find and explain relevant code and reproduce the bug) and verification "
    "(run relevant tests; report failures). Wait for its report. Make all repository source changes yourself. "
    "Launch independent subagents together. Ask for reports of at most 150 words with paths, line numbers and exact errors. "
    "Do not use task-list tools. Check facts yourself before relying on them.\n\n"
)


class DirectCodex(OmrCodex):
    async def run(self, instruction, environment, context):
        identity = await environment.exec(command="cat /etc/hostname")
        if identity.return_code != 0 or not identity.stdout or not identity.stdout.strip().isalnum():
            raise RuntimeError("Cannot identify container")
        container = identity.stdout.strip()
        networks = json.loads(
            subprocess.run(  # noqa: ASYNC221 -- inspect must finish before isolation starts
                ["docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", container],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        )
        disconnected = []
        try:
            for network, settings in networks.items():
                subprocess.run(["docker", "network", "disconnect", network, container], check=True, capture_output=True)  # noqa: ASYNC221 -- isolation must finish before the agent runs
                disconnected.append((network, settings))
            return await super().run(
                PROMPT + (DELEGATION if os.environ.get("BENCH_ARM") == "sol-luna" else "") + instruction,
                environment,
                context,
            )
        finally:
            errors = []
            for network, settings in disconnected:
                args = ["docker", "network", "connect"]
                for alias in settings.get("Aliases") or []:
                    if alias != container and all(c.isalnum() or c in "-_." for c in alias):
                        args += ["--alias", alias]
                proc = subprocess.run(args + [network, container], capture_output=True, check=False)  # noqa: ASYNC221 -- cleanup must finish even during cancellation
                if proc.returncode:
                    errors.append(network)
            if errors:
                raise RuntimeError("Could not reconnect container networks: " + ", ".join(errors))
