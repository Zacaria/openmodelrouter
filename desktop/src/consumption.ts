import type { Model, Receipt } from "./types";

type Qualities = Record<string, number>;
type Cuts = [number, number];

// Routes get new ids when a connection is recreated; the upstream name is stable.
export function modelName(row: Receipt, models: Model[]): string | null {
  return models.find((m) => m.id === row.route)?.upstream ?? row.model_requested ?? null;
}
export function formatCost(value: number | null): string {
  if (value == null) return "Non mesuré";
  const size = Math.abs(value);
  const digits = size === 0 || size >= 1 ? 2 : size >= 0.01 ? 3 : 6;
  return `${new Intl.NumberFormat("fr-FR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  }).format(value)}\u00a0$`;
}

export function priceCost(
  row: Receipt,
  prices: { input_price: number | null; output_price: number | null } | null | undefined,
): number | null {
  const input = row.observed_input_tokens,
    output = row.observed_output_tokens;
  if (input == null || output == null || prices?.input_price == null || prices.output_price == null)
    return null;
  return (input * prices.input_price + output * prices.output_price) / 1_000_000;
}
export function receiptCost(row: Receipt): number | null {
  return priceCost(row, row.prices);
}
export function sumCosts(rows: Receipt[]) {
  const values = rows.map(receiptCost);
  const known = values.filter((x): x is number => x !== null);
  return {
    value: known.length ? known.reduce((a, b) => a + b, 0) : null,
    unmeasured: values.length - known.length,
  };
}
export function strongestModel(models: Model[], qualities: Qualities): Model | null {
  const enabled = models.filter((m) => m.enabled);
  if (!enabled.length) return null;
  const highest = Math.max(...enabled.map((m) => qualities[m.id] ?? m.quality));
  const tied = enabled.filter((m) => (qualities[m.id] ?? m.quality) === highest);
  if (tied.some((m) => m.input_price == null || m.output_price == null)) return null;
  return tied.sort(
    (a, b) =>
      // biome-ignore lint/style/noNonNullAssertion: The some() above returned early if any price is missing.
      b.input_price! + b.output_price! - (a.input_price! + a.output_price!) ||
      a.id.localeCompare(b.id),
  )[0];
}
export function buckets(rows: Receipt[], period: number, now = Date.now()) {
  const end = new Date(now);
  const hourly = period === 1;
  if (hourly) end.setMinutes(0, 0, 0);
  else end.setHours(0, 0, 0, 0);
  const start = new Date(now);
  if (hourly) {
    start.setTime(now - 86400000);
    start.setMinutes(0, 0, 0);
  } else {
    start.setDate(start.getDate() - period);
    start.setHours(0, 0, 0, 0);
  }
  const result: { start: number; end: number; rows: Receipt[] }[] = [];
  while (start.getTime() <= end.getTime()) {
    const next = new Date(start);
    if (hourly) next.setTime(next.getTime() + 3600000);
    else next.setDate(next.getDate() + 1);
    result.push({ start: start.getTime(), end: next.getTime(), rows: [] });
    start.setTime(next.getTime());
  }
  for (const row of rows) {
    if (row.mode === "native") continue;
    const time = row.timestamp * 1000;
    let lo = 0,
      hi = result.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (result[mid].start <= time) lo = mid + 1;
      else hi = mid;
    }
    const bucket = result[lo - 1];
    if (bucket && time < bucket.end) bucket.rows.push(row);
  }
  return result;
}
const continuation = (r: Receipt) =>
  r.reason === "tool_continuity" || r.reason === "reevaluation_disabled";
const choice = (r: Receipt) =>
  r.mode === "automatic" && !!r.model_requested && !!r.route && !continuation(r);
