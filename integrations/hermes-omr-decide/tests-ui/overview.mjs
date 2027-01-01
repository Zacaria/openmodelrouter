import assert from "node:assert/strict";
import { open, run, data } from "./lib.mjs";
await run([
  [
    "figures, chart keyboard and filters",
    async () => {
      const { page, errors, requests } = await open();
      await page.getByText("86 erreurs").waitFor();
      assert.equal(
        data.overview.buckets.reduce((n, b) => n + (b.requests || 0), 0),
        data.overview.totals.requests,
      );
      await page.getByRole("button", { name: /Coût.*équivalent API/ }).click();
      assert.equal(await page.locator(".omr-chart-cost").count(), 1);
      await page.locator(".omr-chart").focus();
      await page.keyboard.press("ArrowRight");
      assert.ok(await page.locator(".omr-tooltip").count());
      await page.keyboard.press("Escape");
      assert.equal(await page.locator(".omr-tooltip").count(), 0);
      // Days before the first receipt are one hatched area, never empty days.
      assert.match(await page.locator(".omr-gap").textContent(), /non mesuré avant le 02\/01/);
      assert.equal(await page.locator(".omr-column").count(), 6);
      const model = page.getByRole("button", { name: /Modèle Alpha/ }).first();
      await model.click();
      assert.equal(new URL(page.url()).searchParams.get("model"), "Modèle Alpha");
      await page.waitForTimeout(300);
      assert.equal(
        requests
          .filter((r) => r.name === "overview")
          .at(-1)
          .url.searchParams.get("model"),
        "Modèle Alpha",
      );
      await page.getByRole("button", { name: "Retirer Modèle" }).click();
      assert.equal(new URL(page.url()).searchParams.get("model"), null);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "a missing figure is never zero",
    async () => {
      const empty = structuredClone(data.overview);
      Object.assign(empty.totals, {
        cost_usd: null,
        reference_usd: null,
        saving_usd: null,
        saving_ratio: null,
        fallbacks: null,
        tokens: {
          input: null,
          cache_read: null,
          cache_write: null,
          output: null,
          reasoning: null,
          total: null,
        },
        decision_ms: { count: 0, p50: null, p95: null, max: null },
      });
      const { page } = await open({
        respond: (_method, name) => (name === "overview" ? { json: empty } : undefined),
      });
      const partial = structuredClone(data.overview);
      partial.totals.unpriced = 12;
      const second = await open({
        respond: (_method, name) => (name === "overview" ? { json: partial } : undefined),
      });
      assert.match(
        await second.page.locator(".omr-figure", { hasText: "Coût" }).textContent(),
        /sans 12 demandes au prix inconnu/,
      );
      await second.page.close();
      for (const label of ["Coût", "Écart face à Opus", "Latence de décision", "Tokens"])
        assert.match(
          await page.locator(".omr-figure", { hasText: label }).textContent(),
          /non mesuré/,
        );
      assert.match(
        await page.locator(".omr-figure", { hasText: "Erreurs et replis" }).textContent(),
        /replis : non mesuré/,
      );
      await page.close();
    },
  ],
]);
