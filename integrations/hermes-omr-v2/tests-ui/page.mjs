// Set PLAYWRIGHT_MODULE, REACT_UMD, REACT_DOM_UMD and CHROMIUM to local installations. Data is invented.
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { open, run } from "../../hermes-omr-decide/tests-ui/lib.mjs";

const captures = process.env.TMPDIR + "/omr-v2-captures";
mkdirSync(captures, { recursive: true });

// Thirty days that end on an invented today, six projects and « Sans projet ».
const today = "2026-01-30",
  holeDay = "2026-01-26",
  negativeDay = "2026-01-28";
const shift = (day, by) =>
  new Date(Date.parse(day + "T12:00:00Z") + by * 86400000).toISOString().slice(0, 10);
const projects = [
  ["p_ate", "Atelier", 410000],
  ["p_bou", "Boutique", 260000],
  ["p_car", "Cartographie", 170000],
  ["p_dic", "Dictée", 90000],
  [null, null, 60000],
  ["p_edi", "Éditeur de partitions", 45000],
  ["p_fan", "Fanfare", 20000],
];
function cell(day, index, rate) {
  const n = Math.round((Date.parse(day) - Date.parse("2026-01-01")) / 86400000);
  const negative = day === negativeDay && index === 3;
  if (day === holeDay || (index && !negative && (n + index) % 5 === 0)) return null;
  const tokens = negative
    ? -190000
    : Math.round(projects[index][2] * (0.35 + ((n * 7 + index * 3) % 11) / 9));
  return {
    buffered: 3 + ((n + index) % 9),
    queries: (n * 2 + index) % 6,
    tokens_avoided: tokens,
    cost_avoided_usd: tokens * rate,
    unpriced: index === 2 && n % 9 === 0 ? 1 : 0,
  };
}
const nothing = {
  buffered: null,
  queries: null,
  tokens_avoided: null,
  cost_avoided_usd: null,
  unpriced: null,
};
function add(cells) {
  const known = cells.filter(Boolean);
  if (!known.length) return null;
  return Object.fromEntries(
    Object.keys(nothing).map((key) => {
      const values = known.map((c) => c[key]).filter((v) => v != null);
      return [key, values.length ? values.reduce((a, b) => a + b, 0) : null];
    }),
  );
}
/** What GET buffer answers for the period of `url`; `first` is the first measured day, `rate` a price per token. */
function answer(url, { first = "2026-01-01", rate = 5e-6, enabled = true } = {}) {
  const q = url.searchParams,
    end = q.get("end") || today,
    start = q.get("start") || shift(today, 1 - Number(q.get("days") || 7));
  if (end > today)
    return {
      status: 422,
      json: { detail: { code: "invalid", message: "La période est invalide." } },
    };
  const dates = [];
  for (let day = start; day <= end; day = shift(day, 1)) dates.push(day);
  const rows = projects
    .map(([id, name], index) => {
      const daily = dates.map((day) => (day < first ? null : cell(day, index, rate)));
      return { id, name, total: add(daily), daily };
    })
    .filter((p) => p.total)
    .sort((a, b) => b.total.tokens_avoided - a.total.tokens_avoided);
  const daily = dates.map((_, i) => add(rows.map((p) => p.daily[i])));
  return {
    json: {
      enabled,
      since: first + "T09:00:00Z",
      today,
      dates,
      total: add(daily) || nothing,
      daily,
      projects: rows,
    },
  };
}
const respondWith = (options) => (method, _name, url, body) =>
  method === "POST" ? { json: { enabled: body.enabled } } : answer(url, options);
const page_ = ({ data, respond, ...options } = {}) =>
  open({
    plugin: "omr-v2",
    dist: new URL("../dashboard/dist", import.meta.url).href,
    query: "",
    respond: respond || respondWith(data),
    hasTouch: options.width === 390,
    ...options,
  });

const flip = (page) =>
  page.getByRole("switch", { name: "Mettre de côté les gros résultats d’outils" });
const slider = (page) => page.getByRole("slider");
const clean = (value) => value.replace(/[\u00a0\u202f]/g, " ");
const text = async (locator) => clean(await locator.textContent());
const figure = (page, label) => page.locator(".omr-figure", { hasText: label }).locator("strong");
const figures = async (page) =>
  (await page.locator(".omr-figure strong").allTextContents()).map(clean);