export function catchups(rows: Receipt[], qualities: Qualities, models: Model[] = []) {
  const byName: Qualities = {};
  for (const m of models) if (m.enabled) byName[m.upstream] = qualities[m.id] ?? m.quality;
  const quality = (r: Receipt): number | undefined =>
    // biome-ignore lint/style/noNonNullAssertion: A missing route or model only makes the lookup yield undefined.
    r.route_quality ?? qualities[r.route!] ?? byName[r.model_requested!];
  const sessions = new Map<string, Receipt[]>();
  for (const r of rows
    .filter((r) => r.session && r.mode !== "native")
    .slice()
    .sort((a, b) => a.timestamp - b.timestamp)) {
    // biome-ignore lint/style/noNonNullAssertion: The filter above keeps only receipts with a session.
    const group = sessions.get(r.session!) ?? [];
    group.push(r);
    // biome-ignore lint/style/noNonNullAssertion: The filter above keeps only receipts with a session.
    sessions.set(r.session!, group);
  }
  const result: { choice: Receipt; caught: boolean | null }[] = [];
  for (const group of sessions.values()) {
    for (let i = 0; i < group.length; i++) {
      const current = group[i];
      if (!choice(current)) continue;
      let j = i + 1,
        last = current.timestamp;
      while (j < group.length && !choice(group[j])) {
        last = group[j].timestamp;
        j++;
      }
      const next = group[j];
      const q = quality(current);
      const nq = next && quality(next);
      result.push({
        choice: current,
        caught:
          q == null || q <= 0 || (next && (nq == null || nq <= 0))
            ? null
            : // biome-ignore lint/style/noNonNullAssertion: q > 0 here, and a next receipt without nq > 0 took the null branch.
              !!next && next.timestamp - last <= 600 && nq! > q,
      });
    }
  }
  return result;
}
export function chooseModel(
  models: Model[],
  qualities: Qualities,
  level: number,
  expectedOutput = 500,
): Model | null {
  return (
    models
      .filter((m) => m.enabled && (qualities[m.id] ?? m.quality) >= level)
      .sort((a, b) => {
        const cost = (m: Model) =>
          m.input_price == null || m.output_price == null
            ? Infinity
            : m.input_price * 1000 + m.output_price * expectedOutput;
        return cost(a) - cost(b) || a.id.localeCompare(b.id);
      })[0] ?? null
  );
}
export function simulate(
  rows: Receipt[],
  models: Model[],
  qualities: Qualities,
  current: Cuts,
  moved: Cuts,
  expectedOutput = 500,
  levels: [number, number, number] = [1, 2, 3],
) {
  let changed = 0,
    difference = 0,
    unmeasured = 0,
    measured = 0;
  const groups = new Map<string, Receipt[]>();
  const sorted = rows
    .filter((r) => r.mode !== "native")
    .slice()
    .sort((a, b) => a.timestamp - b.timestamp);
  for (const r of sorted) {
    const key = r.session ?? `\0${groups.size}`;
    const group = groups.get(key) ?? [];
    group.push(r);
    groups.set(key, group);
  }
  const cache = new Map<number, Model | null>();
  const modelFor = (level: number) => {
    if (!cache.has(level)) cache.set(level, chooseModel(models, qualities, level, expectedOutput));
    return cache.get(level) ?? null;
  };
  for (const group of groups.values())
    for (let i = 0; i < group.length; i++) {
      const r = group[i];
      if (!choice(r) || r.decision_score == null) continue;
      const floor = r.profile === "quality" ? 3 : r.profile === "balanced" ? 2 : 1;
      const modelAt = (cuts: Cuts) =>
        modelFor(
          Math.max(
            floor,
            // biome-ignore lint/style/noNonNullAssertion: The loop skips receipts without decision_score.
            levels[r.decision_score! < cuts[0] ? 0 : r.decision_score! < cuts[1] ? 1 : 2],
          ),
        );
      const before = modelAt(current),
        after = modelAt(moved);
      if (!before || !after || before.id === after.id) continue;
      changed++;
      const attached = [r];
      if (r.session)
        for (let j = i + 1; j < group.length; j++) {
          const next = group[j];
          if (choice(next)) break;
          if (continuation(next) && next.route === r.route) attached.push(next);
        }
      for (const item of attached) {
        const a = priceCost(item, before),
          b = priceCost(item, after);
        if (a == null || b == null) unmeasured++;
        else {
          measured++;
          difference += b - a;
        }
      }
    }
  return {
    changed,
    difference: changed && !measured ? null : difference,
    unmeasured,
  };
}
