// Entirely invented readings. Totals are derived from the same daily buckets.
const names = ["Modèle Alpha", "Modèle Bêta", "Modèle Gamma", "Modèle Delta"];
const counts = [null, 0, 240, 280, 320, 360, 400];
const buckets = counts.map((requests, i) => {
  const start = `2026-01-0${i + 1}T00:00:00Z`;
  if (requests == null)
    return {
      start,
      requests: null,
      errors: null,
      fallbacks: null,
      cost_usd: null,
      reference_usd: null,
      decision_p50: null,
      decision_p95: null,
      tokens: null,
      models: {},
    };
  if (!requests)
    return {
      start,
      requests: 0,
      errors: 0,
      fallbacks: 0,
      cost_usd: null,
      reference_usd: null,
      decision_p50: null,
      decision_p95: null,
      tokens: null,
      models: {},
    };
  const per = requests / 4;
  return {
    start,
    requests,
    errors: [0, 0, 10, 14, 18, 20, 24][i],
    fallbacks: i >= 5 ? (i === 5 ? 1 : 2) : 0,
    cost_usd: (requests * 7.28) / 1600,
    reference_usd: (requests * 19.68) / 1600,
    decision_p50: 20 + i,
    decision_p95: 80 + i * 5,
    tokens: {
      input: requests * 100000,
      cache_read: requests * 500000,
      cache_write: requests * 50000,
      output: requests * 100000,
    },
    models: Object.fromEntries(names.map((name) => [name, per])),
  };
});
const sum = (fn) => buckets.reduce((n, b) => n + (fn(b) || 0), 0);
const requests = sum((b) => b.requests);
const cost = sum((b) => b.cost_usd);
const reference = sum((b) => b.reference_usd);
const tokens = Object.fromEntries(
  ["input", "cache_read", "cache_write", "output"].map((k) => [k, sum((b) => b.tokens?.[k])]),
);
tokens.reasoning = 0;
tokens.total = tokens.input + tokens.cache_read + tokens.cache_write + tokens.output;
const allRows = Array.from({ length: 60 }, (_, i) => ({
  id: `fiction-${i}`,
  at: new Date(Date.UTC(2026, 0, 7, 12, 0) - i * 60000).toISOString(),
  source: i % 2 ? "chat" : "engine",
  model: names[i % 4],
  effort: ["low", "medium", "high", null][i % 4],
  mode: i % 2 ? null : "economy",
  status: i % 10 ? "ok" : "error",
  raw_status: i % 10 ? "completed" : "failed",
  error: i % 10 ? null : "upstream_timeout",
  reason: i % 2 ? "score<0.2" : "tool_continuity",
  score: 0.42,
  scored: true,
  decision_ms: 20 + i,
  elapsed_ms: 3800,
  tokens:
    i % 2 ? null : { input: 100, cache_read: 500, cache_write: 50, output: 100, reasoning: 0 },
  cost_usd: i % 2 ? null : 0.01,
  reference_usd: i % 2 ? null : 0.03,
}));
export const data = {
  overview: {
    generated_at: "2026-01-07T12:00:00Z",
    period: { days: 7, from: "2026-01-01T00:00:00Z", to: "2026-01-08T00:00:00Z", unit: "day" },
    filters: {},
    options: {
      sources: ["chat", "engine"],
      models: names,
      efforts: ["low", "medium", "high", "unset"],
      modes: ["economy", "balanced", "quality"],
      statuses: ["ok", "error", "cancelled"],
    },
    sources: {
      chat: { readable: true, cost_since: "2026-01-05T00:00:00Z" },
      engine: { readable: true, cost_since: "2026-01-01T00:00:00Z" },
    },
    totals: {
      requests,
      choices: 600,
      follow_ups: requests - 600,
      ok: requests - 86,
      errors: 86,
      cancelled: 0,
      fallbacks: 3,
      cost_usd: cost,
      reference_usd: reference,
      saving_usd: reference - cost,
      saving_ratio: (reference - cost) / reference,
      priced: requests,
      unpriced: 0,
      tokens,
      decision_ms: { count: 600, p50: 24, p95: 105, max: 200 },
    },
    buckets,
    models: names.map((model, i) => ({
      model,
      source: i % 2 ? "chat" : "engine",
      requests: requests / 4,
      errors: i === 0 ? 86 : 0,
      cost_usd: cost / 4,
      reference_usd: reference / 4,
      tokens: tokens.total / 4,
      cache_ratio: tokens.cache_read / tokens.total,
    })),
    efforts: [
      { effort: "low", requests: requests / 2 },
      { effort: "medium", requests: requests / 2 },
    ],
    modes: [
      {
        mode: "economy",
        requests: requests / 2,
        errors: 43,
        cost_usd: cost / 2,
        reference_usd: reference / 2,
      },
    ],
    reasons: [
      { source: "engine", reason: "tool_continuity", requests: requests / 2 },
      { source: "chat", reason: "score<0.2", requests: requests / 2 },
    ],
    errors: [
      {
        source: "engine",
        error: "upstream_timeout",
        requests: 86,
        last_at: "2026-01-07T11:00:00Z",
      },
    ],
    decision_histogram: [
      { upto_ms: 25, requests: 200 },
      { upto_ms: 50, requests: 400 },
    ],
  },
  decisions: { rows: allRows.slice(0, 50), next: "page-2", total: 60 },
  decisionsPage2: { rows: allRows.slice(50), next: null, total: 60 },
  services: {
    manageable: true,
    services: [
      {
        unit: "omr-decide.service",
        label: "Choix du modèle des chats",
        state: "active",
        responding: true,
        since: "2026-01-05T09:00:00Z",
      },
      {
        unit: "omr-engine.service",
        label: "Moteur OMR",
        state: "active",
        responding: true,
        since: "2026-01-05T09:00:00Z",
      },
      {
        unit: "omr-worker.service",
        label: "Traitement",
        state: "active",
        responding: null,
        since: "2026-01-05T09:00:00Z",
      },
      {
        unit: "omr-extra.service",
        label: "Service auxiliaire",
        state: "inactive",
        responding: null,
        since: null,
      },
    ],
  },
};
