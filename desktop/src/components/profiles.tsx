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
                  "Coût déclaré minimal respectant l’exigence de la tâche.",
                  "Plancher de qualité déclaré 2, puis coût minimal.",
                  "Plancher de qualité déclaré 3, puis coût minimal.",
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
        <h2>Réévaluation & contexte</h2>
        <Switch
          label="Réévaluer à chaque nouveau tour utilisateur"
          checked={draft.reevaluate}
          onCheckedChange={(reevaluate) => edit({ ...draft, reevaluate })}
        />
        <p className="muted">
          Sans réévaluation, le premier choix reste attaché à la session et au
          profil. Un cycle d’outils ne déclenche pas de switch. Aucun repli
          silencieux.
        </p>
        <div className="form-grid">
          {(
            [
              ["context_tokens", "Extrait conversation · tokens estimés"],
              ["total_tokens", "Enveloppe totale · tokens estimés"],
              ["max_messages", "Messages maximum · vide = sans plafond"],
              ["expected_output", "Sortie attendue pour l’estimation"],
            ] as const
          ).map(([key, label]) => (
            <Field key={key} label={label}>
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
          <Field label="Niveau d’effort (Fusion)">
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
          <Field label="Note minimale acceptée par le juge">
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
          <Field label="Messages précédents lus par le décideur · 0 = dernier seul, au-delà le niveau ne baisse plus dans la session">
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
          <Field label="Seuil nouvelle tâche (Jev) · %">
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
          <Field label="Économie minimale avant changement · %">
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
        </div>
        <p className="muted">
          Choix de l’agent, à l’essai. Plus le niveau monte, plus les tours vont
          aux modèles forts. L’app ne lance pas encore de juge : la note
          minimale ne sert qu’aux essais Cascade.
        </p>
        <p className="muted">
          Estimateur conservateur : octets UTF-8, pas un tokenizer exact. Les
          tours et groupes outils restent entiers ; un tour courant trop grand
          est refusé.
        </p>
      </Card>
      <Card>
        <h2>Référence de coût</h2>
        <p>
          Coût recalculé au même volume de tokens observés. Ce n’est ni une
          facture ni une économie de tokens. Sans tarifs, la comparaison reste
          non mesurée.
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
        <h2>Révisions locales</h2>
        <p>
          Configuration active : révision {state.revision}. Restaurer applique
          une nouvelle révision sans redémarrer le moteur. Un nouvel accord est
          requis pour le décideur après restauration.
        </p>
        <div className="revision-list">
          {state.history
            .slice()
            .reverse()
            .map((item) => (
              <Button
                key={item.revision}
                variant="secondary"
                disabled={busy || dirty}
                onClick={() => restore(item.config)}
              >
                Restaurer r{item.revision}
              </Button>
            ))}
        </div>
      </Card>
    </>
  );
}
