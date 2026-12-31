# OMR v2 for Hermes

A large tool result enters the chat as a short summary. The full text stays in a local SQLite file, and the model reads more of it with `omr_buffer_query` when it needs to. Design, measurements and limits: `docs/omr-v2-hermes.md`.

## Install

From the repository root:

```sh
cp -r integrations/hermes-omr-v2 ~/.hermes/plugins/omr-v2
cp -r omr_v2 ~/.hermes/plugins/omr-v2/
```

Add `omr-v2` to the profile's `plugins.enabled` and restart Hermes. In Desktop, also enable the desktop half under Capabilities → Plugins; with a remote gateway, copy `desktop/` to `~/.hermes/desktop-plugins/omr-v2` on the Desktop machine first.

This installs the buffer only. Delegation stays off unless `delegation_enabled: true` and `delegation.backend: omr_v2` are set.

## What is buffered

Results of `terminal`, `execute_code` and `search_files` from 2,500 characters (`threshold_chars`), and of `read_file` from 8,000, in chats. Every other tool result arrives whole, and so do calls made by an `execute_code` script, Kanban cards, scheduled tasks and delegated agents. A conversation that does not offer `omr_buffer_query`, for example one opened before the plugin was enabled, keeps whole results.

## OMR tab (`/omr-v2`)

The tokens avoided per day, stacked by project, with a toggle to the estimated cost. Above the chart: the period (today, 7, 14 or 30 days, or two dates), the switch and four figures. Below it: one row per project; a click filters the whole page. Dragging across the chart selects a period. The address keeps the period, the project and the metric.

The switch writes `plugins.entries.omr-v2.settings.buffer_enabled`, which is read at every tool call: no restart. Off, tool results are unchanged, and earlier buffers stay readable. This tab is separate from the one of `hermes-omr-decide` (`/omr`); neither plugin needs the other.

API, mounted at `/api/plugins/omr-v2/`: `POST /buffer` with `{"enabled": bool}`, and `GET /buffer?days=7` or `GET /buffer?start=2026-01-05&end=2026-01-12` (up to 366 days, both ends included), answering

```json
{
  "enabled": true,
  "since": "ISO|null",
  "today": "2026-01-12",
  "dates": ["2026-01-12"],
  "total": {
    "buffered": 12,
    "queries": 3,
    "tokens_avoided": 81234,
    "cost_avoided_usd": 0.41,
    "unpriced": 0
  },
  "daily": [{}],
  "projects": [{ "id": "p_1", "name": "Atelier", "total": {}, "daily": [{}] }]
}
```

`daily` has one entry per date, in the local time of the Hermes host. A day without any row is `null`, drawn as a hatched gap, never 0. A project is the one of the chat (`sessions.project_id`); chats without a known project share the entry whose `id` is `null`. Projects add up to `total`. A chat deleted from Hermes keeps its tokens but loses its project and its price.

Tokens avoided = (size before − size after − text read again) / 4. Cost = those tokens written once to the cache at the API price of the session's model; later cache reads and the extra calls are not counted.

## Data

`<HERMES_HOME>/plugin-data/omr-v2/buffers.sqlite3`, mode 0600, never sent anywhere. It holds the buffered texts for 30 days, and a `journal` table with counters only, which is not purged: time, session id, tool, sizes. The price lookup is Hermes' own.

## Interface

`src/` holds the page; `python3 ../hermes-omr-decide/scripts/build.py` generates `dashboard/dist/` and `desktop/plugin.js` with the helpers and styles of `hermes-omr-decide`. Browser test: `node tests-ui/page.mjs`, with the variables named in `../hermes-omr-decide/tests-ui/lib.mjs`.
