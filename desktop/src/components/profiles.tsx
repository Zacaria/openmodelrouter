import { useState } from "react";
import { plural } from "../metrics";
import { Layers, ShieldCheck, Zap } from "lucide-react";
import { Badge, Button, Card, Field, Input, Select, Switch } from "./ui";
import type { Grant } from "../config-autosave";
import type { Config, Snapshot } from "../types";
import { profileNames } from "./observability";
import { DeciderPanel } from "./onboarding";

export function Profiles({
  draft,
  state,
  busy,
  dirty,
  edit,
  grant,
  act,
  restore,
}: {
  draft: Config;
  state: Snapshot;
  busy: boolean;
  dirty: boolean;
  edit: (config: Config) => void;
  grant: (grant: Grant) => void;
  act: <T>(
    action: () => Promise<T>,
    success?: string,
  ) => Promise<T | undefined>;
  restore: (config: Config) => void;
}) {
  const [showAllVersions, setShowAllVersions] = useState(false);
  const models = state.config.connections.flatMap((c) =>
    c.models.map((m) => ({ c, m })),
  );
  const suggestedBaseline = Object.entries(state.summary.direct_frequencies_30d)
    .filter(([id]) => models.some(({ m }) => m.id === id && m.enabled))
    .sort((a, b) => b[1] - a[1])[0]?.[0];
  return (
    <>
      <p className="intro">
        Le décideur classe la tâche. Votre politique choisit parmi les modèles
        compatibles et autorisés.
      </p>
      <div className="profiles" data-tour="profiles">
        {Object.entries(profileNames).map(([id, title], i) => (
          <Card key={id}>
            <span className="profile-icon">
              {i === 0 ? (
                <Zap size={20} />
              ) : i === 1 ? (
                <Layers size={20} />
              ) : (
                <ShieldCheck size={20} />
              )}
            </span>
            <h2>{title}</h2>
            <code>omr/{id}</code>
            <p>
              {
                [
                  "Le moins cher qui sait faire la tâche.",
                  "Un modèle de niveau 2 au moins, le moins cher.",
                  "Un modèle de niveau 3, le moins cher.",
                ][i]
              }
            </p>
            <Badge tone={draft.decider?.consent ? "good" : "warn"}>
              {draft.decider?.consent
                ? "Décideur configuré"
                : "Bloqué sans décideur consenti"}
            </Badge>
          </Card>
        ))}
      </div>
      <div data-tour="decider">
        <DeciderPanel
          config={draft}
          state={state}
          busy={busy}
          change={edit}
          grant={grant}
          act={act}
        />
      </div>
      <Card>
        <h2>Quand changer de modèle</h2>
        <Switch
          label="Réévaluer à chaque nouveau tour utilisateur"
          checked={draft.reevaluate}
          onCheckedChange={(reevaluate) => edit({ ...draft, reevaluate })}
        />
        <p className="muted">
          Sans réévaluation, le premier modèle reste associé à la session et au
          profil. Un cycle d’outils ne change pas de modèle.
        </p>
        <Field label="Économie minimale pour changer de modèle (%)">
          <Input
            type="number"
            step="1"
            min="0"
            max="100"
            value={Math.round(draft.switch_margin * 100)}
            onChange={(e) =>
              edit({
                ...draft,
                switch_margin: Number(e.target.value) / 100,
              })
            }
          />
        </Field>
        <details>
          <summary>Réglages avancés</summary>
          <h3>Contexte envoyé au décideur</h3>
          <div className="form-grid">
            {(
              [
                [
                  "context_tokens",
                  "Taille du contexte",
                  "Maximum estimé pour les messages envoyés au décideur, en tokens.",
                ],
                [
                  "total_tokens",
                  "Taille totale",
                  "Maximum estimé pour toute la demande au décideur, en tokens.",
                ],
                [
                  "max_messages",
                  "Nombre de messages",
                  "Maximum de messages envoyés au décideur ; vide signifie sans plafond.",
                ],
                [
                  "expected_output",
                  "Réponse attendue",
                  "Nombre de tokens de réponse utilisé pour estimer le coût des modèles.",
                ],
              ] as const
            ).map(([key, label, hint]) => (
              <Field key={key} label={label} hint={hint}>
                <Input
                  type="number"
                  min={key === "max_messages" ? 1 : 0}
                  value={draft[key] ?? ""}
                  onChange={(e) =>
                    edit({
                      ...draft,
                      [key]:
                        e.target.value === "" && key === "max_messages"
                          ? null
                          : Number(e.target.value),
                    })
                  }
                />
              </Field>
            ))}
            <Field
              label="Messages précédents lus"
              hint="Nombre de messages utilisateur précédents relus selon le décideur et l’autorisation. À 0, aucune relecture supplémentaire ; sinon le niveau ne baisse pas, sauf nouvelle tâche détectée."
            >
              <Input
                type="number"
                min="0"
                max="8"
                value={draft.conversation_messages}
                onChange={(e) =>
                  edit({
                    ...draft,
                    conversation_messages: Number(e.target.value),
                  })
                }
              />
            </Field>
          </div>
          <h3>À l’essai</h3>
          <div className="form-grid">
            <Field
              label="Niveau d’effort"
              hint="Adapte le niveau de modèle choisi selon le score de la tâche."
            >
              <Select
                value={draft.effort_tier ?? ""}
                onValueChange={(value) =>
                  edit({
                    ...draft,
                    effort_tier: (value || null) as Config["effort_tier"],
                  })
                }
                options={[
                  { value: "", label: "Désactivé" },
                  { value: "standard", label: "Standard" },
                  { value: "high", label: "High" },
                  { value: "max", label: "Max" },
                ]}
              />
            </Field>
            <Field
              label="Note minimale"
              hint="Seuil utilisé pour les essais de cascade ; aucun juge ne démarre ici."
            >
              <Input
                type="number"
                min="1"
                max="5"
                step="1"
                value={draft.cascade_accept}
                onChange={(e) =>
                  edit({
                    ...draft,
                    cascade_accept: Number(e.target.value),
                  })
                }
              />
            </Field>
            <Field
              label="Seuil de nouvelle tâche (%)"
              hint="À partir de ce score, le niveau peut baisser si une nouvelle tâche est détectée."
            >
              <Input
                type="number"
                min="0"
                max="100"
                step="1"
                value={Math.round(draft.new_task_threshold * 100)}
                onChange={(e) =>
                  edit({
                    ...draft,
                    new_task_threshold: Number(e.target.value) / 100,
                  })
                }
              />
            </Field>
          </div>
          <p className="muted">
            Les tailles sont estimées, pas comptées exactement. Les groupes
            d’outils restent entiers ; une demande courante trop grande est
            refusée.
          </p>
        </details>
      </Card>
      <Card>
        <h2>Référence de coût</h2>
        <p>
          Comparaison au même volume de tokens : ce n’est pas une facture. Sans
          tarifs, elle reste non mesurée.
        </p>
        <Field label="Modèle de référence">
          <Select
            value={draft.baseline ?? ""}
            onValueChange={(value) =>
              edit({ ...draft, baseline: value || null })
            }
            options={[
              { value: "", label: "Aucune référence" },
              ...models.map(({ c, m }) => ({
                value: m.id,
                label: `${c.name} / ${m.upstream}`,
              })),
            ]}
          />
        </Field>
        {suggestedBaseline && !draft.baseline && (
          <Button
            variant="secondary"
            onClick={() => edit({ ...draft, baseline: suggestedBaseline })}
          >
            Utiliser le modèle direct le plus choisi sur 30 jours
          </Button>
        )}
        <h3>Historique personnel · 30 jours</h3>
        {Object.keys(state.summary.direct_frequencies_30d).length ? (
          Object.entries(state.summary.direct_frequencies_30d)
            .sort((a, b) => b[1] - a[1])
            .map(([id, count]) => (
              <p key={id}>
                <code>
                  {models.find(({ m }) => m.id === id)?.m.upstream ?? id}
                </code>{" "}
                · {count} choix {count > 1 ? "directs" : "direct"}
              </p>
            ))
        ) : (
          <p className="muted">
            Aucun historique admissible. Les profils automatiques n’inventent
            pas vos préférences.
          </p>
        )}
      </Card>
      <Card>
        <h2>Versions précédentes</h2>
        <p>
          {state.history.length
            ? "Restaurer crée une nouvelle version sans redémarrer le moteur. Un nouvel accord est requis pour le décideur après restauration."
            : "Aucune version précédente. Chaque modification de vos réglages en ajoutera une ici."}
        </p>
        <div className="revision-list">
          {[...state.history]
            .reverse()
            .slice(0, showAllVersions ? undefined : 5)
            .map((item) => {
              const previous = item.config;
              const current = state.config;
              const changes = [
                [
                  "fournisseurs",
                  previous.connections.map(
                    ({ models: _models, ...connection }) => connection,
                  ),
                  current.connections.map(
                    ({ models: _models, ...connection }) => connection,
                  ),
                ],
                [
                  "modèles",
                  previous.connections.map(({ id, models }) => ({
                    id,
                    models,
                  })),
                  current.connections.map(({ id, models }) => ({ id, models })),
                ],
                ["décideur", previous.decider, current.decider],
                [
                  "règles",
                  Object.fromEntries(
                    Object.entries(previous).filter(
                      ([key]) => !["connections", "decider"].includes(key),
                    ),
                  ),
                  Object.fromEntries(
                    Object.entries(current).filter(
                      ([key]) => !["connections", "decider"].includes(key),
                    ),
                  ),
                ],
              ]
                .filter(
                  ([, left, right]) =>
                    JSON.stringify(left) !== JSON.stringify(right),
                )
                .map(([label]) => label);
              const enabled = previous.connections
                .flatMap((connection) => connection.models)
                .filter((model) => model.enabled).length;
              return (
                <div className="revision-row" key={item.revision}>
                  <span>
                    Version {item.revision} ·{" "}
                    {plural(previous.connections.length, "fournisseur")} ·{" "}
                    {plural(enabled, "modèle activé", "modèles activés")} ·{" "}
                    {changes.length
                      ? `Différences : ${changes.join(", ")}`
                      : "Identique à la configuration actuelle"}
                  </span>
                  <Button
                    variant="secondary"
                    disabled={busy || dirty}
                    aria-label={`Restaurer la version ${item.revision}`}
                    onClick={() => restore(item.config)}
                  >
                    Restaurer
                  </Button>
                </div>
              );
            })}
        </div>
        {!showAllVersions && state.history.length > 5 && (
          <Button variant="secondary" onClick={() => setShowAllVersions(true)}>
            Afficher les {state.history.length - 5} autres
          </Button>
        )}
      </Card>
    </>
  );
}