const row = (page, name) =>
  page.locator(".omr-v2-projects tbody tr", { has: page.locator("th", { hasText: name }) });
const day = (page, date) => page.locator(`.omr-v2-day[data-day="${date}"]`);
const legend = async (page) =>
  (await page.locator(".omr-v2-legend li").allTextContents()).map(clean);
const swatches = (page) =>
  page.locator(".omr-v2-legend li i").evaluateAll((all) => all.map((e) => e.className));
const yLabels = async (page) => (await page.locator(".omr-v2-y span").allTextContents()).map(clean);
const search = (page) => new URL(page.url()).search;
const ready = (page) => page.locator(".omr-v2-chart").waitFor();
const lastRead = (requests) => requests.filter((r) => r.method === "GET").at(-1).url.search;
/** Centre of the column `index` of `count`, in viewport pixels. */
async function column(page, index, count) {
  await slider(page).scrollIntoViewIfNeeded();
  const box = await slider(page).boundingBox();
  return { x: box.x + (box.width * (index + 0.5)) / count, y: box.y + box.height / 2 };
}

/** One finger from `from` to `to`, through the browser's input pipeline so that it can scroll. */
async function swipe(page, cdp, from, to) {
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [from] });
  for (let i = 1; i <= 10; i++) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [
        { x: from.x + ((to.x - from.x) * i) / 10, y: from.y + ((to.y - from.y) * i) / 10 },
      ],
    });
    await page.waitForTimeout(16);
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}

async function layout(page) {
  const found = await page.evaluate(() => {
    const shown = (e) => e.getClientRects().length && !e.closest(".omr-sr-only");
    const xs = [...document.querySelectorAll(".omr-v2-x span")]
      .filter(shown)
      .map((e) => e.getBoundingClientRect())
      .sort((a, b) => a.left - b.left);
    return {
      overflow: document.documentElement.scrollWidth - window.innerWidth,
      crowded: xs.filter((r, i) => i && r.left < xs[i - 1].right + 4).length,
      outside: [
        ...document.querySelectorAll(
          ".omr-v2-x span,.omr-v2-tag,.omr-v2-legend b,.omr-figure strong",
        ),
      ]
        .filter(shown)
        .filter((e) => {
          const r = e.getBoundingClientRect(),
            box = e.closest("article,.omr-figure").getBoundingClientRect();
          return r.left < box.left || r.right > box.right;
        })
        .map((e) => e.textContent),
      low: [...document.querySelectorAll("button,select,input,summary")]
        .filter(shown)
        .filter((e) => e.offsetHeight < 44)
        .map((e) => e.outerHTML),
      small: [...document.querySelectorAll(".omr-root *")]
        .filter(shown)
        .filter(
          (e) =>
            [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) &&
            parseFloat(getComputedStyle(e).fontSize) < 12,
        )
        .map((e) => e.outerHTML),
    };
  });
  assert.deepEqual(found, { overflow: 0, crowded: 0, outside: [], low: [], small: [] });
}

