import assert from "node:assert/strict";
import { open, run } from "./lib.mjs";
await run([
  [
    "tabs, URL and back",
    async () => {
      const { page, errors } = await open();
      await page.getByRole("tab", { name: "Vue d’ensemble" }).waitFor();
      await page.getByRole("tab", { name: "Vue d’ensemble" }).focus();
      await page.keyboard.press("ArrowRight");
      assert.equal(new URL(page.url()).searchParams.get("tab"), "decisions");
      await page.getByRole("button", { name: "30 j" }).click();
      assert.equal(new URL(page.url()).searchParams.get("days"), "30");
      await page.goBack();
      await page.waitForFunction(() => new URL(location.href).searchParams.get("days") !== "30");
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
]);
