import { open, run } from "./lib.mjs";
import { settings } from "./fixtures-settings.mjs";
import assert from "node:assert/strict";
const clone = (x) => JSON.parse(JSON.stringify(x));
const section = (page, title) =>
  page.locator("section").filter({ has: page.getByRole("heading", { name: title, exact: true }) });
const chatTitle = "Routage des chats";
const engineTitle = "Modèles OMR (Éco, Équilibré, Qualité)";
async function setup(options = {}) {
  const state = clone(settings);
  Object.assign(state, options.overrides || {});
  const result = await open({
    width: options.width || 1280,
    theme: options.theme || "light",
    query: "?tab=settings",
    respond: async (method, name, url, body) => {
      const custom = await options.respond?.(method, name, url, body, state);
      if (custom) return custom;
      if (method === "GET" && name === "settings") return { json: state };
      if (method === "POST" && name === "settings/engine/apply") {
        state.engine.pending = false;
        return { json: {} };
      }
      if (method === "POST" && name.startsWith("settings/")) {
        const [, key, action] = name.split("/");
        if (!action) state[key].values = clone(body.values);
        state[key].revision += "-new";
        return { json: { section: key, settings: state[key], applied: true } };
      }
    },
  });
  await result.page.getByRole("heading", { name: chatTitle }).waitFor();
  return { ...result, state };
}
await run([
  [
    "sections, switches and independent drafts",
    async () => {
      const { page, requests, errors } = await setup();
      const plugin = section(page, "Réglages du plugin");
      await plugin.getByRole("textbox", { name: "Fournisseurs" }).fill("unsaved");
      await page.getByRole("switch", { name: "OMR choisit le modèle de mes chats" }).click();
      await page.getByText("Réglages enregistrés").waitFor();
      const r = requests.find((x) => x.name === "settings/plugin" && x.method === "POST");
      assert.deepEqual(r.body, {
        revision: "fiction-plugin-1",
        values: { enabled: false, providers: "anthropic, openai", log_selection: true },
      });
      assert.equal(
        await plugin.getByRole("textbox", { name: "Fournisseurs" }).inputValue(),
        "unsaved",
      );
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "preset, keyboard, pointer, bounds and decimal validation",
    async () => {
      const { page } = await setup();
      const chat = section(page, chatTitle);
      const first = chat.locator(".omr-set-share").first();
      const before = await first.textContent();
      await chat.getByRole("button", { name: "Éco", exact: true }).click();
      assert.notEqual(await first.textContent(), before);
      const slider = chat.getByRole("slider").first();
      await slider.focus();
      await page.keyboard.press("ArrowRight");
      assert.equal(await slider.getAttribute("aria-valuenow"), "0.36");
      await page.keyboard.press("End");
      assert.equal(await slider.getAttribute("aria-valuenow"), "0.74");
      const second = chat.getByRole("slider").nth(1);
      const box = await slider.boundingBox();
      const target = await second.boundingBox();
      await page.mouse.move(box.x + box.width / 2, box.y + 30);
      await page.mouse.down();
      await page.mouse.move(target.x + target.width / 2 + 100, target.y + 30);
      await page.mouse.up();
      assert.ok(
        Number(await slider.getAttribute("aria-valuenow")) <=
          Number(await second.getAttribute("aria-valuenow")) - 0.009,
      );
      const input = chat.getByRole("spinbutton").first();
      await input.fill("0,3");
      await input.press("Enter");
      assert.equal(await slider.getAttribute("aria-valuenow"), "0.3");
      await input.fill("erreur");
      await input.blur();
      assert.equal(await input.getAttribute("aria-invalid"), "true");
      assert.equal(await chat.getByRole("button", { name: "Enregistrer" }).isDisabled(), true);
      await page.close();
    },
  ],
  [
    "save and undo use new revision",
    async () => {
      const { page, requests } = await setup();
      const chat = section(page, chatTitle);
      await chat.getByRole("button", { name: "Qualité" }).click();
      await chat.getByRole("button", { name: "Enregistrer" }).click();
      await page.getByText("Réglages enregistrés").waitFor();
      const req = requests.find((x) => x.name === "settings/chat" && x.method === "POST");
      assert.equal(req.body.revision, "fiction-chat-1");
      assert.equal(req.body.values.levels.length, 3);
      assert.deepEqual(req.body.values.thresholds, [0.1, 0.45]);
      await page.getByRole("button", { name: "Annuler", exact: true }).click();
      await page.getByText("Réglage précédent rétabli").waitFor();
      assert.equal(
        requests.find((x) => x.name === "settings/chat/undo").body.revision,
        "fiction-chat-1-new",
      );
      await page.close();
    },
  ],
  ...[409, 422, 502].map((code) => [
    "error " + code,
    async () => {
      const { page } = await setup({
        respond: (method, name) =>
          method === "POST" && name === "settings/chat"
            ? { status: code, json: { detail: { message: "Message serveur " + code } } }
            : undefined,
      });
      const chat = section(page, chatTitle);
      await chat.getByRole("button", { name: "Éco" }).click();
      await chat.getByRole("button", { name: "Enregistrer" }).click();
      await chat.getByRole("alert").waitFor();
      assert.match(
        await chat.getByRole("alert").textContent(),
        code === 409 ? /Les réglages ont changé ailleurs/ : new RegExp("Message serveur " + code),
      );
      if (code === 409) await chat.getByRole("button", { name: "Recharger" }).click();
      else assert.equal(await chat.getByRole("button", { name: "Enregistrer" }).isEnabled(), true);
      await page.close();
    },
  ]),
  [
    "pending apply confirmation",
    async () => {
      const state = clone(settings.engine);
      state.pending = true;
      const { page, requests } = await setup({ overrides: { engine: state } });
      const engine = section(page, engineTitle);
      await engine.getByRole("button", { name: "Appliquer maintenant" }).click();
      assert.equal(requests.filter((x) => x.name === "settings/engine/apply").length, 0);
      await engine
        .getByRole("button", { name: "Couper les réponses en cours et appliquer" })
        .click();
      await page.waitForTimeout(100);
      assert.deepEqual(requests.find((x) => x.name === "settings/engine/apply").body, {});
      await page.close();
    },
  ],
  [
    "subtitles name the saved models",
    async () => {
      const engine = clone(settings.engine);
      engine.values.levels = ["alpha-1", "beta-2", "beta-2"].map((model) => ({ model }));
      const { page } = await setup({ overrides: { engine } });
      const text = (title) => section(page, title).locator(".omr-set-subtitle").textContent();
      assert.equal(
        await text(chatTitle),
        "Pour les chats ouverts sur Opus. OMR y choisit entre claude-haiku-5-5, claude-sonnet-5-6 et claude-opus-5-6.",
      );
      assert.equal(
        await text(engineTitle),
        "Pour les demandes omr/… : cartes Kanban envoyées en omr/economy et chats où un modèle OMR est choisi. OMR y choisit entre alpha-1 et beta-2.",
      );
      await section(page, engineTitle).getByRole("combobox").first().selectOption("gpt-6.1-sol");
      assert.match(await text(engineTitle), /alpha-1 et beta-2/);
      await page.close();
    },
  ],
  [
    "unsupported reason",
    async () => {
      const engine = { supported: false, reason: "Non disponible sur cet appareil." };
      const { page } = await setup({ overrides: { engine } });
      assert.match(
        await section(page, engineTitle).textContent(),
        /Non disponible sur cet appareil/,
      );
      await page.close();
    },
  ],
  ...[390, 1280].map((width) => [
    "layout " + width,
    async () => {
      const { page, errors } = await setup({ width });
      const issues = await page.locator(".omr-set").evaluate((root) =>
        [
          ...root.querySelectorAll(
            "button,select,input:not([type=radio]),label:has([type=radio]),[role=slider]",
          ),
        ]
          .filter((e) => {
            const r = e.getBoundingClientRect();
            return (
              r.width &&
              (r.left < -1 ||
                r.right > innerWidth + 1 ||
                r.height < 43 ||
                (r.width < 43 && e.getAttribute("role") === "slider"))
            );
          })
          .map((e) => e.outerHTML.slice(0, 200)),
      );
      assert.deepEqual(issues, []);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ]),
]);
