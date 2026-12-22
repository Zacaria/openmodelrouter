import { describe, expect, it } from "vitest";
import {
  receiptCost,
  sumCosts,
  strongestModel,
  buckets,
  catchups,
  formatCost,
  modelName,
  simulate,
} from "./consumption";
import type { Model, Receipt } from "./types";

const model = (id: string, quality: number, price: number | null): Model => ({
  id,
  upstream: id,
  enabled: true,
  protocols: ["chat"],
  tools: true,
  quality,
  input_price: price,
  output_price: price,
  effort: null,
});
const models = [model("a", 1, 1), model("b", 2, 2), model("c", 3, 3)];
const row = (overrides: Partial<Receipt> = {}): Receipt => ({
  request_id: "r",
  timestamp: 1000,
  mode: "automatic",
  profile: "economy",
  status: "completed",
  route: "a",
  model_requested: "a",
  usage: {},
  observed_input_tokens: 100,
  observed_output_tokens: 100,
  prices: { input_price: 1, output_price: 1 },
  session: "0123456789abcdef",
  reason: "task_requirement",
  decision_score: 0.1,
  ...overrides,
});

describe("consumption calculations", () => {
  it("keeps missing values distinct from zero and counts partial costs", () => {
    expect(receiptCost(row({ observed_input_tokens: null }))).toBeNull();
    expect(
      receiptCost(row({ prices: { input_price: 0, output_price: 0 } })),
    ).toBe(0);
    expect(sumCosts([row({ observed_input_tokens: null })])).toEqual({
      value: null,
      unmeasured: 1,
    });
    expect(sumCosts([row(), row({ observed_output_tokens: null })])).toEqual({
      value: 0.0002,
      unmeasured: 1,
    });
  });
  it("chooses the strongest quality and then highest known price", () => {
    expect(strongestModel([...models, model("d", 3, 5)], {})?.id).toBe("d");
    expect(strongestModel([model("x", 3, null), models[2]], {})).toBeNull();
    expect(strongestModel(models, { a: 3 })?.id).toBe("c");
  });
  it("makes empty local day and hourly buckets", () => {
    const now = new Date(2026, 1, 20, 12, 0).getTime();
    const oldest = row({
      request_id: "old",
      timestamp: (now - 7 * 86400000 + 1000) / 1000,
    });
    const daily = buckets([oldest], 7, now);
    expect(daily.flatMap((day) => day.rows)).toContain(oldest);
    expect(buckets([], 1, now).length).toBeGreaterThanOrEqual(24);
    expect(
      buckets([row({ timestamp: now / 1000 })], 7, now).at(-1)?.rows,
    ).toHaveLength(1);
  });
  it("examines only same-session next choices within ten minutes and marks unknown quality", () => {
    const a = row();
    const follow = row({
      request_id: "f",
      timestamp: 1200,
      reason: "tool_continuity",
    });
    const b = row({ request_id: "b", timestamp: 1800, route: "b" });
    const other = row({
      request_id: "o",
      timestamp: 1210,
      session: "other",
      route: "c",
    });
    const late = row({ request_id: "l", timestamp: 2401, route: "c" });
    const result = catchups([late, other, b, follow, a], { a: 1, b: 2, c: 3 });
    expect(result.find((x) => x.choice === a)?.caught).toBe(true);
    expect(result.find((x) => x.choice === b)?.caught).toBe(false);
    expect(catchups([a, b], { a: 1 })[0].caught).toBeNull();
    expect(catchups([a, b], { a: 0, b: 2 })[0].caught).toBeNull();
  });
  it("recognises a model whose route was recreated", () => {
    const old = row({ route: "gone", model_requested: "a" });
    const next = row({ timestamp: 1100, route: "b", model_requested: "b" });
    expect(modelName(old, models)).toBe("a");
    expect(catchups([old, next], {}, models)[0].caught).toBe(true);
  });
  it("rounds amounts for reading without turning small costs into zero", () => {
    expect(formatCost(null)).toBe("Non mesuré");
    expect(formatCost(62.945419)).toBe("62,95\u00a0$");
    expect(formatCost(0.0004)).toBe("0,0004\u00a0$");
  });
  it("simulates profile floors and includes following tool receipts only until the next choice", () => {
    const choice = row({ decision_score: 0.3 });
    const follow = row({
      request_id: "f",
      timestamp: 1001,
      reason: "tool_continuity",
      decision_score: null,
    });
    const next = row({
      request_id: "n",
      timestamp: 1002,
      profile: "quality",
      decision_score: 0.3,
    });
    const fixed = simulate(
      [choice, follow, next],
      models,
      {},
      [0.2, 0.625],
      [0.2, 0.625],
    );
    expect(fixed.changed).toBe(0);
    const moved = simulate(
      [choice, follow, next],
      models,
      {},
      [0.2, 0.625],
      [0.4, 0.625],
    );
    expect(moved.changed).toBe(1);
    expect(moved.difference).toBeCloseTo(-0.0004);
  });
  it("keeps measured zero distinct from wholly unmeasured changes", () => {
    const free = [model("a", 1, 0), model("b", 2, 0), models[2]];
    const known = row({ decision_score: 0.3 });
    const unknown = row({
      request_id: "u",
      timestamp: 1001,
      reason: "tool_continuity",
      observed_input_tokens: null,
    });
    expect(
      simulate([known, unknown], free, {}, [0.2, 0.625], [0.4, 0.625])
        .difference,
    ).toBe(0);
    expect(
      simulate(
        [{ ...known, observed_input_tokens: null }],
        free,
        {},
        [0.2, 0.625],
        [0.4, 0.625],
      ).difference,
    ).toBeNull();
  });
  it("respects allowed quality levels", () => {
    const result = simulate(
      [row({ decision_score: 0.3 })],
      models,
      {},
      [0.2, 0.625],
      [0.4, 0.625],
      500,
      [2, 2, 3],
    );
    expect(result.changed).toBe(0);
  });
  it("handles ten thousand receipts in one session under one second", () => {
    const now = Date.now();
    const rows = Array.from({ length: 10000 }, (_, i) =>
      row({
        request_id: String(i),
        timestamp: now / 1000 - 10000 + i,
        decision_score: 0.3,
      }),
    );
    const start = performance.now();
    expect(buckets(rows, 7, now).flatMap((x) => x.rows)).toHaveLength(10000);
    expect(catchups(rows, { a: 1, b: 2, c: 3 })).toHaveLength(10000);
    expect(simulate(rows, models, {}, [0.2, 0.625], [0.4, 0.625]).changed).toBe(
      10000,
    );
    expect(performance.now() - start).toBeLessThan(1000);
  });
});
