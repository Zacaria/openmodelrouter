import { describe, expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { renderToStaticMarkup } from "react-dom/server";
import { Topology, ReceiptDetails } from "./components/observability";
import type { Config, Receipt } from "./types";
import App, {
  ReasoningEffortSettings,
  AttentionNeeded,
  restoreConnection,
} from "./App";
import { formatDuration, plural } from "./metrics";
import { version } from "../package.json";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));

export const config: Config = {
  connections: [],
  reevaluate: true,
  context_tokens: 4000,
  total_tokens: 8000,
  max_messages: null,
  expected_output: 500,
  switch_margin: 0.1,
  effort_tier: null,
  cascade_accept: 3,
  conversation_messages: 0,
  new_task_threshold: 0.5,
  tool_delegation: null,
  reasoning_effort: "harness",
  baseline: null,
  decider: null,
};
const receipt: Receipt = {
  request_id: "synthetic",
  timestamp: 100,
  status: "completed",
  mode: "direct",
  model_requested: "model-from-receipt",
  model_observed: null,
  usage: {},
};

describe("reasoning effort settings", () => {
  it("renders the selected value and updates the draft", () => {
    const edit = vi.fn();
    const tree = ReasoningEffortSettings({ draft: config, edit });
    const html = renderToStaticMarkup(tree);
    expect(html).toContain("Niveau de réflexion");
    expect(html).toContain("Celui de l’agent");
    expect(html).toContain("le décideur choisit");
    expect(html).toContain("l’effort de chaque demande");
    const field = tree.props.children[2];
    const select = field.props.children;
    select.props.onValueChange("decider");
    expect(edit).toHaveBeenCalledWith({
      ...config,
      reasoning_effort: "decider",
    });
  });
});

it("shows decision effort provenance and score", () => {
  const html = renderToStaticMarkup(
    <ReceiptDetails
      receipt={{
        ...receipt,
        effort_transmitted: "medium",
        effort_source: "decider",
        decision_score: 0.55,
      }}
    />,
  );
  expect(html).toContain("décideur");
  expect(html).toContain("0.55");
});

