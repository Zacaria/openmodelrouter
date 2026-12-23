# OMR decide for Hermes

OMR selects a Claude model and effort once per turn; Hermes calls Claude directly. Tool-loop requests in the same turn reuse the decision. Only the text the user typed is sent to the loopback decision gateway.

Only chats are routed (Desktop, CLI, TUI, messaging). Kanban cards, crons, one-shot runs, delegated agents and background reviews keep their model, and so does a chat where a non-Opus model was picked by hand. A reply of 40 characters or less ("oui", "continue") and an automatic wake never go below the previous turn's route; when that route is unknown, for example after a gateway restart, the session model stays. The `[1m]` context suffix of the session model is kept.

In Desktop, the label sits above the composer. It shows `claude-opus-5-6 · high`, or just the model when effort is unknown. For decided chats it shows OMR's choice, not proof of what the provider ran. For proxy chats it shows the receipt's observed model, or its requested model if none was observed, and the transmitted effort. No prompt or answer is included.

The label changes when a new selection arrives. Identical turns add nothing to the chat. A hand-picked non-Opus model clears it on the next turn. If a proxy receipt is missing, the previous label stays. The label is transient and scoped to the chat. After a UI reload it returns on the next routed turn. Hermes offers no between-turns spot that avoids writing the chat history, so the label uses the composer overlay.

## OMR page

The plugin adds an **OMR** page to the Hermes dashboard (`/omr`) and to the Desktop sidebar, in French, with the host theme:

- **Vue d'ensemble**: requests, API-equivalent cost and gap with Opus, decision latency, errors and fallbacks, tokens and cache, models, efforts, modes, reasons, services.
- **Décisions**: every choice, filterable, without any prompt.
- **Réglages**: turn chat routing on or off, model and effort per level, difficulty thresholds previewed on past decisions, the models behind `omr/economy|balanced|quality`, the default mode, and undo. An (i) next to each setting says what it acts on, what it leaves alone and when it takes effect.

A missing measure reads « non mesuré », never 0. Saving restarts only `omr-decide.service` or `omr-hermes.service`; the second one waits until no OMR request is running. Data sources, API and rules: `PANEL.md`. Token use of routed chats goes to `usage.jsonl` next to `decide.json` (metadata only).

Hermes loads the page's API at its first request after the install. When it answers 404 instead, the page says so and a Hermes restart loads it.

The interface is written in `src/` (plus `desktop/label.js` for the chat label). `python3 scripts/build.py` generates `dashboard/dist/` and `desktop/plugin.js`; `--check` fails when they are out of date. Browser tests: `node tests-ui/<name>.mjs`, with the four variables named at the top of `tests-ui/lib.mjs`.

## Settings

Selection changes are logged at INFO (if enabled), not displayed as chat text. Set `plugins.entries.omr-decide.settings.log_selection: false` to disable those log lines; failure warnings remain. `enabled: false` leaves every chat on its own model; `decide_config` names the gateway config the page edits (default `~/.local/share/omr/decide/decide.json`). Set `proxy_url` to the proxy base URL (default `http://127.0.0.1:8766/v1`) and `proxy_receipts` to its local receipts file (default `~/.local/share/omr/hermes-engine/receipts.jsonl`).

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
