import assert from "node:assert/strict";
import { open, run } from "./lib.mjs";
await run([
  [
    "404 and retry",
    async () => {
      const { page } = await open({
        respond: (_method, name) =>
          name === "overview" ? { status: 404, json: { detail: "not found" } } : undefined,
      });
      await page.getByText("Cette page s’affichera au prochain redémarrage de Hermes.").waitFor();
      assert.ok(await page.getByRole("button", { name: "Réessayer" }).count());
      await page.close();
    },
  ],
  [
    "refresh keeps old data",
    async () => {
      let fail = false;
      const { page } = await open({
        respond: (_method, name) =>
          fail && name === "overview" ? { status: 500, json: { detail: "failed" } } : undefined,
      });
      await page.getByText("86 erreurs").waitFor();
      fail = true;
      await page.getByRole("button", { name: "Actualiser" }).click();
      await page.getByText(/actualisation impossible/).waitFor();
      assert.ok(await page.getByText("86 erreurs").count());
      await page.close();
    },
  ],
]);