describe("local routing presentation", () => {
  it("separates the local breadcrumb from the editorial page heading", () => {
    const html = renderToStaticMarkup(<App />);
    const header = html.match(/<header>[\s\S]*?<\/header>/)?.[0] ?? "";
    expect(header).toContain('aria-label="Fil de navigation"');
    expect(header).toContain("Espace local");
    expect(html).toContain("Votre routage, en un regard.");
    expect(html).toContain('class="page-intro"');
    expect(header).not.toContain("<h1>");
    expect(header).not.toContain("Reprendre la configuration");
    expect(header).not.toContain("Visite guidée");
    expect(header).not.toContain(`v${version}`);
  });
  it("keeps everyday destinations visible and advanced pages behind a closed disclosure", () => {
    const html = renderToStaticMarkup(<App />);
    const nav = html.match(/<nav[^>]*>[\s\S]*?<\/nav>/)?.[0] ?? "";
    const advanced = nav.match(/<details[^>]*>[\s\S]*?<\/details>/)?.[0] ?? "";
    expect(advanced).toContain("Avancé</summary>");
    expect(advanced).not.toMatch(/<details[^>]*\bopen=/);
    const everyday = nav.replace(advanced, "");
    for (const name of [
      "État",
      "Fournisseurs",
      "Chat",
      "Consommation",
      "Réglages",
    ])
      expect(everyday).toContain(`>${name}</button>`);
    for (const name of [
      "Profils &amp; règles",
      "Stratégies natives",
      "Inspecteur",
    ]) {
      expect(advanced).toContain(`>${name}</button>`);
      expect(everyday).not.toContain(`>${name}</button>`);
    }
  });
  it("loads the actual IPC shell with a busy state, not demo data", () => {
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("Démarrage du moteur…");
    expect(html).not.toContain("Réessayer");
    expect(html).toContain("/brand/app-128.png");
    expect(html).not.toContain("12 840");
  });
  it("shows empty topology without fabricating a route or available decider", () => {
    const html = renderToStaticMarkup(
      <Topology config={config} receipts={[]} revision={3} />,
    );
    expect(html).toContain("Aucune demande pour l’instant");
    expect(html).toContain("Décideur non configuré");
    expect(html).toContain("0 modèle direct autorisé");
    expect(html).toContain("Version 3");
    expect(html).not.toContain('data-selected="true"');
  });
  it("highlights only the last observed route, not a configuration guess", () => {
    const html = renderToStaticMarkup(
      <Topology
        config={config}
        receipts={[
          { ...receipt, timestamp: 300, profile: "quality", mode: "automatic" },
          { ...receipt, timestamp: 200 },
        ]}
        revision={9}
      />,
    );
    expect(html).toMatch(/data-selected="true"[^>]*><span>Qualité/);
    expect(html).toContain("Dernière demande");
    expect(html).not.toContain("Aucune demande pour l’instant");
    expect(html.match(/data-selected="true"/g)).toHaveLength(1);
  });
  it("presents unknown usage and a structured reason without inventing a model identity", () => {
    const html = renderToStaticMarkup(
      <ReceiptDetails
        receipt={{
          ...receipt,
          reason: "continuity_cost",
          candidates: ["candidate-a"],
          config_revision: 4,
        }}
      />,
    );
    expect(html).toContain("Modèle confirmé");
    expect(html).toContain("Non confirmé");
    expect(html).toContain("Non mesuré");
    expect(html).toContain("Coût de continuité");
    expect(html).toContain("candidate-a");
    expect(html).toContain("Détails techniques");
  });
  it.each([
    ["decider_not_configured", "Le mode direct reste disponible."],
    ["invalid_decision", "Aucun modèle n’a été lancé."],
    ["no_compatible_candidates", "Aucun modèle actif n’est compatible"],
    [
      "continuity_route_unavailable",
      "Ne rejouez pas un résultat d’outil sur une autre route.",
    ],
  ])("explains %s while keeping its technical code", (error, guidance) => {
    const html = renderToStaticMarkup(
      <ReceiptDetails receipt={{ ...receipt, status: "blocked", error }} />,
    );
    const alert =
      html.match(/<div[^>]*role="alert"[^>]*>[\s\S]*?<\/div>/)?.[0] ?? "";
    expect(alert).toContain(guidance);
    expect(html).toContain(error);
    expect(alert).not.toContain("<button");
  });
  it.each(["future_error", "constructor", "toString", "__proto__"])(
    "does not invent a cause for unknown code %s",
    (error) => {
      const html = renderToStaticMarkup(
        <ReceiptDetails receipt={{ ...receipt, status: "error", error }} />,
      );
      expect(html).toContain(
        "Action impossible. Vérifiez les réglages et l’état du moteur.",
      );
      expect(html).toContain(error);
    },
  );
  it("escapes an unknown error without sending a request or invoking IPC", () => {
    const network = vi.spyOn(globalThis, "fetch");
    vi.mocked(invoke).mockClear();
    try {
      const html = renderToStaticMarkup(
        <ReceiptDetails
          receipt={{
            ...receipt,
            status: "error",
            error: "<img src=x onerror=alert(1)>",
          }}
        />,
      );
      expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
      expect(html).not.toContain("<img");
      expect(network).not.toHaveBeenCalled();
      expect(invoke).not.toHaveBeenCalled();
    } finally {
      network.mockRestore();
    }
  });
  it("keeps native session receipts out of HTTP topology selection", () => {
    const html = renderToStaticMarkup(
      <Topology
        config={config}
        receipts={[
          { ...receipt, timestamp: 200, mode: "native" },
          { ...receipt, timestamp: 100 },
        ]}
        revision={1}
      />,
    );
    expect(html).toMatch(/class="topology-route direct" data-selected="true"/);
  });
  it("shows native usage scope and unknown auxiliary costs in inspector", () => {
    const html = renderToStaticMarkup(
      <ReceiptDetails
        receipt={{
          ...receipt,
          mode: "native",
          native: {
            action: "compact",
            event_types: ["contextCompaction"],
            completed_children: 0,
            thread_usage: { inputTokens: 123 },
            last_call_usage: { inputTokens: 12 },
            auxiliary_cost_usd: null,
            full_cost_usd: null,
            actual_billed_usd: null,
            permission_denials: 1,
          },
        }}
      />,
    );
    expect(html).toContain("contextCompaction");
    expect(html).toContain("pas le total du tour");
    expect(html).toContain("Non mesurés · aucun gain présumé");
    expect(html).not.toContain("Trace de décision");
  });
  it("does not present unreconciled native compaction counters as zero consumption", () => {
    const html = renderToStaticMarkup(
      <ReceiptDetails
        receipt={{
          ...receipt,
          mode: "native",
          native: {
            action: "compact",
            event_types: ["contextCompaction"],
            completed_children: 0,
            thread_usage: {
              inputTokens: 100,
              outputTokens: 10,
              totalTokens: 110,
            },
            last_call_usage: {
              inputTokens: 0,
              outputTokens: 0,
              totalTokens: 634,
            },
            auxiliary_cost_usd: null,
            full_cost_usd: null,
            actual_billed_usd: null,
            permission_denials: 0,
          },
        }}
      />,
    );
    expect(html).toContain(
      "Le total natif ne correspond pas aux sous-compteurs",
    );
    expect(html).toContain("ne prouvent pas une consommation nulle");
    expect(html).toContain("634");
  });
  it("does not invent missing decider output tokens", () => {
    const html = renderToStaticMarkup(
      <ReceiptDetails
        receipt={{ ...receipt, decision_usage: { input_tokens: 5 } }}
      />,
    );
    expect(html).toContain(
      "Décideur · durée / tokens</dt><dd>Non mesuré / Non mesuré",
    );
  });
});

