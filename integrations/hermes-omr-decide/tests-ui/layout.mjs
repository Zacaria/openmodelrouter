import assert from "node:assert/strict";
import { open, run } from "./lib.mjs";
const views = ["overview", "overview&metric=latency", "overview&metric=errors", "decisions"];
await run(
  [1280, 1024, 390].flatMap((width) =>
    ["light", "dark"].map((theme) => [
      `${width} ${theme}`,
      async () => {
        for (const view of views) {
          const { page, errors } = await open({ width, theme, query: "?tab=" + view });
          await page.locator(".omr-table").first().waitFor();
          assert.deepEqual(
            await page
              .locator(".omr-root button:visible, .omr-root select:visible, .omr-root summary")
              .evaluateAll((nodes) =>
                nodes.filter((n) => n.offsetHeight < 44).map((n) => n.textContent),
              ),
            [],
          );
          // Nothing leaves the screen, inner boxes included.
          assert.deepEqual(
            await page
              .locator(".omr-root *:visible")
              .evaluateAll((nodes) =>
                nodes
                  .filter(
                    (n) =>
                      !n.closest(".omr-sr-only") &&
                      n.getBoundingClientRect().right > innerWidth + 1,
                  )
                  .map((n) => n.className),
              ),
            [],
          );
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),
            false,
          );
          assert.deepEqual(errors, []);
          await page.close();
        }
      },
    ]),
  ),
);
