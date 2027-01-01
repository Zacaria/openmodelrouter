import { open, run, output } from "./lib.mjs";
import { settings } from "./fixtures-settings.mjs";
import assert from "node:assert/strict";
const clone = (x) => JSON.parse(JSON.stringify(x));
const claude = "claude-subscription-directsdk-experimental";
const level = (name, model, provider, effort, switches = false) => ({
  name,
  model,
  provider,
  effort,
  switches,
});
const levels = [
  level("haiku", "claude-haiku-5-5", claude, "low"),
  level("sonnet", "gpt-6.1-terra", "openai-codex", "high", true),
  level("opus", "claude-opus-5-6", claude, null),
];
const two = [
  level("haiku", "gpt-6-luna", "openai-codex", "low", true),
  level("sonnet", "gpt-6.1-terra", "openai-codex", "high", true),
  levels[2],
];
const valid = { valid: true, levels };
const note = "Ces modèles se règlent dans Routage › Réglages.";
const one =
  "Les réponses de gpt-6.1-terra s’affichent d’un bloc, à la fin. Si ce modèle ne répond pas, Claude prend le relais.";
const warning = "La grille de Routage est illisible : OMR utilise les modèles ci-dessous.";
async function setup(grid, options = {}) {
  const state = clone(settings);
  state.chat.grid = grid;
  const result = await open({
    query: "?tab=settings",
    ...options,
    respond: (method, name, _url, body) => {
      if (method === "GET" && name === "settings") return { json: state };
      if (method === "POST" && name === "settings/chat") {
        state.chat.values = clone(body.values);
        state.chat.revision += "-new";
        return { json: { section: "chat", settings: state.chat, applied: true } };
      }
    },
  });
  const chat = result.page
    .locator("section")
    .filter({ has: result.page.getByRole("heading", { name: "Routage des chats", exact: true }) });
  await chat.waitFor();
  return { ...result, chat };
}
await run([
  [
    "valid grid: read-only models, sentences, scope, threshold still saved",
    async () => {
      const { page, chat, requests, errors } = await setup(valid);
      assert.equal(await chat.locator("select").count(), 0);
      assert.deepEqual(
        await chat
          .locator(".omr-set-read")
          .allInnerTexts()
          .then((x) => x.map((t) => t.replace(/\n+/g, " "))),
        [
          "Modèle claude-haiku-5-5",
          "Effort Faible",
          "Modèle gpt-6.1-terra",
          "Effort Élevé",
          "Modèle claude-opus-5-6",
          "Effort Celui du chat",
        ],
      );
      const sentence = chat.getByText(note, { exact: true });
      assert.equal(await sentence.isVisible(), true);
      assert.equal(
        await sentence.evaluate((e) => !!e.closest("a,button") || !!e.querySelector("a,button")),
        false,
      );
      assert.equal(await chat.getByText(one, { exact: true }).isVisible(), true);
      assert.equal(
        await chat.locator(".omr-set-subtitle").textContent(),
        "Pour les chats ouverts sur Opus. OMR y choisit entre claude-haiku-5-5, gpt-6.1-terra et claude-opus-5-6.",
      );
      const scope = chat.getByRole("button", {
        name: "Périmètre : Modèle et effort des chats",
        exact: true,
      });
      assert.match(
        await page
          .locator('[id="' + (await scope.getAttribute("aria-describedby")) + '"]')
          .textContent(),
        /Le modèle, le fournisseur et l’effort.*Dès que la grille change dans Routage/,
      );
      const input = chat.getByRole("spinbutton").first();
      await input.fill("0,3");
      await input.press("Enter");
      await chat.getByRole("button", { name: "Enregistrer" }).click();
      await page.getByText("Réglages enregistrés").waitFor();
      const post = requests.find((x) => x.method === "POST" && x.name === "settings/chat");
      assert.deepEqual(post.body.values, {
        levels: settings.chat.values.levels,
        thresholds: [0.3, 0.625],
      });
      assert.equal(await chat.getByText(note, { exact: true }).isVisible(), true);
      assert.equal(await chat.locator("select").count(), 0);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "two other providers, then none",
    async () => {
      let { page, chat } = await setup({ valid: true, levels: two });
      assert.equal(
        await chat
          .getByText(
            "Les réponses de gpt-6-luna et gpt-6.1-terra s’affichent d’un bloc, à la fin. Si l’un d’eux ne répond pas, Claude prend le relais.",
            { exact: true },
          )
          .isVisible(),
        true,
      );
      await page.close();
      ({ page, chat } = await setup({
        valid: true,
        levels: levels.map((x) => ({ ...x, switches: false })),
      }));
      assert.equal(await chat.getByText(note, { exact: true }).isVisible(), true);
      assert.doesNotMatch(await chat.textContent(), /d’un bloc/);
      await page.close();
    },
  ],
  [
    "invalid grid: selects and warning",
    async () => {
      const { page, chat, errors } = await setup({ valid: false, levels: [] });
      assert.equal(await chat.locator("select").count(), 6);
      assert.equal(await chat.getByText(warning, { exact: true }).isVisible(), true);
      assert.doesNotMatch(await chat.textContent(), /Routage ›/);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "no grid: no mention of Routage",
    async () => {
      const { page, chat, errors } = await setup(null);
      assert.equal(await chat.locator("select").count(), 6);
      const text = await page.locator(".omr-root").textContent();
      assert.doesNotMatch(text, /Routage ›|grille|d’un bloc/);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  ...[390, 1280].flatMap((width) =>
    ["light", "dark"].map((theme) => [
      "layout " + width + " " + theme,
      async () => {
        for (const [kind, grid] of [
          ["grid", valid],
          ["grid-invalid", { valid: false, levels: [] }],
        ]) {
          const { page, chat, errors } = await setup(grid, { width, theme });
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),
            false,
          );
          assert.deepEqual(
            await chat
              .locator("*:visible")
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
          await chat.screenshot({ path: output + "/" + kind + "-" + width + "-" + theme + ".png" });
          assert.deepEqual(errors, []);
          await page.close();
        }
      },
    ]),
  ),
]);
