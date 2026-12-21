# Native Codex streaming Responses

Scope: the Desktop pi-ai bridge (`desktop/provider-runtime/bridge.ts`) only.

## Contract

A request is native when `subscription=codex`, `protocol=responses` and `body.stream===true`.
Everything else (chat, anthropic, non-stream, non-Codex) keeps the strict allow-list parser.

Native requests:

- Must have `store === false` exactly, a non-empty string `model`, and `input` as a string or array. Otherwise HTTP 400 before any network.
- Are forwarded **whole**. The installed SDK Codex transport is reused; `onPayload` replaces its body with the client body (input, tools incl. `namespace`/`web_search`, `client_metadata`, `include`, `parallel_tool_calls`, `prompt_cache_key`, `reasoning`, encrypted reasoning, and unknown provider-native options). Nothing is dropped or rewritten, and no placeholder prompt is sent.
- Carry the client session to the backend. The gateway relays the session it already validated (Codex `session-id`/`session_id`, `X-OMR-Session`, Goose `agent-session-id`, Claude Code `X-Claude-Code-Session-Id`) as a UUID; the bridge passes it to pi-ai as `sessionId`, which sends it as the `session_id`/`conversation_id` headers. The Codex backend derives prompt-cache affinity from them: without them, a Sol session through the engine read a median 32 % of each turn's context from cache; with them, 97 %, the same as direct (98 %). Analyzed (non-native) Codex requests also get it as `prompt_cache_key`. Only the Codex subscription receives it.
- Use the same `guardedFetch` as every other path: exact pinned URL, one request, no retry, `redirect: manual`, secret over stdin, sanitized child env, `PI_REQUEST_COMPRESSION=0`.
- Stream provider SSE JSON through `onSseEvent`, preserving native fields. HTTP 200 waits for `response.created` with an in-progress response. Completion requires a completed response; malformed ordering fails.
- Provider errors at the event, response or output-item envelope, failed/cancelled/incomplete responses, HTTP errors, truncation and timeouts are never forwarded raw. The client receives a generic error (HTTP 502 if nothing was sent yet). Rejection aborts the stream and prevents subsequent events from being emitted, even though the SDK swallows observer exceptions.

## Limits

Verified on a packaged Mac build against the real ChatGPT backend with Codex CLI 0.166.0 over several turns with shell tool calls (`docs/codex-desktop.md`). Other Codex versions and Windows/Linux packages are not exercised on this path.
