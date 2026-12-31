"""Run the SDD Claude Code agent through the Harbor loopback bridge."""

import os

from sdd.agents import SddClaudeCode
from tbench_agent import Bridged


class OmrSddClaudeCode(Bridged, SddClaudeCode):
    def _model(self):
        return self.model_name or ""

    async def prepare(self, environment, cid):
        await super().prepare(environment, cid)
        self._env["ANTHROPIC_CUSTOM_HEADERS"] = "X-OMR-Bench-Key: " + os.environ["OMR_SDD_BENCH_KEY"]

    def baseline_env(self, n):
        port = os.environ["OMR_TBENCH_PORT"]
        model = self._model()
        env = {
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
            "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
            "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
            "CLAUDE_CODE_SUBAGENT_MODEL": model,
            "CLAUDE_CODE_EFFORT_LEVEL": "medium",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        return (
            super().baseline_env(n)
            + ["-e", "ANTHROPIC_CUSTOM_HEADERS"]
            + [part for k, v in env.items() for part in ("-e", f"{k}={v}")]
        )
