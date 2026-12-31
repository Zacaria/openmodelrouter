# OMR page: data and API

The page has three tabs: `overview`, `decisions`, `settings`. The router is mounted by Hermes at `/api/plugins/omr-decide/`. Everything is read from local files; no response contains a prompt, a key, a file path or a session title.

## Sources

| Source   | File                                       | One row is                                                                                                                                                                                                                                                       |
| -------- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `chat`   | the `receipts` file named in `decide.json` | one model choice for a Hermes chat turn; Hermes then calls the model itself: Claude, or the provider named by the routing grid                                                                                                                                   |
| `engine` | `proxy_receipts` setting                   | one model request that went through an OMR model (`omr/economy`…); tool follow-ups keep their model                                                                                                                                                              |
| journal  | `usage.jsonl` next to `decide.json`        | written by the plugin: `usage` (tokens of one model call made with OMR's choice), `choice` (the model that replaces the decision's) or `fallback` (OMR did not answer and the turn kept the session model, or the grid's provider did not answer and Claude did) |

The chat receipts carry no tokens, so chat cost exists only from the first journal row. Anything a file does not say is `null`, shown as « non mesuré », never 0.

Journal rows (append-only, mode 0600, metadata only): `choice` rows use the current decision's request ID to override its displayed model and effort; the last such row wins and does not count as a request. A usage row whose cache-read count is unknown still shows tokens but has no cost or reference price and counts as unpriced.

```json
{"kind":"usage","ts":"2026-01-01T10:00:00.000+00:00","session":"<uuid5>","route":"sonnet","model":"claude-sonnet-5-6","effort":"medium","input_tokens":2,"output_tokens":300,"cache_read_tokens":90000,"cache_write_tokens":500}
{"kind":"choice","ts":"2026-01-01T10:00:00.000+00:00","session":"<uuid5>","request_id":"<request id>","route":"sonnet","model":"gpt-6.1-terra","effort":"high"}
{"kind":"fallback","ts":"2026-01-01T10:01:00.000+00:00","session":"<uuid5>"}
{"kind":"fallback","ts":"2026-01-01T10:02:00.000+00:00","session":"<uuid5>","reason":"provider"}
```

## Money

Cost is the API price of the tokens at today's list price, from Hermes `agent.usage_pricing` (cache reads and writes at their own price). The reference is the same tokens at the price of `claude-opus-5-6`. Subscriptions are not billed per token: the page says « équivalent API ». A request without tokens or without a known price is not priced and is counted in `unpriced`.

## Common filters (`/overview`, `/decisions`)

`days` = 1, 7, 30, 90 (default 7), `tz` = IANA zone (default UTC), and optional `source` (`chat`, `engine`), `model`, `effort`, `mode` (`economy`, `balanced`, `quality`; engine only), `status` (`ok`, `error`, `cancelled`). An unknown value answers 422. `effort` accepts `unset` for rows without an effort. Status: `decided` and `completed` are `ok`, `cancelled` is `cancelled`, the rest is `error`. Journal rows follow `source=chat`, `model` and `effort`; they are excluded by `mode` and by `status` `error` or `cancelled`. A fallback has no model or effort, so those filters exclude it.

The period is the last `days` calendar days in `tz`, today included; `days=1` is the last 24 hours, by hour.

### `GET /overview`

```json
{
  "generated_at": "ISO",
  "period": { "days": 7, "from": "ISO", "to": "ISO", "unit": "day" },
  "filters": { "source": null, "model": null, "effort": null, "mode": null, "status": null },
  "options": {
    "sources": ["chat", "engine"],
    "models": ["…"],
    "efforts": ["low", "unset"],
    "modes": ["economy"],
    "statuses": ["ok", "error"]
  },
  "sources": {
    "chat": {
      "readable": true,
      "first_at": "ISO|null",
      "last_at": "ISO|null",
      "cost_since": "ISO|null"
    },
    "engine": {
      "readable": true,
      "first_at": "ISO|null",
      "last_at": "ISO|null",
      "cost_since": "ISO|null"
    }
  },
  "totals": {
    "requests": 10,
    "choices": 4,
    "follow_ups": 6,
    "ok": 9,
    "errors": 1,
    "cancelled": 0,
    "fallbacks": null,
    "cost_usd": 1.2,
    "reference_usd": 3.4,
    "saving_usd": 2.2,
    "saving_ratio": 0.65,
    "priced": 9,
    "unpriced": 1,
    "tokens": {
      "input": 1,
      "cache_read": 1,
      "cache_write": 1,
      "output": 1,
      "reasoning": 1,
      "total": 4
    },
    "decision_ms": { "count": 4, "p50": 20.1, "p95": 110.0, "max": 900.0 }
  },
  "buckets": [
    {
      "start": "ISO",
      "requests": 3,
      "errors": 0,
      "fallbacks": null,
      "cost_usd": 0.1,
      "reference_usd": 0.3,
      "decision_p50": 20.0,
      "decision_p95": 90.0,
      "tokens": { "input": 1, "cache_read": 1, "cache_write": 1, "output": 1 },
      "models": { "claude-sonnet-5-6": 3 }
    }
  ],
  "models": [
    {
      "model": "…|null",
      "source": "chat",
      "requests": 3,
      "errors": 0,
      "cost_usd": 0.1,
      "reference_usd": 0.3,
      "tokens": 100,
      "cache_ratio": 0.9
    }
  ],
  "efforts": [{ "effort": "medium|null", "requests": 3 }],
  "modes": [
    { "mode": "economy", "requests": 3, "errors": 0, "cost_usd": 0.1, "reference_usd": 0.3 }
  ],
  "reasons": [{ "source": "chat", "reason": "score<0.2", "requests": 3 }],
  "errors": [
    { "source": "engine", "error": "unsupported_decision_context", "requests": 2, "last_at": "ISO" }
  ],
  "decision_histogram": [{ "upto_ms": 25, "requests": 3 }]
}
```

- `requests` counts receipt rows. `choices` are rows where OMR scored the request (`decision_ms > 0`); only those count in `decision_ms`. `follow_ups` is the rest.
- `input` tokens exclude cache reads and writes; `total` is input + cache_read + cache_write + output (reasoning is already inside output).
- Buckets before the first row of every source in scope have `null` figures. After it, a bucket without requests has `requests: 0` and `null` cost and latency.
- `fallbacks` is `null` until the journal exists.
- `decision_histogram` bounds: 25, 50, 100, 250, 500, 1000, `null` (above).
- `options` ignores the filters, so a filter can always be changed.

### `GET /decisions`

Extra parameters: `limit` 1–200 (default 50), `before` (opaque `next` of the previous page). Newest first.

```json
{
  "rows": [
    {
      "id": "request id",
      "at": "ISO",
      "source": "engine",
      "model": "…|null",
      "effort": "high|null",
      "mode": "economy|null",
      "status": "ok",
      "raw_status": "completed",
      "error": null,
      "reason": "tool_continuity|score<0.2",
      "score": 0.42,
      "scored": true,
      "decision_ms": 20.1,
      "elapsed_ms": 3800.0,
      "tokens": { "input": 1, "cache_read": 1, "cache_write": 0, "output": 1, "reasoning": 0 },
      "cost_usd": 0.01,
      "reference_usd": 0.05
    }
  ],
  "next": "opaque|null",
  "total": 1944
}
```

Chat rows have `tokens`, `cost_usd` and `reference_usd` at `null`: their consumption is only known per call, in the overview.

### `GET /services`

```json
{
  "manageable": true,
  "services": [
    {
      "unit": "omr-decide.service",
      "label": "Choix du modèle des chats",
      "role": "chat",
      "state": "active|inactive|failed|activating|unknown",
      "since": "ISO|null",
      "restarts": 0,
      "responding": true,
      "restartable": true
    }
  ]
}
```

Lists the systemd user units named `omr*`. `responding` is a loopback probe of the two services the page configures, `null` for the others. Without systemd: `manageable: false`, and only the two probes.

## Settings

### `GET /settings`

```json
{
  "chat": {
    "supported": true,
    "reason": null,
    "revision": "sha",
    "can_undo": false,
    "values": {
      "levels": [{ "name": "haiku", "model": "claude-haiku-5-5", "effort": "low" }],
      "thresholds": [0.2, 0.625]
    },
    "models": ["claude-…"],
    "efforts": [null, "none", "low", "medium", "high", "xhigh", "max"],
    "presets": [
      { "id": "economy", "thresholds": [0.35, 0.75] },
      { "id": "balanced", "thresholds": [0.2, 0.625] },
      { "id": "quality", "thresholds": [0.1, 0.45] }
    ],
    "scores": [0.01, 0.42],
    "grid": {
      "valid": true,
      "levels": [
        {
          "name": "sonnet",
          "model": "gpt-6.1-terra",
          "provider": "openai-codex",
          "effort": "high",
          "switches": true
        }
      ]
    }
  },
  "plugin": {
    "supported": true,
    "revision": "sha",
    "can_undo": false,
    "values": { "enabled": true, "providers": "…", "log_selection": true }
  },
  "engine": {
    "supported": true,
    "revision": "sha",
    "can_undo": false,
    "values": {
      "levels": [
        { "model": "gpt-6-luna" },
        { "model": "gpt-6.1-terra" },
        { "model": "gpt-6.1-sol" }
      ],
      "thresholds": [0.2, 0.625],
      "reasoning_effort": "harness"
    },
    "models": ["gpt-…"],
    "scores": [0.39],
    "pending": false,
    "busy": false
  },
  "picker": {
    "supported": true,
    "revision": "sha",
    "can_undo": false,
    "values": { "default_mode": "economy" }
  }
}
```

`scores` are the difficulty scores of the last 30 days, so the page previews a threshold without a request. Level _i_ applies below `thresholds[i]`; the last level applies above the last threshold.

For engine settings, existing and undo model IDs remain visible even if Hermes' cached `openai-codex` list is unavailable or stale. A newly selected ID must belong to that advertised list and have a known price; if the list is unavailable or empty, selection fails closed with a message. Newly selected `claude-*` and `gemini-*` IDs are also rejected. An unchanged ID at the same level retains its saved prices even during an outage. Undoing to a different ID requires that ID to be advertised again. The list is cached for up to an hour and can be stale: being advertised does not establish account entitlement or actual availability. Saving performs no inference; the Codex backend determines availability on a request.

`chat.grid` shows the routing grid (`grid` setting, default `~/.hermes/routing-grid.json`): `null` without the file, `{"valid": false, "levels": []}` when it cannot be read, else one entry per chat level, in the same order. `switches` means the provider is not one of `plugin.providers`. A level whose name the grid does not have shows its `decide.json` model and effort. `grid` is display only: it is in neither `values` nor `revision`, and no response holds its path.

### Scope of each setting

Under their titles, « Routage des chats » and « Modèles OMR » say which requests they serve and name the models of their saved levels, read from `values.levels` (from `grid.levels` with a valid grid), never written in the page.

Every setting has an (i) with three lines: what it acts on, what it leaves alone, when it takes effect. The text is in `src/scopes.js`; change it with the behaviour.

| Setting                                 | Acts on                                                                                                                                    | Leaves alone                                                            | Takes effect                                                 |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------- | ------------------------------------------------------------ |
| `plugin.enabled`                        | chats opened on Opus (app, web, terminal, messaging)                                                                                       | Kanban cards, scheduled tasks, delegated agents, chats on another model | next message                                                 |
| `chat` thresholds, presets, levels      | the same chats                                                                                                                             | the same, and the OMR modes                                             | next message, after the service restart                      |
| `chat` levels with a valid routing grid | model, provider and effort of the same chats; set in Routage, read-only here                                                               | the same as above                                                       | next message after the grid changes, no restart              |
| `engine` levels                         | every `omr/…` request, Kanban cards and tasks included. Level 1 serves `economy` only, level 2 `economy` and `balanced`, level 3 all three | chats on Claude, OMR Desktop                                            | engine restart, once no `omr/…` request has run for a minute |
| `engine` thresholds                     | the level of a new `omr/…` request. The first one only counts in `economy`, the second in `economy` and `balanced`                         | `quality`, tool follow-ups                                              | same                                                         |
| `engine` effort                         | the effort sent to the OMR models, in the three modes                                                                                      | the choice of the model, chats on Opus                                  | same                                                         |
| `picker`                                | the mode listed first in the Hermes model picker, and the one used when none is named                                                      | open chats, cards and tasks that name their mode                        | next model choice                                            |
| `plugin.providers`                      | chats opened on Opus through one of these providers                                                                                        | other providers, OMR models                                             | next model call                                              |
| `plugin.log_selection`                  | one line in the Hermes log when a chat changes model or effort                                                                             | the choice, this page's figures, failure warnings                       | next change                                                  |

### `POST /settings/{section}`

Body `{"revision": "…", "values": {…}}` with the complete `values` of the section. Answer: `{"section": "chat", "settings": <the section as in GET>, "applied": true}`.

| Section  | Written to                                                      | Then                                                                                                                    |
| -------- | --------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `chat`   | routes and bands of `decide.json`; other keys are kept          | restarts `omr-decide.service`, waits until it answers; if it does not, puts the old file back, restarts and answers 502 |
| `plugin` | `plugins.entries.omr-decide.settings` in the Hermes config      | read at the next chat turn                                                                                              |
| `engine` | `settings.json` next to `proxy_receipts`                        | restarts `omr-hermes.service` once no OMR request has run for 60 s; until then `applied: false`, `pending: true`        |
| `picker` | `default_model` of the Hermes provider whose URL is `proxy_url` | nothing to restart                                                                                                      |

Errors: 409 `stale` (the settings changed since they were read), 422 `invalid` with a French `message`, 501 when the section is not supported here, 502 `restart_failed`. `detail` is always `{"code": "…", "message": "…"}`.

### `POST /settings/{section}/undo`

Body `{"revision": "…"}`. Puts back the values from before the last save (a second undo redoes it) and applies them the same way.

### `POST /settings/engine/apply`

Restarts the engine now, even when a request is running.
