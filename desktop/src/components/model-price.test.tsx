import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ModelPrice, editPrice } from "./model-price";
import { pricedModels } from "../prices";
import type { Model, ModelPriceInfo, Snapshot } from "../types";

const model: Model = {
  id: "m",
  upstream: "vendor/model",
  protocols: [],
  enabled: true,
  tools: false,
  quality: 1,
  effort: null,
  input_price: null,
  output_price: null,
};
const ok: ModelPriceInfo = {
  status: "ok",
  input: 4,
  output: 20,
  provider: "Anthropic",
  checked_at: "2026-12-22T12:00:00Z",
  stale: false,
};
const state = (
  price = ok,
  error: Snapshot["prices"]["error"] = null,
): Snapshot =>
  ({
    config: { connections: [{ id: "c", models: [model] }] },
    prices: {
      models: { m: price },
      refreshing: false,
      refreshed_at: null,
      error,
    },
  }) as unknown as Snapshot;
const render = (snapshot: Snapshot, draft = model) =>
  renderToStaticMarkup(
    <ModelPrice
      model={draft}
      connectionId="c"
      state={snapshot}
      updateModel={() => {}}
      refresh={async () => {}}
    />,
  );

describe("automatic model prices", () => {
  it("shows the dated source, both values and one refresh button", () => {
    const html = render(state());
    expect(html).toContain(
      "Prix automatique, relevé sur Token Ledger le 22/12/2026 (Anthropic). Actualisé une fois par jour.",
    );
    expect(html).toContain('value="4"');
    expect(html).toContain('value="20"');
    expect(html.match(/Actualiser les prix/g)).toHaveLength(1);
    expect(html).toContain(
      "Seul l’identifiant du modèle est envoyé à Token Ledger.",
    );
  });
  it("shows stale and retained price warnings", () => {
    const html = render(state({ ...ok, stale: true }, "price_unavailable"));
    expect(html).toContain("Prix ancien");
    expect(html).toContain(
      "Dernier prix connu, relevé sur Token Ledger le 22/12/2026 (Anthropic).",
    );
    expect(html).toContain(
      "Token Ledger ne répond pas, dernier prix conservé.",
    );
    expect(html).not.toContain('role="alert"');
  });
  it.each([
    [
      "pending",
      "Prix indisponible : Token Ledger n’a pas encore de prix pour ce modèle. Saisissez-le à la main.",
    ],
    [
      "not_found",
      "Prix indisponible : ce modèle n’est pas dans Token Ledger. Saisissez-le à la main.",
    ],
    ["unknown", "Recherche du prix…"],
  ] as const)("shows %s", (status, text) => {
    expect(
      render(state({ ...ok, status, input: null, output: null })),
    ).toContain(text);
  });
  it("shows service failure without a price", () => {
    expect(
      render(
        state(
          { ...ok, status: "unknown", input: null, output: null },
          "price_unavailable",
        ),
      ),
    ).toContain(
      "Prix indisponible : Token Ledger ne répond pas. Nouvel essai automatique ; vous pouvez le saisir à la main.",
    );
  });
  it("shows manual pricing and a return to automatic", () => {
    const html = render(state(), { ...model, input_price: 7 });
    expect(html).toContain("Prix saisi à la main, il n’est pas actualisé.");
    expect(html).toContain("Revenir au prix automatique (4 $ / 20 $)");
  });
  it("does not show a source or button for local models", () => {
    const html = render(state({ ...ok, status: "local" }));
    expect(html).not.toContain('role="status"');
    expect(html).not.toContain("Actualiser les prix");
  });
  it("does not reuse the saved model price for a different or empty upstream", () => {
    expect(render(state(), { ...model, upstream: "other" })).toContain(
      "Recherche du prix…",
    );
    const html = render(state(), { ...model, upstream: "" });
    expect(html).not.toContain('role="status"');
    expect(html).toMatch(/disabled=""[^>]*>Actualiser les prix/);
  });
  it("copies the displayed other value on edit and returns to auto when both are emptied", () => {
    const manual = editPrice(model, ok, "input_price", "7");
    expect([manual.input_price, manual.output_price]).toEqual([7, 20]);
    const cleared = editPrice(manual, ok, "input_price", "");
    const automatic = editPrice(cleared, ok, "output_price", "");
    expect([automatic.input_price, automatic.output_price]).toEqual([
      null,
      null,
    ]);
  });
  it("disables refresh during a snapshot refresh", () => {
    const s = state();
    s.prices.refreshing = true;
    expect(render(s)).toMatch(/disabled=""[^>]*>Actualisation…/);
  });
  it("ignores errors and prices belonging to a different or unsaved upstream", () => {
    expect(
      render(state(ok, "price_unavailable"), { ...model, upstream: "other" }),
    ).toContain("Recherche du prix…");
    const s = state();
    s.config.connections[0].models = [];
    expect(render(s)).toContain("Recherche du prix…");
  });
  it("leaves local models unchanged and shows no source line", () => {
    const s = state({
      ...ok,
      status: "local",
      input: null,
      output: null,
      provider: null,
      checked_at: null,
    });
    expect(pricedModels(s)[0]).toEqual(model);
    expect(render(s)).not.toContain("Token Ledger");
    expect(render(s)).not.toContain("Actualiser les prix");
  });
  it("uses automatic prices only for automatic models", () => {
    const s = state();
    expect(pricedModels(s)[0]).toMatchObject({
      input_price: 4,
      output_price: 20,
    });
    s.config.connections[0].models = [{ ...model, input_price: 8 }];
    expect(pricedModels(s)[0]).toMatchObject({
      input_price: 8,
      output_price: null,
    });
  });
});
