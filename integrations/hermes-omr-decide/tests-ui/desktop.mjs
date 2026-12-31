import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { open, run, data } from "./lib.mjs";
await run([
  [
    "desktop registration and hash navigation",
    async () => {
      const { page, errors } = await open();
      await page.route("http://omr.test/**", async (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path === "/desktop-test")
          return route.fulfill({
            contentType: "text/html",
            body: `<!doctype html><html><head><script src="/react.js"></script><script src="/react-dom.js"></script><script type="importmap">{"imports":{"react":"/react-module.js","react/jsx-runtime":"/jsx.js","@hermes/plugin-sdk":"/sdk.js"}}</script></head><body><div id="root"></div><script type="module">
      import plugin from '/plugin.js';
      const entries=[];
      const data=${JSON.stringify(data)};
      const ctx={rest:async path=>data[path.split('?')[0].replace(/^\\//,'')]||{},onEvent(){},onDispose(){},register(entry){entries.push(entry)},registerMany(values){entries.push(...values)}};
      plugin.register(ctx); window.entries=entries;
      ReactDOM.createRoot(document.getElementById('root')).render(entries.find(x=>x.id==='page').render());
      </script></body></html>`,
          });
        if (path === "/plugin.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: readFileSync(new URL("../desktop/plugin.js", import.meta.url)),
          });
        if (path === "/react-module.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: "export const {createElement,Fragment,useState,useEffect,useRef,useMemo,useId,useSyncExternalStore}=window.React;",
          });
        if (path === "/jsx.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: "export const jsx=(type,props)=>window.React.createElement(type,props);",
          });
        if (path === "/sdk.js")
          return route.fulfill({
            contentType: "text/javascript",
            body: "export const CHAT_OVERLAY_AREA='overlay',ROUTES_AREA='routes',SIDEBAR_NAV_AREA='nav'; export const useChatOverlay=()=>({});",
          });
        return route.fallback();
      });
      await page.goto("http://omr.test/desktop-test#/omr");
      await page.getByText("86 erreurs").waitFor();
      assert.deepEqual(await page.evaluate(() => window.entries.map((x) => x.id)), [
        "selection",
        "page",
        "nav",
      ]);
      assert.equal(await page.locator('style[data-plugin="omr-decide"]').count(), 1);
      await page.getByRole("tab", { name: "Décisions" }).click();
      assert.match(new URL(page.url()).hash, /tab=decisions/);
      assert.deepEqual(errors, []);
      await page.close();
    },
  ],
]);
