import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Config, Snapshot } from "../types";
import { Profiles } from "./profiles";

const config: Config = {
  connections: [
    {
      id: "local",
      name: "Local",
      url: "http://127.0.0.1:1234",
      models: [
        {
          id: "m",
          upstream: "modèle",
          protocols: ["responses"],
          enabled: true,
          tools: false,
          quality: 2,
          input_price: null,
          output_price: null,
          effort: null,
        },
      ],
    },
  ],
  reevaluate: true,
  context_tokens: 4096,
  total_tokens: 8192,
  max_messages: 12,
  expected_output: 1024,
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
const history = Array.from({ length: 7 }, (_, index) => ({
  revision: index + 1,
  config: index === 6 ? { ...config, reevaluate: false } : config,
}));
const state = {
  config,
  revision: 8,
  history,
  summary: { direct_frequencies_30d: {} },
} as Snapshot;
const html = () =>
  renderToStaticMarkup(
    <Profiles
      draft={config}
      state={state}
      busy={false}
      dirty={false}
      edit={() => {}}
      grant={() => {}}
      act={async <T,>(action: () => Promise<T>) => action()}
      restore={() => {}}
    />,
  );

describe("Profils et règles", () => {
  it("keeps advanced settings in closed details with short labelled descriptions", () => {
    const result = html();
    const advanced = result.match(
      /<details><summary>Réglages avancés<\/summary>(.*?)<\/details>/,
    )?.[1];
    expect(advanced).toBeTruthy();
    for (const label of [
      "Contexte envoyé au décideur",
      "À l’essai",
      "Messages précédents lus",
      "Niveau d’effort",
      "Seuil de nouvelle tâche (%)",
    ])
      expect(advanced).toContain(label);
    expect(advanced?.match(/aria-describedby=/g)).toHaveLength(8);
    expect(result).not.toMatch(/\(Fusion\)|\(Jev\)|Choix de l’agent/);
    expect(
      result.indexOf("Économie minimale pour changer de modèle (%)"),
    ).toBeLessThan(result.indexOf("<summary>Réglages avancés"));
  });
  it("shows five newest versions, their changes, and the remaining count", () => {
    const result = html();
    expect(result.match(/class="revision-row"/g)).toHaveLength(5);
    expect(result).toContain(
      "Version 7 · 1 fournisseur · 1 modèle activé · Différences : règles",
    );
    expect(result).toContain("Version 3");
    expect(result).not.toContain("Version 2 ·");
    expect(result).toContain("Afficher les 2 autres");
    expect(result).toContain("Restaurer la version 7");
    expect(result).toContain("Un nouvel accord est requis pour le décideur");
  });
});
