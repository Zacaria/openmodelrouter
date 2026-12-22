import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { isLocalConnection, priceTerm, PriceLookup } from "./price-lookup";
import type { Connection, Model } from "../types";

const connection = (
  url: string,
  subscription?: Connection["subscription"],
) => ({ id: "c", name: "c", url, models: [], subscription });

describe("price lookup", () => {
  it("prefills a bounded term without model prefix or trailing date", () => {
    expect(priceTerm("models/claude-haiku-4-5-20251001")).toBe(
      "claude-haiku-4-5",
    );
    expect(priceTerm("vendor/model-2025-10-01")).toBe("vendor/model");
    expect(priceTerm("x".repeat(101))).toHaveLength(100);
  });
  it("excludes local connections but not subscriptions or invalid URLs", () => {
    for (const host of [
      "localhost",
      "api.localhost",
      "server.local",
      "127.9.0.1",
      "[::1]",
      "0.0.0.0",
      "10.1.2.3",
      "172.31.0.1",
      "192.168.3.4",
    ])
      expect(isLocalConnection(connection(`http://${host}/v1`))).toBe(true);
    for (const host of ["172.32.0.1", "example.com"])
      expect(isLocalConnection(connection(`https://${host}/v1`))).toBe(false);
    expect(isLocalConnection(connection("http://127.0.0.1", "nous"))).toBe(
      false,
    );
    expect(isLocalConnection(connection("not a url"))).toBe(false);
  });
  it("starts closed with privacy notice and no lookup", () => {
    const model = { upstream: "test" } as Model;
    const html = renderToStaticMarkup(
      <PriceLookup model={model} updateModel={() => {}} />,
    );
    expect(html).toContain("Chercher le prix");
    expect(html).toContain("Seul le nom du modèle est envoyé à Token Ledger.");
    expect(html).not.toContain("Autre modèle");
  });
});
