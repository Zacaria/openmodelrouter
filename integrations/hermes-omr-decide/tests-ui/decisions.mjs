import assert from "node:assert/strict";
import { open, run } from "./lib.mjs";
await run([
  [
    "pagination and details",
    async () => {
      const { page, errors } = await open({ query: "?tab=decisions" });
      await page.getByText("60 décisions").waitFor();
      assert.equal(await page.locator(".omr-table tbody > tr").count(), 50);
      await page.getByRole("button", { name: "Détails" }).first().click();
      assert.ok(await page.getByText(/Durée totale/).count());
      await page.getByRole("button", { name: "Voir plus" }).click();
      await page.waitForFunction(
        () => document.querySelectorAll(".omr-table tbody > tr").length === 61,
      );
      assert.equal(await page.getByRole("button", { name: "Voir plus" }).count(), 0);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
]);
