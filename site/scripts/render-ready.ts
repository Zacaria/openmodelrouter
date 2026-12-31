import { readFileSync } from "node:fs";
import type { Download } from "../src/lib/downloads.ts";

export type Language = "en" | "fr";
const templates = Object.fromEntries(
  ["en", "fr"].map((lang) => [
    lang,
    readFileSync(
      new URL(`../src/templates/${lang}.html`, import.meta.url),
      "utf8",
    )
      .replaceAll('hidden=""', "hidden")
      .replaceAll('href=""', 'href="#main"')
      .replace("<script defer src=", '<script defer="" src=')
      .replace(/<button(?![^>]*\btype=)/g, '<button type="button"')
      .replace(
        /<div\s+aria-label="([^"]+)"\s+class="(download-panel|package-options)"/g,
        '<div role="group" aria-label="$1" class="$2"',
      )
      .replace(
        '<div class="package-table" role="list">',
        '<ul class="package-table">',
      )
      .replace("<!--packages--></div>", "<!--packages--></ul>"),
  ]),
);
const tbench: {
  task_count: number;
  arms: Record<"sol" | "omr" | "terra", { usd: number; solved: number }>;
} = JSON.parse(
  readFileSync(
    new URL(
      "../assets/savings/terminal-bench-2.0-2026-11-18.json",
      import.meta.url,
    ),
    "utf8",
  ),
);
type Bench = {
  task_count: number;
  arms: Record<string, { usd: number; solved: number }>;
};
const loadBench = (file: string): Bench =>
  JSON.parse(
    readFileSync(new URL(`../assets/savings/${file}`, import.meta.url), "utf8"),
  );
const swebench = loadBench("claude-swebench-2026-12-22.json");
const direct = loadBench("claude-direct-omr-2026-12-23.json");
const escapeHTML = (text: string) =>
  text.replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ]!,
  );

