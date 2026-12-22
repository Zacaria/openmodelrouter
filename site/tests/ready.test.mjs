import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
test("both languages link the exact public GitHub repository", () => {
  for (const lang of ["en", "fr"]) {
    const html = readFileSync(`src/templates/${lang}.html`, "utf8");
    assert.match(
      html,
      /<a\b[^>]*href="https:\/\/github\.com\/Zacaria\/openmodelrouter"[^>]*>[\s\S]*?GitHub[\s\S]*?<\/a\s*>/,
    );
    assert.doesNotMatch(html, /github\.com\/Zacaria\/open-model-router/i);
  }
});
test("built landing contains the real desktop screenshots in both languages", () => {
  for (const lang of ["en", "fr"]) {
    const html = readFileSync(`dist/${lang}/index.html`, "utf8");
    for (const name of ["status", "inspector", "effort", "receipt"])
      assert.match(html, new RegExp(`/assets/app/${name}\\.webp`));
    assert.doesNotMatch(html, /scenario-explorer|data-scenario=/);
    assert.match(html, /ANTHROPIC_AUTH_TOKEN/);
    assert.match(html, /Anthropic\s+Messages/);
    assert.match(
      html,
      lang === "fr" ? /données synthétiques/ : /synthetic example data/,
    );
    assert.doesNotMatch(
      html,
      /Requests from a Terminal-Bench run|Requêtes d&#x27;un run Terminal-Bench/,
    );
  }
});
