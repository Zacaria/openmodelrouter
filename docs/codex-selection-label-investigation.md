# Codex selection label: protocol investigation

The gateway does **not** currently inject a visible Codex selection label. The
`X-OMR-Model` and `X-OMR-Effort` response headers remain available to clients
that read them. Do not substitute `openai-model`: the task context reports that
a separate synthetic Codex 0.167.0 A/B produced a misleading security warning;
this investigation did not rerun that A/B.

A local, synthetic probe with `codex exec` 0.167.0 and a loopback Responses
server observed `originator: codex_exec`, `session-id` (not `session_id`), and
streaming requests. A plain response and a `--output-schema` response both
completed successfully. A second probe emitted a separate assistant message item
before the provider message: Codex printed the synthetic label on stderr, while
stdout contained only the final provider message, including the JSON object in
the schema case. These probes exercised the CLI against a fixture, **not the
OMR gateway**, and do not establish interactive TUI behavior or safe gateway
insertion.

Before enabling this approach, a gateway implementation needs to prove at least:

- A label is scoped to an actual validated Codex session, with no identity
  inferred from an absent header and no impact on other Responses clients.
- First/change tracking is correct across overlapping requests, cancellations,
  failures, tool continuations, session-capacity boundaries and gateway restart.
  The existing per-session lock protects selection but is released before the
  upstream response is relayed.
- Every altered Responses stream remains consistent across item IDs, output
  indices, content parts, completed output and sequence numbers, including
  tool-only responses; nonstreaming and structured output stay correct.
- Codex's persisted conversation and subsequent requests are not corrupted by
  an added assistant item, and actual interactive display and opt-out work.

Until these paths are demonstrated, the fixture's visible stderr output alone
is not sufficient to ship an injection. No gateway behavior is changed by this
note.
