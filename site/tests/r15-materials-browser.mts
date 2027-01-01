import { chromium } from "@playwright/test";
import { createServer } from "node:http";
import { readFile, mkdtemp, rm, mkdir } from "node:fs/promises";
import { resolve, join, dirname } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";
import { R15_SOURCE_DELTA_SHA256 } from "../scripts/r15-materials.ts";

const site = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const root = resolve(process.env.OMR_TEST_BUILT_DIR || join(site, "dist"));
const server = createServer(async (req, res) => {
  try {
    const path = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
    // Exercise a host that serves the index without redirecting the URL.
    const target =
      path === "/assets/materials/0.3.2"
        ? path + "/index.html"
        : path.endsWith("/")
          ? path + "index.html"
          : path;
    const file = resolve(root, "." + target);
    if (!file.startsWith(root + "/")) return res.writeHead(403).end();
    const bytes = await readFile(file);
    res.setHeader(
      "Content-Type",
      file.endsWith(".html")
        ? "text/html; charset=utf-8"
        : file.endsWith(".css")
          ? "text/css; charset=utf-8"
          : /\.(?:m?js)$/.test(file)
            ? "text/javascript; charset=utf-8"
            : "application/octet-stream",
    );
    res.end(bytes);
  } catch {
    res.writeHead(404).end();
  }
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));
const tmp = await mkdtemp(join(tmpdir(), "omr-r15-browser-"));
let browser: Awaited<ReturnType<typeof chromium.launch>> | undefined;
try {
  browser = await chromium.launch({
    executablePath: process.env.BROWSER_PATH || "/usr/bin/brave-browser",
    headless: true,
    chromiumSandbox: true,
  });
  const context = await browser.newContext({ acceptDownloads: true });
  for (const lang of ["en", "fr"])
    for (const width of [320, 390, 1280]) {
      const page = await context.newPage();
      await page.setViewportSize({ width, height: 800 });
      const css = page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/styles.css",
      );
      const js = page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/landing.mjs",
      );
      await page.goto(`http://127.0.0.1:${server.address().port}/${lang}/`);
      assert.match((await css).headers()["content-type"], /^text\/css/);
      assert.match((await js).headers()["content-type"], /^text\/javascript/);
      assert.ok(
        await page.evaluate(() =>
          [...document.styleSheets].some(
            (sheet) => sheet.href?.endsWith("/styles.css") && sheet.cssRules.length > 0,
          ),
        ),
        "stylesheet must be applied",
      );
      const github = page.locator("footer").getByRole("link", { name: "GitHub", exact: true });
      const headerGithub = page
        .locator("header")
        .getByRole("link", { name: "GitHub", exact: true });
      assert.equal(await headerGithub.count(), 1);
      assert.ok(await headerGithub.isVisible());
      assert.equal(
        await headerGithub.getAttribute("href"),
        "https://github.com/Zacaria/openmodelrouter",
      );
      const alignment = await github.evaluate((el) => {
        // biome-ignore lint/style/noNonNullAssertion: A missing icon must fail this test.
        const svg = el.querySelector("svg")!.getBoundingClientRect();
        const range = document.createRange();
        // biome-ignore lint/style/noNonNullAssertion: A link without content must fail this test.
        range.selectNodeContents(el.lastChild!);
        const text = range.getBoundingClientRect();
        return {
          display: getComputedStyle(el).display,
          difference: Math.abs((svg.top + svg.bottom - text.top - text.bottom) / 2),
        };
      });
      assert.equal(alignment.display, "flex");
      assert.ok(alignment.difference <= 2, JSON.stringify(alignment));
      assert.equal(await github.count(), 1);
      assert.ok(await github.isVisible());
      assert.equal(await github.getAttribute("href"), "https://github.com/Zacaria/openmodelrouter");
      const output = process.env.OMR_BROWSER_OUTPUT;
      if (output) {
        await mkdir(output, { recursive: true });
        await page.screenshot({
          path: join(output, `${lang}-${width}-header.png`),
        });
        await github.scrollIntoViewIfNeeded();
        await page.screenshot({
          path: join(output, `${lang}-${width}-footer.png`),
        });
      }
      const headerBox = await headerGithub.boundingBox();
      const menu = page.locator(".menu-toggle");
      if (width <= 640) {
        assert.ok(await menu.isVisible());
        const menuBox = await menu.boundingBox();
        // biome-ignore lint/style/noNonNullAssertion: A missing element box must fail this test.
        assert.ok(headerBox!.x + headerBox!.width <= menuBox!.x);
        await menu.click();
        assert.equal(await menu.getAttribute("aria-expanded"), "true");
        await menu.click();
      } else {
        const downloadBox = await page.locator(".header-cta").boundingBox();
        // biome-ignore lint/style/noNonNullAssertion: A missing header box must fail this test.
        assert.ok(downloadBox && headerBox!.x + headerBox!.width <= downloadBox.x);
      }
      await headerGithub.focus();
      assert.ok(await headerGithub.evaluate((el) => document.activeElement === el));
      await github.focus();
      assert.ok(await github.evaluate((el) => document.activeElement === el));
      await page.route("https://github.com/Zacaria/openmodelrouter", (route) =>
        route.fulfill({
          status: 200,
          contentType: "text/html",
          body: "GitHub test",
        }),
      );
      await Promise.all([
        page.waitForURL("https://github.com/Zacaria/openmodelrouter"),
        page.keyboard.press("Enter"),
      ]);
      assert.equal(page.url(), "https://github.com/Zacaria/openmodelrouter");
      await page.goBack();
      await headerGithub.click();
      assert.equal(page.url(), "https://github.com/Zacaria/openmodelrouter");
      await page.goBack();
      await headerGithub.focus();
      await Promise.all([
        page.waitForURL("https://github.com/Zacaria/openmodelrouter"),
        page.keyboard.press("Enter"),
      ]);
      assert.equal(page.url(), "https://github.com/Zacaria/openmodelrouter");
      await page.goBack();
      await github.click();
      assert.equal(page.url(), "https://github.com/Zacaria/openmodelrouter");
      await page.goBack();
      await page.goto(`http://127.0.0.1:${server.address().port}/assets/materials/0.3.2/`);
      assert.equal(new URL(page.url()).pathname, "/assets/materials/0.3.2/");
      const dimensions = await page.evaluate(() => ({
        viewport: document.documentElement.clientWidth,
        content: document.documentElement.scrollWidth,
      }));
      assert.ok(
        dimensions.content <= dimensions.viewport,
        `source page overflows at ${dimensions.viewport}px`,
      );
      const href = await page
        .locator('a[href="/assets/materials/0.3.2/rebuild.tar"]')
        .getAttribute("href");
      assert.equal(
        // biome-ignore lint/style/noNonNullAssertion: A missing href must fail this test.
        new URL(href!, "http://localhost/assets/materials/0.3.2").pathname,
        "/assets/materials/0.3.2/rebuild.tar",
      );
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.locator('a[href="/assets/materials/0.3.2/rebuild.tar"]').click(),
      ]);
      const path = join(tmp, `${lang}.tar`);
      await download.saveAs(path);
      assert.equal(
        createHash("sha256")
          .update(await readFile(path))
          .digest("hex"),
        R15_SOURCE_DELTA_SHA256,
      );
      await page.goto(`http://127.0.0.1:${server.address().port}/assets/materials/0.3.2`);
      assert.equal(new URL(page.url()).pathname, "/assets/materials/0.3.2");
      const directLink = page.locator('a[href="/assets/materials/0.3.2/rebuild.tar"]');
      assert.equal(await directLink.count(), 1);
      const [directDownload] = await Promise.all([
        page.waitForEvent("download"),
        directLink.click(),
      ]);
      const directPath = join(tmp, `${lang}-direct.tar`);
      await directDownload.saveAs(directPath);
      assert.equal(
        createHash("sha256")
          .update(await readFile(directPath))
          .digest("hex"),
        R15_SOURCE_DELTA_SHA256,
      );
      await page.close();
      console.log(`${lang} ${width}px: source route and exact download PASS`);
    }
  await context.close();
} finally {
  if (browser) await browser.close();
  await new Promise((done) => server.close(done));
  await rm(tmp, { recursive: true, force: true });
}
