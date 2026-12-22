import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { Badge, Button, Card, Field, Input, Modal, Select, Switch } from "./ui";
import { command, errorMessage, saveSecret } from "../api";
import { chooseQuality } from "../benchmark-ranking";
import { SubscriptionAccess } from "../subscription-access";
import type { Connection, Model, Snapshot } from "../types";
import { ModelCatalogue, newModel } from "./model-catalogue";

const directId = (c: Connection, m: Model) => `direct/${c.id}/${m.id}`;

export function ConnectionCard({
  connection: c,
  state,
  busy,
  change,
  remove,
  act,
}: {
  connection: Connection;
  state: Snapshot;
  busy: boolean;
  change: (c: Connection) => void;
  remove: () => void;
  act: <T>(
    action: () => Promise<T>,
    success?: string,
  ) => Promise<T | undefined>;
}) {
  const [secret, setSecret] = useState("");
  const [testModel, setTestModel] = useState<Model>();
  const [discovered, setDiscovered] = useState<string[]>();
  useEffect(() => setDiscovered(undefined), [c.url, c.transport]);
  const [removeOpen, setRemoveOpen] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const updateModel = (model: Model) =>
    change({
      ...c,
      models: c.models.map((m) => (m.id === model.id ? model : m)),
    });
  function addModel(upstream = "") {
    const model = newModel(upstream, c);
    setExpanded((value) => ({ ...value, [model.id]: true }));
    change({
      ...c,
      models: [...c.models, model],
    });
  }
  return (
    <Card className="connection">
      <div className="section-heading">
        <h2>{c.name}</h2>
        <Badge
          tone={
            state.connection_states[c.id]?.discovery === "reachable"
              ? "good"
              : ""
          }
        >
          {state.connection_states[c.id]?.discovery === "reachable"
            ? "Catalogue accessible"
            : state.connection_states[c.id]?.discovery === "failed"
              ? "Découverte échouée"
              : "Non testé"}
        </Badge>
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => setRemoveOpen(true)}
        >
          Retirer
        </Button>
      </div>
      <div className="form-grid">
        <details>
          <summary>Détails avancés · nom, URL et transport</summary>
          <Field label="Nom de la connexion">
            <Input
              value={c.name}
              disabled={busy}
              onChange={(e) => change({ ...c, name: e.target.value })}
            />
          </Field>
          <Field label="URL API · HTTP ou HTTPS /v1">
            <Input
              value={c.url}
              disabled={busy || !!c.subscription}
              onChange={(e) => change({ ...c, url: e.target.value })}
              placeholder="https://api.fournisseur.tld/v1"
            />
          </Field>
          <Field label="Transport fournisseur">
            <Select
              value={c.transport ?? "http"}
              disabled={busy || !!c.subscription}
              onValueChange={(value) =>
                change({ ...c, transport: value as "http" | "pi-ai" })
              }
              options={[
                { value: "pi-ai", label: "pi-ai · adaptateurs fournisseurs" },
                { value: "http", label: "HTTP direct · format inchangé" },
              ]}
            />
          </Field>
        </details>
      </div>
      {c.url.trim().toLowerCase().startsWith("http://") && (
        <p className="muted">
          HTTP ne chiffre ni les requêtes ni la clé API. Utilisez HTTPS sur un
          réseau non fiable.
        </p>
      )}
      {c.transport === "pi-ai" && !c.subscription && (
        <p className="muted">
          Clé API ou serveur local sans clé. Les abonnements Codex et Nous
          Portal utilisent leurs connexions dédiées. Les options non prises en
          charge sont refusées.
        </p>
      )}
      {c.subscription ? (
        <SubscriptionAccess
          connection={c}
          disabled={
            busy || !state.config.connections.some((saved) => saved.id === c.id)
          }
        />
      ) : (
        <div className="secret-row">
          <Field
            label={
              state.secret_states?.includes(c.id)
                ? "Clé présente dans le coffre OS"
                : "Clé API · optionnelle pour un serveur local"
            }
          >
            <Input
              type="password"
              value={secret}
              disabled={busy}
              autoComplete="off"
              placeholder="Jamais enregistrée dans la configuration"
              onChange={(e) => setSecret(e.target.value)}
            />
          </Field>
          <Button
            variant="secondary"
            disabled={busy || !secret}
            onClick={() =>
              void act(async () => {
                const value = secret;
                setSecret((current) => (current === value ? "" : current));
                await saveSecret(c.id, value);
              }, "Clé enregistrée dans le coffre OS.")
            }
          >
            Enregistrer dans le coffre OS
          </Button>
          {state.secret_states?.includes(c.id) && (
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() =>
                void act(
                  () => saveSecret(c.id, ""),
                  "Clé retirée du coffre OS.",
                )
              }
            >
              Retirer la clé
            </Button>
          )}
        </div>
      )}
      <div className="section-heading">
        <Button
          variant="secondary"
          disabled={busy}
          onClick={() =>
            void act(async () =>
              setDiscovered(
                await command<string[]>({
                  command: "discover",
                  connection: c.id,
                }),
              ),
            )
          }
        >
          Découvrir les modèles
        </Button>
        <Button variant="ghost" onClick={() => addModel()}>
          <Plus size={16} />
          Déclarer un modèle
        </Button>
      </div>
      {discovered && (
        <ModelCatalogue connection={c} catalogue={discovered} change={change} />
      )}
      {!!c.models.length && (
        <div
          className="configured-models"
          role="region"
          aria-label="Modèles configurés"
          tabIndex={0}
        >
          {c.models.map((m) => (
            <details
              className="model"
              key={m.id}
              open={!!expanded[m.id]}
              onToggle={(event) => {
                const open = event.currentTarget.open;
                setExpanded((value) =>
                  value[m.id] === open ? value : { ...value, [m.id]: open },
                );
              }}
            >
              <summary>
                {m.upstream || "Nouveau modèle · identifiant requis"}{" "}
                <span className="muted">
                  {m.enabled ? "Activé" : "Désactivé"} ·{" "}
                  {state.model_states[m.id]?.generation === "verified"
                    ? "Génération vérifiée"
                    : state.model_states[m.id]?.generation === "failed"
                      ? "Génération échouée"
                      : "Non testé"}{" "}
                  · Réglages
                </span>
              </summary>
              {state.model_states[m.id]?.generation === "failed" &&
                state.model_states[m.id]?.generation_diagnostic && (
                  <p className="muted">
                    {errorMessage(
                      state.model_states[m.id].generation_diagnostic!.code,
                    )}
                  </p>
                )}
              {expanded[m.id] && (
                <>
                  <div className="section-heading">
                    <Field label="Identifiant exact du modèle amont">
                      <Input
                        value={m.upstream}
                        onChange={(e) =>
                          updateModel({
                            ...m,
                            upstream: e.target.value,
                            benchmark_model: "",
                            quality:
                              m.quality_mode === "benchmark" ? 0 : m.quality,
                          })
                        }
                        placeholder="vendor/model"
                      />
                    </Field>
                    <Badge>
                      {state.model_states[m.id]?.generation === "verified"
                        ? "Génération vérifiée"
                        : state.model_states[m.id]?.generation === "failed"
                          ? "Génération échouée"
                          : state.model_states[m.id]?.discovered
                            ? "Découvert · non testé"
                            : "Déclaré · non testé"}
                    </Badge>
                    <Button
                      variant="ghost"
                      onClick={() =>
                        change({
                          ...c,
                          models: c.models.filter((value) => value.id !== m.id),
                        })
                      }
                      aria-label={`Retirer le modèle ${m.upstream}`}
                    >
                      <X size={16} />
                    </Button>
                  </div>
                  <div className="model-switches">
                    <Switch
                      label="Autoriser cette route"
                      checked={m.enabled}
                      onCheckedChange={(enabled) =>
                        updateModel({ ...m, enabled })
                      }
                    />
                    <Switch
                      label="Outils compatibles (déclaré)"
                      checked={m.tools}
                      onCheckedChange={(tools) => updateModel({ ...m, tools })}
                    />
                  </div>
                  <div className="form-grid model-grid">
                    <Field label="Qualité déclarée">
                      <Select
                        value={
                          m.quality_mode === "benchmark"
                            ? "benchmark"
                            : String(m.quality)
                        }
                        onValueChange={(value) =>
                          updateModel(chooseQuality(m, value))
                        }
                        options={[
                          { value: "benchmark", label: "Benchmark externe" },
                          { value: "1", label: "1 · simple" },
                          { value: "2", label: "2 · intermédiaire" },
                          { value: "3", label: "3 · complexe" },
                        ]}
                      />
                    </Field>
                    <Field label="Effort en accès direct">
                      <Select
                        value={m.effort ?? ""}
                        onValueChange={(value) =>
                          updateModel({ ...m, effort: value || null })
                        }
                        options={[
                          { value: "", label: "Celui de l’agent" },
                          ...[
                            "none",
                            "minimal",
                            "low",
                            "medium",
                            "high",
                            "xhigh",
                            "max",
                          ].map((value) => ({ value, label: value })),
                        ]}
                      />
                    </Field>
                    {(["input_price", "output_price"] as const).map(
                      (key, i) => (
                        <Field
                          key={key}
                          label={`${i === 0 ? "Entrée" : "Sortie"} · USD / M tokens`}
                        >
                          <Input
                            type="number"
                            min="0"
                            step="0.01"
                            value={m[key] ?? ""}
                            placeholder="Inconnu"
                            onChange={(e) =>
                              updateModel({
                                ...m,
                                [key]:
                                  e.target.value === ""
                                    ? null
                                    : Number(e.target.value),
                              })
                            }
                          />
                        </Field>
                      ),
                    )}
                  </div>
                  <div className="protocols">
                    <span>Protocoles déclarés :</span>
                    {[
                      ["chat", "Chat Completions"],
                      ["responses", "Responses"],
                      ["anthropic", "Messages"],
                    ].map(([id, name]) => (
                      <label key={id}>
                        <input
                          type="checkbox"
                          checked={m.protocols.includes(id)}
                          onChange={(e) =>
                            updateModel({
                              ...m,
                              protocols: e.target.checked
                                ? [...m.protocols, id]
                                : m.protocols.filter((value) => value !== id),
                            })
                          }
                        />
                        {name}
                      </label>
                    ))}
                  </div>
                  <div className="model-footer">
                    <code>{directId(c, m)}</code>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={
                        busy || !m.enabled || !m.protocols.includes("chat")
                      }
                      onClick={() => setTestModel(m)}
                    >
                      Tester
                    </Button>
                  </div>
                </>
              )}
            </details>
          ))}
        </div>
      )}
      <Modal
        open={!!testModel}
        onOpenChange={(open) => !open && setTestModel(undefined)}
        title="Tester ce modèle ?"
        description="Une génération courte sera envoyée à votre API. Elle peut consommer votre quota ou être facturée. Aucun autre modèle ne sera essayé."
      >
        <p>{testModel?.upstream}</p>
        <div className="dialog-actions">
          <Button variant="secondary" onClick={() => setTestModel(undefined)}>
            Annuler
          </Button>
          <Button
            disabled={busy}
            onClick={() => {
              const model = testModel!;
              setTestModel(undefined);
              void act(
                () =>
                  command({
                    command: "test_generation",
                    model: directId(c, model),
                    consent: true,
                  }),
                "Génération vérifiée. Reçu disponible dans l’inspecteur.",
              );
            }}
          >
            Lancer le test autorisé
          </Button>
        </div>
      </Modal>
      <Modal
        open={removeOpen}
        onOpenChange={setRemoveOpen}
        title="Retirer cette connexion ?"
        description="Ses modèles ne seront plus proposés après enregistrement. Sa clé reste dans le coffre OS : retirez-la séparément avant la connexion si nécessaire."
      >
        <div className="dialog-actions">
          <Button variant="secondary" onClick={() => setRemoveOpen(false)}>
            Annuler
          </Button>
          <Button variant="destructive" onClick={remove}>
            Retirer des réglages
          </Button>
        </div>
      </Modal>
    </Card>
  );
}
