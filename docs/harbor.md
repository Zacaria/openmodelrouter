# Harbor harnesses on OMR

```bash
python3 -B tools/harbor_omr.py                      # every harness × economy, balanced, quality
python3 -B tools/harbor_omr.py --harness hermes --modes economy --tasks fix-git
```

Runs each Harbor agent inside Harbor's Docker task containers against `omr/economy`, `omr/balanced` and `omr/quality`, then prints one row per harness × mode: `pass`, `fail` or `unsupported`, the reward, completed/total OMR requests, the models OMR served, the size of the candidate list and the reason. Results also land in `~/.cache/omr-harbor/jobs/summary.json`. A full run takes about 8 minutes on the VM (one `fix-git` trial per harness × mode, modes in parallel).

A cell passes when every task scored 1 **and** every OMR receipt of that mode written during the job is `completed` (same rule as `tools/hermes_omr.py check`). An agent that falls back to another provider leaves no receipt and fails.

## How it is wired

| Piece            | What                                                                                                                                                                                                                                                                                                                                   |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Engine           | `tools/hermes_omr.py serve --state ~/.local/share/omr/harbor-engine --port 8767`: headless OMR Desktop, s1d1 decider over `gpt-6-luna` / `gpt-6.1-terra` / `gpt-6.1-sol` on the ChatGPT subscription. Routes speak Responses, Chat Completions and Anthropic Messages (pi-ai adapter, `desktop/provider-runtime/omr-pi` must be built) |
| Container access | `socat` serves `STATE/sock/omr.sock`, mounted read-only at `/omr`. `tools/savings/tbench_agent.py` starts a Node forwarder `127.0.0.1:8767 → /omr/omr.sock` in the container before the agent runs. Only the engine's local key enters the container; the subscription login stays on the host                                         |
| Agent install    | Binaries come from the host, mounted read-only, because apt + npm installs overran Harbor's setup timeout: Codex (`/omr-codex`), Hermes (checkout and its Python at their own paths), Claude Code and OpenCode (`/omr-bin/*`, OpenCode fetched once from npm `opencode-linux-x64`). Goose and Aider use Harbor's own install           |
| Verifiers        | `tools/savings/release_cache.py` on `172.17.0.1:47655` serves the `uv`/Python downloads (started automatically)                                                                                                                                                                                                                        |

Per-harness settings live in `harnesses()` in `tools/harbor_omr.py`:

- **hermes**: `OmrHermes`, Harbor's custom provider with `transport: codex_responses` plus `session_affinity_header: session_id` (as in `USE-WITH-HERMES.md` §3).
- **codex**: `OmrCodex`, provider `omr_desktop` with `wire_api: responses`.
- **claude-code**: Anthropic Messages at the engine root. The key is passed as `ANTHROPIC_AUTH_TOKEN`, so Claude Code sends it as a Bearer token; OMR does not accept `x-api-key`. OMR keys the session on `X-Claude-Code-Session-Id`.
- **opencode**: `OmrOpenCode` adds one `session_id` header per trial. Without it OMR refuses every tool continuation (`continuity_route_unavailable`).
- **goose**, **aider**: Chat Completions, wrapped unchanged. OMR keys Goose's session on its `agent-session-id` header.
- **gemini-cli**: unsupported. Harbor's agent only speaks Google `generateContent`.

`--trace FILE` writes the raw requests through the socket to FILE and the raw responses to `FILE.out` (`socat -r/-R`, bodies byte for byte). Headers carry the local key: write it to a private scratch file and delete it after use.

## Result, 2026-11-19 (`fix-git`, one trial per cell)

Measured before the reasoning-effort setting: the client effort still filtered the candidates, hence 2 for Hermes and 1 for Claude Code.

| Harness     | Economy     | Balanced    | Quality     | Served (E / B / Q)  | Candidates | Why it fails                                                                                                                            |
| ----------- | ----------- | ----------- | ----------- | ------------------- | ---------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| hermes      | pass        | pass        | pass        | Terra / Terra / Sol | 2          |                                                                                                                                         |
| codex       | pass        | pass        | pass        | Terra / Terra / Sol | 3          |                                                                                                                                         |
| opencode    | pass        | pass        | pass        | Terra / Terra / Sol | 3          |                                                                                                                                         |
| claude-code | pass        | pass        | pass        | Sol / Sol / Sol     | 1          |                                                                                                                                         |
| goose       | pass        | pass        | pass        | Terra / Terra / Sol | 3          |                                                                                                                                         |
| aider       | fail        | fail        | fail        | Terra / Terra / Sol | 3          | OMR served both requests. Aider runs headless and only asks the user to run the `git` commands it suggests, so `fix-git` stays unsolved |
| gemini-cli  | unsupported | unsupported | unsupported |                     |            | Google API only                                                                                                                         |

**Effort does not filter candidates.** `harness` forwards the client effort. In `decider` mode s1d1 maps its complexity score to minimal/low/medium/high using `desktop_managed.EFFORT_TIERS`; the pi catalog clamps it to the chosen Codex model's supported efforts. Deciders without an effort output forward the agent's effort (`effort_source: harness`). Configured per-model effort applies only to direct routes. Direct routes keep their existing checks.

Historical rerun on 2026-11-19 under the former per-model policy, before per-request effort selection, `hermes` and `codex`, 3 candidates in every cell:

| Setting   | hermes (E / B / Q) | codex (E / B / Q)   | Effort requested → transmitted                            |
| --------- | ------------------ | ------------------- | --------------------------------------------------------- |
| `harness` | pass / pass / pass | pass / pass / pass* | Hermes `medium` → `medium`; Codex none → none             |
| `decider` | pass / pass / pass | pass / pass* / pass | Terra: any → `medium`; Sol: `medium` → none (Sol default) |

\* passed on the second run. First run: Codex/Quality lost one Sol stream after a 200 (`request_failed`, no effort involved); Codex/Balanced got every request served but Terra left `fix-git` unsolved. The decider picked Terra or Sol in every cell; Luna was never chosen on `fix-git`.