describe("état et restauration", () => {
  const connection = {
    id: "local",
    name: "Local",
    url: "http://127.0.0.1",
    models: [],
  };
  it("affiche uniquement les points à régler", () => {
    const clean = { config, connection_states: {} } as any;
    expect(
      renderToStaticMarkup(
        <AttentionNeeded state={clean} navigate={() => {}} />,
      ),
    ).toBe("");
    const pending = {
      ...clean,
      config: { ...config, connections: [connection] },
      connection_states: { local: { discovery: "failed" } },
    };
    const html = renderToStaticMarkup(
      <AttentionNeeded state={pending} navigate={() => {}} />,
    );
    expect(html).toContain("À régler");
    expect(html).toContain("Les profils automatiques attendent un décideur");
    expect(html).toContain("Local ne répond pas");
    expect(
      renderToStaticMarkup(
        <AttentionNeeded
          state={{
            ...pending,
            config: {
              ...pending.config,
              decider: { model: "x", consent: true },
            },
            connection_states: {},
          }}
          navigate={() => {}}
        />,
      ),
    ).toBe("");
  });
  it("restaure une connexion à sa place sans écraser les autres modifications", () => {
    const later = {
      ...config,
      context_tokens: 123,
      connections: [{ ...connection, id: "other" }],
    };
    const result = restoreConnection(later, connection, 0, null, null);
    expect(result.context_tokens).toBe(123);
    expect(result.connections.map((c) => c.id)).toEqual(["local", "other"]);
  });
  it("restaure le décideur et la référence sans remplacer de nouveaux choix", () => {
    const decider = {
      connection: "local",
      model: "local-model",
      consent: true,
    };
    const model = {
      id: "model",
      upstream: "local-model",
      protocols: ["chat"],
      enabled: true,
      tools: false,
      quality: 1,
      input_price: null,
      output_price: null,
      effort: null,
    };
    const saved = { ...connection, models: [model] };
    const restored = restoreConnection(config, saved, 0, decider, model.id);
    expect(restored).toMatchObject({
      connections: [saved],
      decider,
      baseline: model.id,
    });
    const alternate = { ...decider, connection: "other", model: "other-model" };
    const updated = restoreConnection(
      { ...config, decider: alternate, baseline: "other-model" },
      saved,
      0,
      decider,
      model.id,
    );
    expect(updated.decider).toEqual(alternate);
    expect(updated.baseline).toBe("other-model");
  });
  it("formate durées et pluriels", () => {
    expect([
      formatDuration(null),
      formatDuration(850),
      formatDuration(3200),
      formatDuration(72000),
    ]).toEqual(["Non mesuré", "850 ms", "3,2 s", "1 min 12 s"]);
    expect([
      plural(0, "modèle"),
      plural(1, "modèle"),
      plural(2, "modèle"),
    ]).toEqual(["0 modèle", "1 modèle", "2 modèles"]);
  });
});