await run([
  [
    "projects add up to the total; a hole is hatched and reads « non mesuré »",
    async () => {
      const { page, errors, requests } = await page_();
      await ready(page);
      assert.equal(lastRead(requests), "?days=7");
      const rows = await page
        .locator(".omr-v2-projects tbody tr")
        .evaluateAll((all) =>
          all.map((tr) => [
            tr.querySelector("th").textContent,
            ...[...tr.querySelectorAll("td")].map((td) => td.textContent),
          ]),
        );
      const number = (value) => Number(value.replace(/[^\d,-]/g, "").replace(",", "."));
      assert.equal(rows.length, 8);
      assert.equal(rows.at(-1)[0], "Total");
      assert.ok(rows.some((r) => r[0] === "Sans projet"));
      for (const i of [1, 3, 4])
        assert.equal(
          rows.slice(0, -1).reduce((sum, r) => sum + number(r[i]), 0),
          number(rows.at(-1)[i]),
        );
      assert.match(clean(rows.at(-1)[1]), /^\d \d{3} \d{3}$/);
      assert.match(await text(figure(page, "Tokens évités")), / M$/);
      assert.match(
        await text(page.locator(".omr-figure", { hasText: "Coût évité" })),
        /\$estimation, tarif API/,
      );
      assert.equal((await legend(page)).length, 5);
      assert.match((await legend(page)).at(-1), /^Autres projets/);
      assert.equal(await page.locator(".omr-v2-day").count(), 7);
      assert.match(await day(page, holeDay).getAttribute("class"), /omr-hatch/);
      assert.equal(await day(page, holeDay).locator("i").count(), 0);
      assert.equal(await day(page, today).evaluate((e) => getComputedStyle(e).opacity), "0.5");
      await day(page, holeDay).hover({ force: true });
      assert.match(await text(page.locator(".omr-v2-tag")), /26 janv\. · non mesuré$/);
      assert.ok((await legend(page)).every((line) => line.endsWith("non mesuré")));
      const below = await day(page, negativeDay).locator(".omr-v2-below").boundingBox(),
        zero = await page.locator(".omr-v2-zero").boundingBox();
      assert.ok(
        below.height >= 2 && below.y >= zero.y - 1,
        "the negative segment hangs under the zero line",
      );
      const labels = await yLabels(page);
      assert.equal(new Set(labels).size, labels.length);
      assert.ok(labels.some((l) => l.startsWith("-")));
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "the cost toggle keeps ranking and swatches, and small costs stay readable",
    async () => {
      const { page, errors } = await page_({ data: { rate: 4e-9 } });
      await ready(page);
      const names = async () => await page.locator(".omr-v2-legend li span").allTextContents(),
        before = [await names(), await swatches(page)];
      await page.getByRole("button", { name: "Coût" }).click();
      assert.equal(await text(page.locator(".omr-v2-chart h2")), "Coût évité par jour");
      assert.equal(search(page), "?days=7&metric=cost");
      assert.equal(
        await page.getByRole("button", { name: "Coût" }).getAttribute("aria-pressed"),
        "true",
      );
      assert.deepEqual([await names(), await swatches(page)], before);
      const labels = await yLabels(page);
      assert.equal(new Set(labels).size, labels.length);
      assert.ok(
        labels.length > 2 && labels.filter((l) => l !== "0").every((l) => /^-?0,00\d+ \$$/.test(l)),
        labels.join(" | "),
      );
      await page.screenshot({ path: `${captures}/1280-light-small-cost.png`, fullPage: true });
      await page.getByRole("button", { name: "Tokens" }).click();
      assert.equal(search(page), "?days=7");
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "a row click filters figures, chart and address; a second click clears it",
    async () => {
      const { page, errors, requests } = await page_();
      await ready(page);
      const total = await figures(page),
        boutique = row(page, "Boutique"),
        swatch = await boutique.locator("i").getAttribute("class");
      const reads = requests.length;
      await boutique.locator("td").first().click();
      assert.equal(await text(page.locator(".omr-v2-chip span")), "Projet : Boutique");
      assert.equal(search(page), "?days=7&project=p_bou");
      assert.equal(await boutique.locator("button").getAttribute("aria-pressed"), "true");
      assert.match(await boutique.getAttribute("class"), /omr-v2-chosen/);
      const cells = (await boutique.locator("td").allTextContents()).map(clean);
      assert.deepEqual((await figures(page)).slice(1), cells.slice(1));
      assert.notDeepEqual(await figures(page), total);
      assert.deepEqual(await swatches(page), [swatch]);
      assert.ok(
        await page
          .locator(".omr-v2-segment")
          .evaluateAll(
            (all, series) => all.length && all.every((e) => e.classList.contains(series)),
            swatch.split(" ")[1],
          ),
      );
      // 25 January has no row for Boutique: a hole for this project only.
      assert.match(await day(page, "2026-01-25").getAttribute("class"), /omr-hatch/);
      assert.equal(await page.locator(".omr-v2-projects tbody tr").count(), 8);
      await page.screenshot({ path: `${captures}/1280-light-filtered.png`, fullPage: true });
      await boutique.locator("td").nth(2).click();
      assert.equal(await page.locator(".omr-v2-chip").count(), 0);
      assert.equal(search(page), "?days=7");
      assert.deepEqual(await figures(page), total);
      const none = page.getByRole("button", { name: "Sans projet" });
      await none.focus();
      await page.keyboard.press("Enter");
      assert.equal(search(page), "?days=7&project=none");
      assert.equal(await none.getAttribute("aria-pressed"), "true");
      await page.getByRole("button", { name: "Tous les projets" }).click();
      assert.equal(search(page), "?days=7");
      assert.equal(requests.length, reads);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "period, project and metric come back from the address and by Back",
    async () => {
      const { page, errors, requests } = await page_({
        query: "?days=30&project=p_ate&metric=cost",
      });
      await ready(page);
      const select = page.locator("select");
      assert.equal(lastRead(requests), "?days=30");
      assert.equal(await select.inputValue(), "30");
      assert.equal(await text(page.locator(".omr-v2-chip span")), "Projet : Atelier");
      assert.equal(
        await page.getByRole("button", { name: "Coût" }).getAttribute("aria-pressed"),
        "true",
      );
      await select.selectOption("14");
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 14);
      assert.equal(search(page), "?days=14&project=p_ate&metric=cost");
      await page.goBack();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 30);
      assert.equal(await select.inputValue(), "30");
      assert.equal(await page.getByRole("button", { name: "Annuler" }).count(), 0);
      await page.getByLabel("Du").fill("2026-01-05");
      await page.getByLabel("au", { exact: true }).fill("2026-01-12");
      await page.getByRole("button", { name: "Appliquer" }).click();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 8);
      assert.equal(search(page), "?start=2026-01-05&end=2026-01-12&project=p_ate&metric=cost");
      assert.equal(lastRead(requests), "?start=2026-01-05&end=2026-01-12");
      assert.equal(await select.inputValue(), "custom");
      assert.equal(await select.locator("option:checked").textContent(), "Personnalisée");
      await page.getByRole("button", { name: "Annuler" }).click();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 30);
      assert.equal(await select.inputValue(), "30");
      assert.equal(await page.getByRole("button", { name: "Annuler" }).count(), 0);
      await page.goBack();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 8);
      await page.reload();
      await ready(page);
      assert.equal(await page.getByLabel("Du").inputValue(), "2026-01-05");
      await page.getByRole("button", { name: "Annuler" }).click();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 30);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "invalid values fall back to 7 days; an unknown project keeps the filter",
    async () => {
      for (const query of [
        "?days=90",
        "?days=x&metric=no",
        "?start=2026-01-12&end=2026-01-05",
        "?start=2026-02-31&end=2026-03-02",
        "?start=2024-01-01&end=2026-01-05",
        "?start=2026-02-01&end=2026-02-03",
      ]) {
        const { page, errors, requests } = await page_({ query });
        await ready(page);
        assert.equal(lastRead(requests), "?days=7", query);
        assert.equal(await page.locator("select").inputValue(), "7", query);
        assert.deepEqual(errors, []);
        await page.close();
      }
      const { page, errors } = await page_({ query: "?project=p_zzz" });
      await ready(page);
      assert.equal(await text(page.locator(".omr-v2-chip span")), "Projet : inconnu");
      assert.deepEqual(await figures(page), Array(4).fill("non mesuré"));
      assert.equal(await page.locator(".omr-v2-day.omr-hatch").count(), 7);
      assert.equal(await page.locator(".omr-v2-projects tbody tr").count(), 8);
      await page.getByRole("button", { name: "Tous les projets" }).click();
      assert.equal(await page.locator(".omr-v2-day.omr-hatch").count(), 1);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "the chart reads with the keyboard",
    async () => {
      const { page, errors } = await page_();
      await ready(page);
      const value = async () => clean(await slider(page).getAttribute("aria-valuetext")),
        totals = await legend(page);
      await slider(page).focus();
      assert.notEqual(await slider(page).evaluate((e) => getComputedStyle(e).outlineStyle), "none");
      assert.match(await value(), /^aujourd’hui · [\d,]+ (k|M)$/);
      await page.keyboard.press("Home");
      assert.match(await value(), /^sam\. 24 janv\. · /);
      assert.equal(await slider(page).getAttribute("aria-valuenow"), "0");
      assert.equal(await text(page.locator(".omr-v2-tag")), await value());
      assert.notDeepEqual(await legend(page), totals);
      await page.keyboard.press("ArrowRight");
      assert.match(await value(), /^dim\. 25 janv\./);
      await page.keyboard.press("ArrowLeft");
      assert.match(await value(), /^sam\. 24 janv\./);
      await page.keyboard.press("End");
      assert.match(await value(), /^aujourd’hui/);
      await page.keyboard.press("Escape");
      assert.equal(await page.locator(".omr-v2-tag").count(), 0);
      assert.deepEqual(await legend(page), totals);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "hover does not move the page; a mouse drag selects a range and Annuler undoes it",
    async () => {
      const { page, errors, requests } = await page_();
      await ready(page);
      const places = () =>
        page.locator(".omr-v2-legend li,.omr-v2-legend b,.omr-v2-projects").evaluateAll((all) =>
          all.map((e) => {
            const r = e.getBoundingClientRect();
            return [r.x, r.y, r.width, r.height].map(Math.round);
          }),
        );
      const from = await column(page, 1, 7),
        to = await column(page, 4, 7),
        still = await places();
      for (let i = 0; i < 7; i++) {
        const over = await column(page, i, 7);
        await page.mouse.move(over.x, over.y);
        assert.equal(await page.locator(".omr-v2-hover").count(), 1);
        assert.deepEqual(await places(), still, "column " + i);
      }
      await page.mouse.move(from.x, from.y);
      await page.mouse.down();
      await page.mouse.move(to.x, to.y, { steps: 8 });
      assert.equal(await text(page.locator(".omr-v2-readout")), "25 janv. → 28 janv. · 4 jours");
      assert.equal(await text(page.locator(".omr-v2-tag")), "25 janv. → 28 janv. · 4 jours");
      assert.equal(await page.locator(".omr-v2-brush").count(), 1);
      assert.equal(await page.locator(".omr-v2-dim").count(), 2);
      await page.screenshot({ path: `${captures}/1280-light-brush.png` });
      await page.mouse.up();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 4);
      assert.equal(search(page), "?start=2026-01-25&end=2026-01-28");
      assert.equal(lastRead(requests), "?start=2026-01-25&end=2026-01-28");
      await page.getByRole("button", { name: "Annuler" }).click();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 7);
      assert.equal(search(page), "?days=7");
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "on touch, a vertical swipe scrolls, a tap reads a day, a horizontal drag selects",
    async () => {
      const { page, errors, requests } = await page_({ width: 390 });
      await ready(page);
      const cdp = await page.context().newCDPSession(page),
        at = await column(page, 3, 7),
        reads = requests.length;
      const before = await page.evaluate(() => scrollY);
      await swipe(page, cdp, at, { x: at.x + 10, y: at.y - 200 });
      await page.waitForFunction((y) => scrollY > y + 100, before);
      await page.waitForTimeout(300);
      assert.equal(await page.locator(".omr-v2-brush").count(), 0);
      assert.equal(requests.length, reads);
      const tap = await column(page, 1, 7);
      await page.touchscreen.tap(tap.x, tap.y);
      assert.match(await text(page.locator(".omr-v2-tag")), /^dim\. 25 janv\. · /);
      await layout(page);
      await page.screenshot({ path: `${captures}/390-light-tap.png` });
      const from = await column(page, 1, 7),
        to = await column(page, 5, 7);
      await swipe(page, cdp, from, to);
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 5);
      assert.equal(search(page), "?start=2026-01-25&end=2026-01-29");
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "placeholders on first read and period change, pulsing also with reduced motion",
    async () => {
      for (const width of [1280, 390]) {
        let release,
          held = true;
        const { page, errors } = await page_({
          width,
          respond: async (_method, _name, url) => {
            if (held) await new Promise((done) => (release = done));
            return answer(url);
          },
        });
        await page.emulateMedia({ reducedMotion: "reduce" });
        const loading = page.getByRole("status", { name: "Chargement" });
        for (const step of ["first", "period"]) {
          await loading.waitFor();
          assert.equal(await page.locator(".omr-v2-tile").count(), 4);
          assert.equal(await page.locator(".omr-v2-ghost-chart").count(), 1);
          assert.equal(await page.locator(".omr-figure,.omr-v2-chart,.omr-v2-projects").count(), 0);
          assert.ok(
            (await page.locator("select").isEnabled()) &&
              (await page.getByRole("button", { name: "Appliquer" }).isEnabled()),
          );
          assert.ok(
            (await page.evaluate(
              () =>
                document
                  .getAnimations()
                  .filter((a) => a.animationName === "omr-v2-pulse" && a.playState === "running")
                  .length,
            )) > 8,
          );
          await page.screenshot({
            path: `${captures}/${width}-loading-${step}.png`,
            fullPage: true,
          });
          held = false;
          release();
          await ready(page);
          assert.equal(await loading.count(), 0);
          if (step === "first") {
            held = true;
            await page.locator("select").selectOption("14");
          }
        }
        assert.deepEqual(errors, []);
        await page.close();
      }
    },
  ],
  [
    "an empty period: « non mesuré », an all-hatched chart and no table",
    async () => {
      for (const width of [1280, 390]) {
        const { page, errors } = await page_({ width, data: { first: "2027-01-01" } });
        await ready(page);
        assert.deepEqual(await figures(page), Array(4).fill("non mesuré"));
        assert.equal(await page.locator(".omr-v2-day.omr-hatch").count(), 7);
        assert.equal(await text(page.locator(".omr-v2-gap")), "Aucune mesure sur cette période");
        assert.equal(
          await page
            .locator(".omr-v2-projects,.omr-v2-segment,.omr-v2-y span,.omr-v2-legend")
            .count(),
          0,
        );
        await layout(page);
        await page.screenshot({ path: `${captures}/${width}-light-empty.png`, fullPage: true });
        assert.deepEqual(errors, []);
        await page.close();
      }
    },
  ],
  [
    "404, other failure, retry; a failed period change shows no figures of another period",
    async () => {
      for (const [status, message] of [
        [404, "Cette page s’affichera au prochain redémarrage de Hermes."],
        [500, "Impossible de lire les données."],
      ]) {
        let fail = true;
        const { page, errors } = await page_({
          respond: (_method, _name, url) =>
            fail ? { status, json: { detail: "x" } } : answer(url),
        });
        await page.getByText(message).waitFor();
        assert.equal(await page.locator(".omr-figure,.omr-v2-loading,[role=switch]").count(), 0);
        fail = false;
        await page.getByRole("button", { name: "Réessayer" }).click();
        await ready(page);
        assert.equal(await page.getByRole("alert").count(), 0);
        fail = true;
        await page.locator("select").selectOption("30");
        await page.getByText(message).waitFor();
        assert.equal(await page.locator(".omr-figure,.omr-v2-loading,.omr-v2-chart").count(), 0);
        assert.equal(await flip(page).count(), 1);
        await page.screenshot({
          path: `${captures}/1280-light-error-${status}.png`,
          fullPage: true,
        });
        fail = false;
        await page.locator("select").selectOption("7");
        await ready(page);
        assert.equal(await page.getByRole("alert").count(), 0);
        assert.deepEqual(errors, []);
        await page.close();
      }
    },
  ],
  [
    "a late answer of an older period is ignored",
    async () => {
      let release;
      const { page, errors } = await page_({
        respond: async (_method, _name, url) => {
          if (url.search === "?days=30") await new Promise((done) => (release = done));
          return answer(url);
        },
      });
      await ready(page);
      const late = page.waitForResponse((r) => r.url().endsWith("days=30"));
      await page.locator("select").selectOption("30");
      await page.getByRole("status", { name: "Chargement" }).waitFor();
      await page.locator("select").selectOption("14");
      await ready(page);
      const shown = await figures(page);
      release();
      await late;
      await page.waitForTimeout(100);
      assert.equal(await page.locator(".omr-v2-day").count(), 14);
      assert.deepEqual(await figures(page), shown);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "the switch acts at once, posts the new state and rolls back a failed save",
    async () => {
      let release,
        failing = false,
        enabled = true;
      const { page, errors, requests } = await page_({
        respond: async (method, _name, url, body) => {
          if (method !== "POST") return answer(url, { enabled });
          await new Promise((done) => (release = done));
          if (failing)
            return { status: 409, json: { detail: "Réglage verrouillé par un autre processus." } };
          enabled = body.enabled;
          return { json: { enabled } };
        },
      });
      const on =
        "Un gros résultat entre résumé dans la discussion. Le reste est gardé et le modèle peut le relire.";
      const off = "Chaque résultat d’outil entre en entier dans la discussion.";
      await page.getByText(on).waitFor();
      const shown = await figures(page);
      await flip(page).click();
      await page.getByText(off).waitFor();
      assert.equal(await flip(page).getAttribute("aria-checked"), "false");
      assert.ok(await flip(page).isDisabled());
      // A period read during the save still shows its figures, without taking the switch back.
      await page.locator("select").selectOption("14");
      await ready(page);
      assert.equal(await flip(page).getAttribute("aria-checked"), "false");
      release();
      await page.waitForFunction(() => !document.querySelector("[role=switch]").disabled);
      assert.deepEqual(
        requests.filter((r) => r.method === "POST").map((r) => [r.name, r.body]),
        [["buffer", { enabled: false }]],
      );
      await page.locator("select").selectOption("7");
      await ready(page);
      assert.deepEqual(await figures(page), shown);
      failing = true;
      await flip(page).click();
      await page.getByText(on).waitFor();
      release();
      await page.getByRole("alert").waitFor();
      assert.equal(
        await text(page.getByRole("alert")),
        "Réglage verrouillé par un autre processus.",
      );
      assert.equal(await flip(page).getAttribute("aria-checked"), "false");
      assert.ok(!(await flip(page).isDisabled()));
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "refresh every 60 s while visible: no placeholders, selection kept, old figures on failure",
    async () => {
      let fail = false;
      const { page, errors, requests } = await page_({
        respond: (_method, _name, url) =>
          fail ? { status: 500, json: { detail: "x" } } : answer(url),
      });
      await page.clock.install();
      await page.reload();
      await ready(page);
      await row(page, "Atelier").locator("td").first().click();
      await slider(page).focus();
      await page.keyboard.press("Home");
      const reads = requests.length,
        shown = await figures(page);
      await page.evaluate(() =>
        Object.defineProperty(document, "hidden", { configurable: true, get: () => true }),
      );
      await page.clock.runFor(61000);
      assert.equal(requests.length, reads);
      await page.evaluate(() =>
        Object.defineProperty(document, "hidden", { configurable: true, get: () => false }),
      );
      const fresh = page.waitForResponse(/buffer/);
      await page.clock.runFor(60000);
      await fresh;
      assert.equal(await page.locator(".omr-v2-loading").count(), 0);
      assert.equal(await slider(page).getAttribute("aria-valuenow"), "0");
      assert.equal(await page.locator(".omr-v2-chip").count(), 1);
      fail = true;
      await page.clock.runFor(60000);
      await page.getByText("Impossible de lire les données.").waitFor();
      assert.equal(requests.length, reads + 2);
      assert.deepEqual(await figures(page), shown);
      assert.equal(await page.locator(".omr-v2-chart").count(), 1);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
  [
    "layout at 1280, 700 and 390, light and dark, with captures",
    async () => {
      const views = [
        ["7", "", {}],
        ["30", "?days=30", {}],
        ["filtered", "?days=30&project=p_car", {}],
        ["cost", "?days=30&metric=cost", {}],
        ["one-day", "", { first: today }],
        ["late-start", "?days=30", { first: "2026-01-19" }],
      ];
      for (const width of [1280, 700, 390])
        for (const theme of ["light", "dark"])
          for (const [name, query, data] of views) {
            const { page, errors } = await page_({ width, theme, query, data });
            await ready(page);
            await layout(page);
            const plot = await slider(page).boundingBox();
            assert.equal(plot.height, width === 390 ? 260 : 360);
            if (data.first)
              assert.match(
                await text(page.locator(".omr-v2-gap")),
                /^non mesuré avant le (30|19)\/01$/,
              );
            await page.screenshot({
              path: `${captures}/${width}-${theme}-${name}.png`,
              fullPage: true,
            });
            await page.getByText("Comment c’est calculé").click();
            assert.match(
              await text(page.locator("details")),
              /8 000 pour une lecture de fichier.*serveur Hermes.*« Sans projet ».*Mesuré depuis le \d\d\/01\./s,
            );
            const end = await column(
              page,
              (await page.locator(".omr-v2-day").count()) - 1,
              await page.locator(".omr-v2-day").count(),
            );
            await page.mouse.move(end.x, end.y);
            await layout(page);
            assert.deepEqual(errors, []);
            await page.close();
          }
    },
  ],
  [
    "desktop bundle: page and nav, its own API, the address in the hash",
    async () => {
      const source = readFileSync(new URL("../desktop/plugin.js", import.meta.url), "utf8");
      // The dashboard has no global React: the harness does, so only the text can tell.
      assert.doesNotMatch(
        readFileSync(new URL("../dashboard/dist/index.js", import.meta.url), "utf8"),
        /(?<![\w.])React\./,
      );
      assert.deepEqual(
        [...source.matchAll(/^import .* from '([^']+)';$/gm)].map((m) => m[1]),
        ["@hermes/plugin-sdk", "react"],
      );
      const { page, errors } = await page_();
      const fixture = Object.fromEntries(
        ["7", "30"].map((days) => [days, answer(new URL("http://omr.test/?days=" + days)).json]),
      );
      await page.route("http://omr.test/**", async (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path === "/desktop-test")
          return route.fulfill({
            contentType: "text/html",
            body: `<!doctype html><html><head><meta charset="utf-8"><script src="/react.js"></script><script src="/react-dom.js"></script><script type="importmap">{"imports":{"react":"/react-module.js","@hermes/plugin-sdk":"/sdk.js"}}</script></head><body><div id="root"></div><script type="module">
      import plugin from '/plugin.js';
      window.entries=[]; window.calls=[];
      const fixture=${JSON.stringify(fixture)};
      const ctx={rest:async(path,options)=>{window.calls.push([path,options]);return options.method?options.body:fixture[new URL(path,'http://x/').searchParams.get('days')]},onDispose(){},register(entry){entries.push(entry)},registerMany(values){entries.push(...values)}};
      plugin.register(ctx); window.identity=[plugin.id,plugin.name];
      ReactDOM.createRoot(document.getElementById('root')).render(entries.find(x=>x.id==='page').render());
      </script></body></html>`,
          });
        if (path === "/plugin.js")
          return route.fulfill({ contentType: "text/javascript", body: source });
        if (path === "/react-module.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: "export const {createElement,Fragment,useState,useEffect,useRef,useMemo,useId}=window.React;",
          });
        if (path === "/sdk.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: "export const ROUTES_AREA='routes',SIDEBAR_NAV_AREA='nav';",
          });
        return route.fallback();
      });
      await page.goto("http://omr.test/desktop-test#/omr-v2?project=p_ate");
      await ready(page);
      assert.equal(await text(page.locator(".omr-v2-chip span")), "Projet : Atelier");
      await page.locator("select").selectOption("30");
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 30);
      assert.equal(new URL(page.url()).hash, "#/omr-v2?days=30&project=p_ate");
      await page.goBack();
      await page.waitForFunction(() => document.querySelectorAll(".omr-v2-day").length === 7);
      assert.equal(new URL(page.url()).hash, "#/omr-v2?project=p_ate");
      await flip(page).click();
      await page.getByText("Chaque résultat d’outil entre en entier dans la discussion.").waitFor();
      assert.deepEqual(await page.evaluate(() => window.identity), ["omr-v2", "OMR"]);
      assert.deepEqual(
        await page.evaluate(() =>
          window.entries.map((x) => [x.id, x.area, x.data.path, x.data.label ?? x.title]),
        ),
        [
          ["page", "routes", "/omr-v2", "OMR"],
          ["nav", "nav", "/omr-v2", "OMR"],
        ],
      );
      assert.deepEqual(
        await page.evaluate(() => [window.entries[1].order, window.entries[1].data.codicon]),
        [41, "pulse"],
      );
      assert.deepEqual(await page.evaluate(() => [window.calls[0], window.calls.at(-1)]), [
        ["/buffer?days=7", {}],
        ["/buffer", { method: "POST", body: { enabled: false } }],
      ]);
      assert.equal(await page.locator('style[data-plugin="omr-v2"]').count(), 1);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
]);
