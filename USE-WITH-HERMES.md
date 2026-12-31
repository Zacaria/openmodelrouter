# Use OMR with Hermes

`open-model-router` is a virtual model. The client asks for it; the decider picks the route and effort that serve the request. Three ways to use it with Hermes:

1. **Gateway service**: `omr.py` as a user service, with the routes you declare (sections 1 and 2).
2. **OMR modes in the model picker**: Economy, Balanced and Quality, served by the OMR Desktop engine on a ChatGPT subscription (section 3).
3. **Decision only**: Hermes asks OMR which model to use and calls the provider itself. See `integrations/hermes-omr-decide/README.md`.

Each request leaves one receipt (route, model, token usage) and no prompt text; `LANGFUSE.md` turns those receipts into dollar cost per route.

## 1. Install the gateway service (Linux, systemd)

`examples/hermes.json` declares one route, `local`: an Ollama on `127.0.0.1:11434` serving `omr-hermes-qwen3-4b:ctx8192`, chosen by a `fixed` decider. Create that model with `ollama create omr-hermes-qwen3-4b:ctx8192 -f examples/Modelfile`, or edit the route. Any other route (another host, model or effort) is one more entry in `routes`.

From a checkout of this repository:

```sh
./deploy/install-user-service.sh install
systemctl --user is-active omr          # active
ss -ltn | grep 8765                     # 127.0.0.1:8765 only
```

| Path                                    | Role                                                           |
| --------------------------------------- | -------------------------------------------------------------- |
| `~/.local/share/omr/omr.py`             | Router copy. Re-run `install` after updating the repo.         |
| `~/.local/share/omr/hermes.json`        | Config, seeded from `examples/hermes.json`, never overwritten. |
| `~/.local/share/omr/omr-receipts.jsonl` | Receipts, mode 0600.                                           |
| `~/.config/systemd/user/omr.service`    | Unit (`Restart=on-failure`, 256 MB cap).                       |

Restart with `systemctl --user restart omr`, read logs with `journalctl --user -u omr -n 20 --no-pager`. `./deploy/install-user-service.sh uninstall` removes the unit and keeps config and receipts. The service starts at login; for start at boot without a session, run `sudo loginctl enable-linger $USER` once.

## 2. One-off Hermes call (your Hermes config untouched)

```sh
mkdir -p /tmp/omr-probe && cd /tmp/omr-probe && echo "secret-word: heron-4821" > note.txt

hermes chat --ignore-user-config --ignore-rules \
  --provider custom --base-url http://127.0.0.1:8765/v1 --api-key none \
  -m open-model-router -t file --max-turns 6 -Q \
  -q "Read the file note.txt in the current directory using your file tool, then tell me the secret-word."
```

The output ends with `session_id: <id>`. Add `--resume <id>` with a new `-q` for a second turn in the same session. Read the receipts:

```sh
python3 -c "
import json
for l in open('$HOME/.local/share/omr/omr-receipts.jsonl'):
    r = json.loads(l); print(r['route'], r['model_observed'], r['usage'].get('prompt_tokens'), r['usage'].get('completion_tokens'), r['status'])"
```

Limits of the small local route:

- **Context 8192 tokens.** The Hermes prompt with the `file` toolset takes about 2,750 tokens (Hermes 0.23.2); each toolset added grows it. Past the window, Ollama truncates silently.
- **Small model (4B).** It handles a tool call and recalls its result. Multi-step coding or long reasoning calls for another route.
- **Chat protocol only** in `examples/hermes.json`. At start-up Hermes probes `GET /v1/models`, `/api/tags`, `/props` (404, no receipt) and `POST /api/show` (400, one `invalid_request` receipt without a route). Both are harmless.
- **No fallback.** If the backend is down, requests fail with an error; OMR never switches route silently.

## 3. OMR modes in the Hermes model picker

