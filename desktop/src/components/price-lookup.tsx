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

const usd = (value: number) =>
  value.toLocaleString("fr-FR", { maximumFractionDigits: 6 });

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
  const [offers, setOffers] = useState<Offer[]>();
  const [loading, setLoading] = useState<"search" | "offers">();
  const [error, setError] = useState<unknown>();
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const serial = useRef(0);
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
  async function search(value: string) {
    const request = ++serial.current;
    setLoading("search");
    setError(undefined);
    setResults(undefined);
    setOffers(undefined);
    setSelected("");
    try {
      const result = await command<Search>({
        command: "price_search",
        term: value,
      });
      if (request === serial.current) setResults(result);
    } catch (e) {
      if (request === serial.current) setError(e);
    } finally {
      if (request === serial.current) setLoading(undefined);
    }
  }
  async function loadOffers(id: string) {
    const request = ++serial.current;
    setSelected(id);
    setLoading("offers");
    setError(undefined);
    setOffers(undefined);
    try {
      const result = await command<{ offers: Offer[] }>({
        command: "price_offers",
        model: id,
      });
      if (request === serial.current) setOffers(result.offers);
    } catch (e) {
      if (request === serial.current) setError(e);
    } finally {
      if (request === serial.current) setLoading(undefined);
    }
  }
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
              setNotice("");
              setOpen(true);
              void search(value);
            }}
          >
            Chercher le prix
          </Button>
          <p className="muted">
            Seul le nom du modèle est envoyé à Token Ledger.
          </p>
          {notice && <p role="status">{notice}</p>}
        </>
      ) : (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void search(term);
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
              {loading === "search" ? "Recherche…" : "Lecture des prix…"}
            </p>
          )}
          {error !== undefined && (
            <p role="alert">
              {errorMessage(error)}{" "}
              <Button
                variant="secondary"
                size="sm"
                onClick={() =>
                  void (selected && results
                    ? loadOffers(selected)
                    : search(term))
                }
              >
                Réessayer
              </Button>
            </p>
          )}
          {!loading && !error && offers !== undefined && (
            <>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setOffers(undefined);
                  setSelected("");
                }}
              >
                Autre modèle
              </Button>
              {!offers.length && <p>Aucun prix disponible pour ce modèle.</p>}
              {offers.map((offer, i) => (
                <div className="price-choice" key={`${offer.provider}-${i}`}>
                  <div>
                    <strong>{offer.provider}</strong> · Entrée{" "}
                    {usd(offer.input)} $ · Sortie {usd(offer.output)} $ / M
                    tokens · relevé le {date(offer.checked_at)}{" "}
                    {offer.stale && (
                      <>
                        <Badge tone="warn">Prix ancien</Badge>
                        <p>Dernier prix connu, la source ne répond pas.</p>
                      </>
                    )}
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      updateModel({
                        ...model,
                        input_price: offer.input,
                        output_price: offer.output,
                      });
                      close();
                      setNotice(
                        `Prix repris de Token Ledger : ${offer.provider}, relevé le ${date(offer.checked_at)}. Vous pouvez les modifier.`,
                      );
                    }}
                  >
                    Utiliser ce prix
                  </Button>
                </div>
              ))}
            </>
          )}
          {!loading && !error && offers === undefined && results && (
            <>
              {results.count > results.models.length && (
                <p>
                  50 premiers résultats sur {results.count}. Précisez le nom.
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
                  onClick={() => void loadOffers(item.id)}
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
