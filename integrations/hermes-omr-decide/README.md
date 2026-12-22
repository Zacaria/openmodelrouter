# OMR decide for Hermes

OMR selects a Claude model and effort once per turn; Hermes calls Claude directly. Tool-loop requests in the same turn reuse the decision. Only the text the user typed is sent to the loopback decision gateway.

Only chats are routed (Desktop, CLI, TUI, messaging). Kanban cards, crons, one-shot runs, delegated agents and background reviews keep their model, and so does a chat where a non-Opus model was picked by hand. A reply of 40 characters or less ("oui", "continue") and an automatic wake never go below the previous turn's route; when that route is unknown, for example after a gateway restart, the session model stays. The `[1m]` context suffix of the session model is kept.

The unified Desktop half is intended to display `OMR selected: <model> · effort: <effort>` above the composer, without popups or repeated transcript messages. This is the decision sent by Hermes, **not** proof of the model or effort actually used by the provider; an omitted effort is `unspecified`. It clears when the plugin falls back or on the next turn after the user selects a different model. The label is transient, scoped to the chat, and requires a current Desktop with the plugin enabled and its docked composer visible. It reappears on the next routed turn after a UI reload. No prompt or answer is included in the label event.

Selection changes are logged at INFO (if enabled), not displayed as chat text. Set `plugins.entries.omr-decide.settings.log_selection: false` to disable those log lines; failure warnings remain. The provider-proxy path (for example an OMR gateway on port 8766) is separate: this plugin does not yet display its `X-OMR-Model` or `X-OMR-Effort` response headers. Those headers name the selected model and transmitted effort, not provider-observed execution.

Do not map the selected model to `openai-model` for Codex. A local synthetic response to Codex CLI 0.167.0 with that header caused both a reroute notice and an unrelated high-risk cyber fallback warning. OMR therefore leaves that header unset; Codex has no verified native label integration here.

Install with `cp -r integrations/hermes-omr-decide ~/.hermes/plugins/omr-decide` and add `omr-decide` to the profile's `plugins.enabled`. In Desktop, rescan under Capabilities → Plugins and enable the desktop half separately. Desktop loads a local copy: if connected to a remote gateway, install the desktop half on the Desktop machine too. Remove it from `plugins.enabled` to disable the agent half. Optionally set `plugins.entries.omr-decide.settings.url` to a loopback HTTP endpoint; `providers` is a comma-separated list of provider IDs.

Copy `decide.example.json` to `decide.json` and replace `/path/to/s1d1-dac13b5` with the absolute path to the verified local s1d1 weights (paths are not shell-expanded). The example config is:

```json
{
  "routes": {
    "haiku": {"model": "claude-haiku-5-5", "effort": "low"},
    "sonnet": {"model": "claude-sonnet-5-6", "effort": "medium"},
    "opus": {"model": "claude-opus-5-6"}
  },
  "default_route": "haiku",
  "decision": {
    "type": "s1d1", "weights": "/path/to/s1d1-dac13b5",
    "bands": [[0.2, "haiku"], [0.625, "sonnet"]], "high_route": "opus"
  },
  "receipts": "decide-receipts.jsonl"
}
```

Run `uv run --no-project -p 3.13 --with-requirements requirements-s1d1.txt python -B omr.py serve --config decide.json --port 8767` from the repository root (s1d1 needs onnxruntime). The `fixed` and `command` deciders run with plain `python3`. If the gateway is unavailable or its decision is invalid, the plugin logs a warning and explicitly leaves the session's own model unchanged. Receipts contain metadata, not prompts.

To keep it running, put the config in `~/.local/share/omr/decide/decide.json` (absolute paths for `weights` and `receipts`), copy `deploy/omr-decide.service` to `~/.config/systemd/user/` and run `systemctl --user enable --now omr-decide`.
