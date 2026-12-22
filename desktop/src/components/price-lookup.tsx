import { useEffect, useRef, useState } from "react";
import { command, errorMessage } from "../api";
import type { Connection, Model } from "../types";
import { Badge, Button, Field, Input } from "./ui";

type Match = { id: string; name: string };
type Offer = {
  provider: string;
  name: string;
  input: number;
  output: number;
  stale: boolean;
  checked_at: string;
};
type Search = { count: number; models: Match[]; stale: boolean };

export function priceTerm(upstream: string) {
  return upstream
    .replace(/^models\//, "")
    .replace(/-(?:\d{8}|\d{4}-\d{2}-\d{2})$/, "")
    .slice(0, 100);
}

export function isLocalConnection(c: Connection) {
  if (c.subscription) return false;
  try {
    const host = new URL(c.url).hostname.toLowerCase();
    if (
      host === "localhost" ||
      host.endsWith(".localhost") ||
      host.endsWith(".local") ||
      host === "[::1]"
    )
      return true;
    const parts = host.split(".").map(Number);
    if (
      parts.length !== 4 ||
      parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)
    )
      return false;
    const [a, b] = parts;
    return (
      a === 127 ||
      (a === 0 && parts.every((n) => n === 0)) ||
      a === 10 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168)
    );
  } catch {
    return false;
  }
}

const date = (value: string) => {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleDateString("fr-FR");
};

// Mounted with key={model.upstream}: renaming the model discards the lookup.
export function PriceLookup({
  model,
  updateModel,
}: {
  model: Model;
  updateModel: (model: Model) => void;
}) {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState(() => priceTerm(model.upstream));
  const [results, setResults] = useState<Search>();
  const [loading, setLoading] = useState<"search" | "offers">();
  const [error, setError] = useState<unknown>();
  const [selected, setSelected] = useState("");
  const [applied, setApplied] = useState<Offer>();
  const serial = useRef(0);
  // The reply must patch the model as it is then, not as it was on click.
  const latest = useRef({ model, updateModel });
  useEffect(() => {
    latest.current = { model, updateModel };
  });
  useEffect(
    () => () => {
      serial.current++;
    },
    [],
  );
  function close() {
    serial.current++;
    setOpen(false);
    setLoading(undefined);
    setError(undefined);
  }
  async function run<T>(
    kind: "search" | "offers",
    request: Record<string, unknown>,
    done: (result: T) => void,
  ) {
    const current = ++serial.current;
    setLoading(kind);
    setError(undefined);
    try {
      const result = await command<T>(request);
      if (current === serial.current) done(result);
    } catch (e) {
      if (current === serial.current) setError(e);
    } finally {
      if (current === serial.current) setLoading(undefined);
    }
  }
  function search(value: string) {
    setResults(undefined);
    setSelected("");
    void run<Search>(
      "search",
      { command: "price_search", term: value },
      setResults,
    );
  }
  function fill(id: string) {
    setSelected(id);
    void run<{ offers: Offer[] }>(
      "offers",
      { command: "price_offers", model: id },
      ({ offers: [offer] }) => {
        latest.current.updateModel({
          ...latest.current.model,
          input_price: offer.input,
          output_price: offer.output,
        });
        setApplied(offer);
        setOpen(false);
      },
    );
  }
  const pending = String(error) === "price_pending";
  return (
    <div className="price-lookup">
      {!open ? (
        <>
          <Button
            variant="secondary"
            size="sm"
            disabled={!model.upstream.trim()}
            onClick={() => {
              const value = priceTerm(model.upstream);
              setTerm(value);
              setApplied(undefined);
              setOpen(true);
              search(value);
            }}
          >
            Chercher le prix
          </Button>
          {applied ? (
            <p role="status">
              Prix repris de Token Ledger : {applied.provider}, relevé le{" "}
              {date(applied.checked_at)}. Vous pouvez les modifier.{" "}
              {applied.stale && (
                <>
                  <Badge tone="warn">Prix ancien</Badge> Dernier prix connu, la
                  source ne répond pas.
                </>
              )}
            </p>
          ) : (
            <p className="muted">
              Seul le nom du modèle est envoyé à Token Ledger.
            </p>
          )}
        </>
      ) : (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              search(term);
            }}
          >
            <Field label="Modèle à chercher dans Token Ledger">
              <Input
                value={term}
                maxLength={100}
                disabled={!!loading}
                onChange={(event) => setTerm(event.target.value)}
              />
            </Field>
            <Button
              type="submit"
              variant="secondary"
              size="sm"
              disabled={!!loading || !term.trim()}
            >
              Chercher
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={close}>
              Fermer
            </Button>
          </form>
          {loading && (
            <p role="status">
              {loading === "search" ? "Recherche…" : "Lecture du prix…"}
            </p>
          )}
          {pending && <p role="status">{errorMessage(error)}</p>}
          {error !== undefined && !pending && (
            <p role="alert">
              {errorMessage(error)}{" "}
              <Button
                variant="secondary"
                size="sm"
                onClick={() => (selected ? fill(selected) : search(term))}
              >
                Réessayer
              </Button>
            </p>
          )}
          {results && (
            <>
              {results.count > results.models.length && (
                <p>
                  {results.models.length} premiers résultats sur {results.count}
                  . Précisez le nom.
                </p>
              )}
              {!results.models.length && (
                <p>Aucun modèle trouvé. Essayez un nom plus court.</p>
              )}
              {results.models.map((item) => (
                <Button
                  className="price-model"
                  variant="secondary"
                  size="sm"
                  key={item.id}
                  disabled={!!loading}
                  onClick={() => fill(item.id)}
                >
                  {item.name} · {item.id}
                </Button>
              ))}
            </>
          )}
        </>
      )}
    </div>
  );
}
