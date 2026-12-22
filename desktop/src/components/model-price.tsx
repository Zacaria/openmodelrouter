import { useState } from "react";
import { command, errorMessage } from "../api";
import { automaticPrice } from "../prices";
import type { Model, ModelPriceInfo, Snapshot } from "../types";
import { Badge, Button, Field, Input } from "./ui";

export function editPrice(
  model: Model,
  price: ModelPriceInfo | undefined,
  key: "input_price" | "output_price",
  value: string,
): Model {
  const displayed = automaticPrice(model, price);
  return {
    ...model,
    input_price: displayed.input_price,
    output_price: displayed.output_price,
    [key]: value === "" ? null : Number(value),
  };
}

export function ModelPrice({
  model,
  connectionId,
  state,
  updateModel,
  refresh,
}: {
  model: Model;
  connectionId: string;
  state: Snapshot;
  updateModel: (model: Model) => void;
  refresh: () => Promise<unknown>;
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>();
  const saved = state.config.connections
    .find((c) => c.id === connectionId)
    ?.models.find((m) => m.id === model.id);
  const price =
    saved && saved.upstream === model.upstream
      ? state.prices.models[model.id]
      : undefined;
  const automatic = model.input_price === null && model.output_price === null;
  const displayed = automaticPrice(model, price);
  const available = price?.status === "ok";
  const date = price?.checked_at
    ? new Date(price.checked_at).toLocaleDateString("fr-FR")
    : "date inconnue";
  const source = `${date}${price?.provider ? ` (${price.provider})` : ""}`;
  async function run() {
    setLoading(true);
    setError(undefined);
    try {
      await command({ command: "price_refresh" });
      await refresh();
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }
  return (
    <>
      {(["input_price", "output_price"] as const).map((key, i) => (
        <Field
          key={key}
          label={`${i === 0 ? "Entrée" : "Sortie"} · USD / M tokens`}
        >
          <Input
            type="number"
            min="0"
            step="0.01"
            value={displayed[key] ?? ""}
            placeholder="Inconnu"
            onChange={(e) =>
              updateModel(editPrice(model, price, key, e.target.value))
            }
          />
        </Field>
      ))}
      {price?.status !== "local" && (
        <div className="model-price">
          {!!model.upstream.trim() && (
            <p role="status">
              {!automatic ? (
                "Prix saisi à la main, il n’est pas actualisé."
              ) : available ? (
                price.stale ? (
                  <>
                    <Badge tone="warn">Prix ancien</Badge> Dernier prix connu,
                    relevé sur Token Ledger le {source}.
                  </>
                ) : (
                  <>
                    Prix automatique, relevé sur Token Ledger le {source}.
                    Actualisé une fois par jour.
                  </>
                )
              ) : price?.status === "pending" ? (
                "Prix indisponible : Token Ledger n’a pas encore de prix pour ce modèle. Saisissez-le à la main."
              ) : price?.status === "not_found" ? (
                "Prix indisponible : ce modèle n’est pas dans Token Ledger. Saisissez-le à la main."
              ) : state.prices.error && saved?.upstream === model.upstream ? (
                "Prix indisponible : Token Ledger ne répond pas. Nouvel essai automatique ; vous pouvez le saisir à la main."
              ) : (
                "Recherche du prix…"
              )}
              {automatic &&
                available &&
                state.prices.error &&
                " Token Ledger ne répond pas, dernier prix conservé."}
            </p>
          )}
          {!automatic && available && (
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                updateModel({ ...model, input_price: null, output_price: null })
              }
            >
              Revenir au prix automatique ({price.input} $ / {price.output} $)
            </Button>
          )}
          <Button
            variant="secondary"
            size="sm"
            disabled={
              !model.upstream.trim() || loading || state.prices.refreshing
            }
            onClick={() => void run()}
          >
            {loading || state.prices.refreshing
              ? "Actualisation…"
              : "Actualiser les prix"}
          </Button>
          {error !== undefined && <p role="alert">{errorMessage(error)}</p>}
          <p className="muted">
            Seul l’identifiant du modèle est envoyé à Token Ledger.
          </p>
        </div>
      )}
    </>
  );
}
