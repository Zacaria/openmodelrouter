import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Inspector } from "./inspector";
import { ReceiptDetails, statusLabel, Topology } from "./observability";
import type { Receipt, Config } from "../types";

const row = (index: number, status = "completed"): Receipt => ({
  request_id: `id-${index}`,
  timestamp: new Date(2026, 11, 22, 12, 0).getTime() / 1000 - index,
  mode: "automatic",
  profile: "balanced",
  status,
  model_requested: `modèle-${index}`,
  usage: {},
});
const render = (rows: Receipt[], total = rows.length, filteredOut = false) =>
  renderToStaticMarkup(
    <Inspector
      rows={rows}
      total={total}
      filteredOut={filteredOut}
      showAll={vi.fn()}
      openChat={vi.fn()}
      onOpen={vi.fn()}
    />,
  );

describe("inspecteur", () => {
  it("limite les lignes, affiche les noms et trie du plus récent au plus ancien", () => {
    const html = render(Array.from({ length: 60 }, (_, i) => row(i)).reverse());
    expect(html.match(/class="receipt"/g)).toHaveLength(50);
    expect(html).toContain("60 demandes");
    expect(html).toContain("Afficher 50 de plus");
    expect(html).toContain("Équilibré");
    expect(html).toContain("Terminée");
    expect(html.indexOf("modèle-0")).toBeLessThan(html.indexOf("modèle-49"));
    expect(html).not.toContain("modèle-50");
  });
  it("groupe les jours locaux et traduit les états inconnus", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 22, 15));
    try {
      const rows = [
        row(0, "upstream_error"),
        {
          ...row(1, "future_status"),
          timestamp: new Date(2026, 11, 21, 10).getTime() / 1000,
        },
        { ...row(2), timestamp: new Date(2026, 11, 20, 10).getTime() / 1000 },
      ];
      const html = render(rows);
      expect(html).toContain("Aujourd’hui");
      expect(html).toContain("Hier");
      expect(html).toContain("20 décembre");
      expect(html).toContain("Échec du fournisseur");
      expect(html).toContain("État inconnu");
      expect(html).not.toContain("future_status");
      expect(statusLabel("constructor")).toBe("État inconnu");
    } finally {
      vi.useRealTimers();
    }
  });
  it("propose les actions adaptées aux périodes vides", () => {
    expect(render([], 2, true)).toContain("Voir les 30 derniers jours");
    expect(render([], 0)).toContain("Ouvrir le Chat");
    expect(render([row(0)])).toContain('type="radio"');
  });
});

describe("détails et topologie", () => {
  it("présente les mesures sans inventer de valeurs et cache les données techniques", () => {
    const html = renderToStaticMarkup(
      <ReceiptDetails
        receipt={{ ...row(0, "timeout"), error: "timeout", elapsed_ms: 3200 }}
      />,
    );
    const visible = html.split("<details>")[0];
    expect(visible).toContain("Modèle qui a répondu");
    expect(visible).toContain("3,2 s");
    expect(visible).toContain("Non mesuré");
    expect(visible).not.toContain("id-0");
    expect(visible).not.toContain("timeout");
    expect(html).toContain("<summary>Détails techniques</summary>");
    expect(html).toContain("id-0");
  });
  it("nomme la version sans modifier la sélection", () => {
    const html = renderToStaticMarkup(
      <Topology
        config={{ connections: [], decider: null } as unknown as Config}
        receipts={[]}
        revision={7}
      />,
    );
    expect(html).toContain("Le chemin d’une demande");
    expect(html).toContain("Version 7");
  });
});