Hermes lists **Open Model Router → Economy, Balanced, Quality** (`omr/economy`, `omr/balanced`, `omr/quality`). Each message goes to the OMR Desktop engine, run headless, whose s1d1 decider picks `gpt-6-luna`, `gpt-6.1-terra` or `gpt-6.1-sol` on the ChatGPT subscription (`~/.codex/auth.json`), never below the mode's floor (Balanced: Terra or above, Quality: Sol).

| Piece                | Where                                                                                                                                                                                                                                                                                                                                                                                 |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Engine               | `tools/hermes_omr.py serve`, user service `deploy/omr-hermes.service` on `127.0.0.1:8766` (Responses). The unit expects this repository in `~/repos/openmodelrouter`; edit `ExecStart` otherwise. State, key and receipts: `~/.local/share/omr/hermes-engine/`. Python: `~/.local/share/omr/hermes-venv` with `requirements-s1d1.txt`. macOS: LaunchAgent template in `deploy/macos/` |
| Subscription adapter | `desktop/provider-runtime/omr-pi`, built with `npm ci && npx bun build.mjs` in that directory. Without it every subscription request fails with `request_failed` (`pi_ai_unavailable`)                                                                                                                                                                                                |
| Hermes               | `providers.omr` in `~/.hermes/config.yaml`, set with `hermes config set`: `api: http://127.0.0.1:8766/v1`, `transport: codex_responses`, `key_cmd: cat ~/.local/share/omr/hermes-engine/key`, `session_affinity_header: session_id`, `discover_models: false`, `default_model: omr/economy`, `models.omr/{economy,balanced,quality}.context_length: 272000`                           |

Replay the check after any change to OMR, Hermes or the subscription:

```bash
python3 -B tools/hermes_omr.py check
```

For each mode it runs two real `hermes chat` turns (read a file with the `file` tool, then recall it from memory in the same session) and exits 0 only if both answers are right and every request of the run left a completed receipt of that mode. A Hermes fallback answer leaves none, so it fails.

Limits:

- **Session routes.** The state directory also holds `sessions.json`: hashed session ID, route, effort and level, with no conversation content. Entries less than 7 days old are loaded at restart. A restart keeps running sessions on their route; if the model was removed or changed, continuation is refused.
- **Token read at start.** The engine reads `~/.codex/auth.json` at start and again when the copied token expires; it never rotates the refresh token. If that file is expired too, requests fail with `subscription_expired`: run `codex login`.
- **Models and thresholds can be changed.** An optional `settings.json` in the state directory replaces the three models, their prices, the two score cuts and the reasoning mode; the engine reads it at start. The OMR page of `integrations/hermes-omr-decide` writes it.
- **Reasoning effort does not filter models.** `harness` forwards the client effort unchanged. In `decider` mode s1d1 maps its complexity score to minimal/low/medium/high using `desktop_managed.EFFORT_TIERS`; the pi catalog clamps it to the chosen Codex model's supported efforts. Deciders without an effort output forward the agent's effort (`effort_source: harness`). Select with `tools/hermes_omr.py serve --reasoning-effort harness|decider`.
- **Images.** The generated subscription ladder declares image input for the exact `gpt-6-luna`, `gpt-6.1-terra` and `gpt-6.1-sol` IDs ([OpenAI model catalog](https://developers.openai.com/api/docs/models)). Custom unknown IDs are not assumed capable. The pi-ai bridge accepts user-message Chat `image_url` and Responses `input_image` base64 data URLs for PNG, JPEG, GIF and WebP; in those message blocks, remote URLs, file IDs, other formats and non-auto detail are refused. Native Codex's other passthrough item types retain their existing contract. The gateway's 32 MiB request limit still applies. Images never go to the classifier or receipts; image-only turns use a fixed quality fallback. The provider receives the image. Desktop direct routes require an explicit image declaration. Synthetic loopback transport is tested; subscription image inference has not been qualified live.
- **No local route.** This engine has the subscription only; local models stay on the gateway service (section 1).
