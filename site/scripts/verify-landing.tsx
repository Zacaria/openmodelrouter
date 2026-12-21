import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { renderPage } from "./render-ready.ts";
import type { Download } from "../src/lib/downloads.ts";

const [manifest, payload] = process.argv.slice(2);
if (!manifest || !payload) throw new Error("Missing manifest or payload");
const data = JSON.parse(await readFile(manifest, "utf8"));
const downloads: Download[] = data.artifacts.map((d: Download) => ({
  ...d,
  href: `/downloads/${d.version}/${d.file}`,
}));

for (const [path, lang] of [
  ["index.html", "en"],
  ["en/index.html", "en"],
  ["fr/index.html", "fr"],
] as const) {
  const actual = await readFile(join(payload, path), "utf8");
  if (actual !== renderPage(lang, downloads))
    throw new Error(`Landing mismatch: ${path}`);
}