export function renderPage(lang: Language, downloads: Download[]) {
  const fr = lang === "fr";
  const saved = Math.round(
    ((tbench.arms.sol.usd - tbench.arms.omr.usd) / tbench.arms.sol.usd) * 100,
  );
  const chart = (
    bench: Bench,
    names: string[],
    labels: string[],
    verb: string,
  ) => {
    const maxCost = Math.max(...names.map((name) => bench.arms[name].usd));
    return names
      .map((name, index) => {
        const arm = bench.arms[name];
        const width = arm.usd / maxCost;
        const label = labels[index];
        const cost = fr
          ? `${arm.usd.toFixed(2).replace(".", ",")} $`
          : `$${arm.usd.toFixed(2)}`;
        const solved = `${arm.solved}/${bench.task_count} ${verb}`;
        const value = `<span class="tbench-solved">${escapeHTML(solved)}</span>`;
        return `<li class="tbench-row${name === "omr" ? " tbench-omr" : ""}${width < 0.45 ? " is-short" : ""}"><span class="tbench-label">${escapeHTML(label)}</span><span class="tbench-cost">${escapeHTML(cost)}</span><span class="tbench-track" style="--w:${width.toFixed(4)}"><span class="tbench-bar" style="--w:${width.toFixed(4)}">${width < 0.45 ? "" : value}</span>${width < 0.45 ? value : ""}</span></li>`;
      })
      .join("");
  };
  const percentage = (bench: Bench, baseline: string) =>
    `${Math.round((1 - bench.arms.omr.usd / bench.arms[baseline].usd) * 100)}${fr ? " " : ""}%`;
  const money = (usd: number) =>
    fr ? `${usd.toFixed(2).replace(".", ",")} $` : `$${usd.toFixed(2)}`;
  const sweLead = fr
    ? `Sur ${swebench.task_count} tâches, OMR en a résolu ${swebench.arms.omr.solved}, comme Opus, pour ${percentage(swebench, "opus")} de moins. Haiku seul en a résolu ${swebench.arms.haiku.solved}, pour ${money(swebench.arms.haiku.usd)}.`
    : `On ${swebench.task_count} tasks, OMR solved ${swebench.arms.omr.solved}, like Opus, for ${percentage(swebench, "opus")} less. Haiku alone solved ${swebench.arms.haiku.solved}, for ${money(swebench.arms.haiku.usd)}.`;
  const directLead = fr
    ? `Claude en direct en a réussi ${direct.arms.direct.solved}, OMR ${direct.arms.omr.solved}. OMR a coûté ${percentage(direct, "direct")} de moins et n’a rien pris sur le quota Claude.`
    : `Claude direct completed ${direct.arms.direct.solved}, OMR ${direct.arms.omr.solved}. OMR cost ${percentage(direct, "direct")} less and used none of the Claude quota.`;
  const labels = { macos: "macOS", windows: "Windows", linux: "Linux" };
  const unavailable = fr ? "Aucun paquet disponible." : "No package available.";
  const versions = new Set(downloads.map((d) => d.version));
  const version = versions.size === 1 ? downloads[0]?.version : undefined;
  const versionLabel = version
    ? `v${version}`
    : downloads.length
      ? fr
        ? "Installateurs"
        : "Installers"
      : "—";
  const release = {
    packages: downloads.map((d) => ({
      version: d.version,
      sourceCommit: d.sourceCommit,
      os: d.os,
      arch: d.arch,
      format: d.file.split(".").at(-1),
      bytes: d.bytes,
      file: d.file,
      sha256: d.sha256,
      prerelease: d.prerelease,
      url: d.href,
      checksumUrl: `${d.href}.sha256`,
      notes: [
        d.prerelease ? (fr ? "Préversion" : "Prerelease") : "",
        d.trust === "windows-unsigned"
          ? fr
            ? "Windows peut afficher un avertissement de sécurité : cet installateur n’est pas signé."
            : "Windows may show a security warning: this installer is not signed."
          : "",
      ]
        .filter(Boolean)
        .join(" · "),
    })),
  };
  const rows =
    release.packages
      .map((d) => {
        const arch =
          d.os === "macos" && d.arch === "arm64" ? "Apple Silicon" : d.arch;
        return `<li><strong>${labels[d.os]} · ${arch}</strong><span>v${escapeHTML(d.version)} · .${d.format} · ${(d.bytes / 1e6).toLocaleString(lang, { maximumFractionDigits: 1, minimumFractionDigits: 1 })} MB</span><a href="${d.url}" download="${d.file}">${fr ? "Télécharger" : "Download"}</a><a href="${d.checksumUrl}">SHA-256</a><p class="package-notes">${escapeHTML(d.notes)}</p></li>`;
      })
      .join("") || `<li><p>${unavailable}</p></li>`;
  return (
    templates[lang]
      .replace(
        '"__RELEASE_DATA__"',
        JSON.stringify(release).replace(/</g, "\\u003c"),
      )
      .replace("<!--packages-->", rows)
      .replace("<!--tbench-saved-->", `${saved}${fr ? " " : ""}%`)
      .replace("<!--tbench-tasks-->", String(tbench.task_count))
      .replace(
        "<!--tbench-chart-->",
        chart(
          tbench,
          ["sol", "omr", "terra"],
          fr
            ? [
                "Sol 6.1 tout du long",
                "OMR, même abonnement Codex",
                "Terra 6.1 tout du long",
              ]
            : [
                "Sol 6.1 all the way",
                "OMR, same Codex subscription",
                "Terra 6.1 all the way",
              ],
          fr ? "résolues" : "solved",
        ),
      )
      .replace("<!--swe-lead-->", escapeHTML(sweLead))
      .replace("<!--direct-lead-->", escapeHTML(directLead))
      .replace(
        "<!--swe-chart-->",
        chart(
          swebench,
          ["opus", "omr", "haiku"],
          fr
            ? [
                "Opus 5.6 tout du long",
                "OMR, modèles Claude",
                "Haiku 5.5 tout du long",
              ]
            : [
                "Opus 5.6 all the way",
                "OMR, Claude models",
                "Haiku 5.5 all the way",
              ],
          fr ? "résolues" : "solved",
        ),
      )
      .replace(
        "<!--direct-chart-->",
        chart(
          direct,
          ["direct", "omr"],
          fr ? ["Claude en direct", "OMR"] : ["Claude direct", "OMR"],
          fr ? "réussies" : "passed",
        ),
      )
      .replaceAll("<!--version-->", escapeHTML(versionLabel))
      // The export snapshot has a fixed releaseMeta in its localized UI catalogue.
      .replace(
        /"releaseMeta":\s*"[^"]*"/,
        `"releaseMeta":${JSON.stringify(downloads.length ? versionLabel : unavailable)}`,
      )
  );
}
