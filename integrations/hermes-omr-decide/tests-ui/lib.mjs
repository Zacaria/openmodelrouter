// Set PLAYWRIGHT_MODULE, REACT_UMD, REACT_DOM_UMD and CHROMIUM to local installations.
import { readFileSync, mkdirSync } from "node:fs";
import { data as reading } from "./fixtures.mjs";
import { settings } from "./fixtures-settings.mjs";
export const data = { ...reading, settings };
export const output = process.env.TMPDIR + "/omr-ui";
const root = new URL("../", import.meta.url);
const files = {
  "/": "tests-ui/harness.html",
  "/index.js": "dashboard/dist/index.js",
  "/style.css": "dashboard/dist/style.css",
};
let browser;

/** Open the page on invented data. `respond(method, name, url, body)` may return {status, json} for one API call.
 *  `plugin`, `dist` and `fixtures` open another plugin's page in the same harness. */
export async function open({
  width = 1280,
  theme = "light",
  query = "?days=7",
  respond = () => undefined,
  hasTouch = false,
  plugin = "omr-decide",
  dist = "",
  fixtures = data,
} = {}) {
  mkdirSync(output, { recursive: true });
  browser ??= await (await import(process.env.PLAYWRIGHT_MODULE)).chromium.launch({
    executablePath: process.env.CHROMIUM,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({
      viewport: { width, height: 900 },
      locale: "fr-FR",
      hasTouch,
    }),
    errors = [],
    requests = [];
  page.setDefaultTimeout(30000);
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route("http://omr.test/**", async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname;
    if (path.startsWith("/api/")) {
      const name = path.slice(`/api/plugins/${plugin}/`.length),
        body = request.postDataJSON?.() ?? null;
      requests.push({ method: request.method(), name, url, body });
      const custom = await respond(request.method(), name, url, body);
      const fixture =
        name === "decisions" && url.searchParams.has("before")
          ? fixtures.decisionsPage2
          : fixtures[name];
      return custom
        ? route.fulfill({ status: custom.status || 200, json: custom.json })
        : route.fulfill({ json: fixture || {} });
    }
    let content;
    if (path === "/react.js")
      content = readFileSync(process.env.REACT_UMD + "/react.development.js");
    else if (path === "/react-dom.js")
      content = readFileSync(process.env.REACT_DOM_UMD + "/react-dom.development.js");
    else if (files[path])
      content = readFileSync(new URL(path !== "/" && dist ? dist + path : files[path], root));
    else return route.fulfill({ status: 404 });
    if (path === "/" && theme === "dark")
      content = content.toString().replace('<html lang="fr">', '<html lang="fr" class="dark">');
    return route.fulfill({
      body: content,
      contentType: path.endsWith(".js")
        ? "text/javascript"
        : path.endsWith(".css")
          ? "text/css"
          : "text/html",
    });
  });
  await page.goto("http://omr.test/" + query);
  return { page, errors, requests };
}

/** Run named checks one after the other; exit 1 when one fails. */
export async function run(checks) {
  let failed = 0;
  for (const [name, check] of checks) {
    try {
      await check();
      console.log("PASS", name);
    } catch (e) {
      failed++;
      console.log("FAIL", name, "\n", e);
    }
  }
  await browser?.close();
  process.exit(failed ? 1 : 0);
}
