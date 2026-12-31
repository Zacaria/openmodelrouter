import { open, run, output } from "./lib.mjs";
import assert from "node:assert/strict";
const names = [
  "Choix du modèle des chats",
  "Préférence de routage",
  "Modèle et effort des chats",
  "Seuils des chats",
  "Modèles OMR par niveau",
  "Seuils des modèles OMR",
  "Effort des modèles OMR",
  "Mode par défaut",
  "Fournisseurs",
  "Journal",
];
const button = (page, name) =>
  page.getByRole("button", { name: "Périmètre : " + name, exact: true });
const tip = (page, b) => page.locator('[id="' + b + '"]');
async function setup(options = {}) {
  const result = await open({ query: "?tab=settings", ...options });
  await result.page.getByRole("heading", { name: "Routage des chats" }).waitFor();
  return result;
}
await run([
  [
    "all scopes and descriptions",
    async () => {
      const { page } = await setup();
      for (const name of names) {
        const b = button(page, name);
        assert.equal(await b.count(), 1, name);
        const t = tip(page, await b.getAttribute("aria-describedby"));
        assert.equal(await t.getAttribute("role"), "tooltip");
        assert.deepEqual(await t.locator("dt").allTextContents(), [
          "Agit sur",
          "N’agit pas sur",
          "Prend effet",
        ]);
        assert.equal(await t.locator("dd").count(), 3);
        for (const row of await t.locator("dd").allTextContents()) assert.ok(row.trim());
      }
      await page.close();
    },
  ],
  [
    "hover and keyboard",
    async () => {
      const { page } = await setup();
      const b = button(page, names[0]);
      await b.hover();
      const t = tip(page, await b.getAttribute("aria-describedby"));
      assert.equal(await t.isVisible(), true);
      await t.hover();
      assert.equal(await t.isVisible(), true);
      await page.mouse.move(1, 1);
      await page.waitForTimeout(250);
      assert.equal(await t.isVisible(), false);
      await page.getByRole("switch", { name: "OMR choisit le modèle de mes chats" }).focus();
      await page.keyboard.press("Tab");
      assert.equal(await b.evaluate((e) => document.activeElement === e), true);
      assert.equal(await t.isVisible(), true);
      await page.keyboard.press("Escape");
      assert.equal(await t.isVisible(), false);
      assert.equal(await b.evaluate((e) => document.activeElement === e), true);
      await page.keyboard.press("Tab");
      assert.equal(await t.isVisible(), false);
      await page.close();
    },
  ],
  [
    "mouse pin and exclusive scope",
    async () => {
      const { page } = await setup();
      const a = button(page, names[0]),
        b = button(page, names[1]);
      const ta = tip(page, await a.getAttribute("aria-describedby")),
        tb = tip(page, await b.getAttribute("aria-describedby"));
      await a.hover();
      await a.click();
      assert.equal(await ta.isVisible(), true);
      await page.mouse.move(1, 1);
      await page.waitForTimeout(250);
      assert.equal(await ta.isVisible(), true);
      await b.focus();
      assert.equal(await ta.isVisible(), false);
      assert.equal(await tb.isVisible(), true);
      await page.close();
    },
  ],
  [
    "touch toggle and outside",
    async () => {
      const { page } = await setup({ width: 390, hasTouch: true });
      const b = button(page, names[0]);
      const t = tip(page, await b.getAttribute("aria-describedby"));
      await b.tap();
      assert.equal(await t.isVisible(), true);
      await b.tap();
      assert.equal(await t.isVisible(), false);
      await b.tap();
      await page.locator("h1").first().tap();
      assert.equal(await t.isVisible(), false);
      await page.close();
    },
  ],
  ...[390, 1280].flatMap((width) =>
    ["light", "dark"].map((theme) => [
      "geometry " + width + " " + theme,
      async () => {
        const { page, errors } = await setup({ width, theme });
        for (const name of names) {
          const b = button(page, name);
          await b.scrollIntoViewIfNeeded();
          await b.focus();
          const t = tip(page, await b.getAttribute("aria-describedby"));
          assert.equal(await t.isVisible(), true, name);
          const r = await t.evaluate((e) => {
            const r = e.getBoundingClientRect(),
              hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            return {
              left: r.left,
              right: r.right,
              top: r.top,
              bottom: r.bottom,
              hit: e.contains(hit),
              overflow: document.documentElement.scrollWidth > innerWidth,
            };
          });
          assert.ok(
            r.left >= -1 &&
              r.right <= width + 1 &&
              r.top >= -1 &&
              r.bottom <= 900 + 1 &&
              r.hit &&
              !r.overflow,
            name + " " + JSON.stringify(r),
          );
          const size = await b.evaluate((e) => [e.offsetWidth, e.offsetHeight]);
          assert.ok(size[0] >= 44 && size[1] >= 44, name);
          if (name === names[0])
            await page.screenshot({ path: output + "/scope-" + width + "-" + theme + ".png" });
          await page.keyboard.press("Escape");
        }
        assert.deepEqual(errors, []);
        await page.close();
      },
    ]),
  ),
]);
