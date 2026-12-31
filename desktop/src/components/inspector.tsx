import { useEffect, useRef, useState } from "react";
import { ArrowRight, Search } from "lucide-react";
import { Badge, Button, Card } from "./ui";
import type { Receipt } from "../types";
import { formatDuration, plural } from "../metrics";
import { profileLabel, statusLabel } from "./observability";

type StatusFilter = "all" | "completed" | "failed";

function dayLabel(timestamp: number, now: Date) {
  const date = new Date(timestamp * 1000);
  if (Number.isNaN(date.getTime())) return "Date inconnue";
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yesterday = new Date(today);
  yesterday.setDate(yesterday.getDate() - 1);
  if (+day === +today) return "Aujourd’hui";
  if (+day === +yesterday) return "Hier";
  return date.toLocaleDateString("fr-FR", {
    day: "numeric",
    month: "long",
    ...(date.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}),
  });
}

export function Inspector({
  rows,
  total,
  filteredOut,
  filterKey,
  showAll,
  openChat,
  onOpen,
}: {
  rows: Receipt[];
  total: number;
  filteredOut: boolean;
  filterKey?: string;
  showAll: () => void;
  openChat: () => void;
  onOpen: (row: Receipt) => void;
}) {
  const [status, setStatus] = useState<StatusFilter>("all");
  const [limit, setLimit] = useState(50);
  const previousIds = useRef(new Set(rows.map((row) => row.request_id)));
  // biome-ignore lint/correctness/useExhaustiveDependencies: Reset pagination when filters change.
  useEffect(() => {
    setLimit(50);
  }, [filterKey, filteredOut]);
  useEffect(() => {
    const next = new Set(rows.map((row) => row.request_id));
    // Polls commonly add receipts; a removed receipt indicates a changed selection.
    if ([...previousIds.current].some((id) => !next.has(id))) setLimit(50);
    previousIds.current = next;
  }, [rows]);
  const failures = new Set([
    "error",
    "failed",
    "decision_failed",
    "upstream_error",
    "invalid_request",
    "timeout",
    "blocked",
  ]);
  const matching = rows.filter(
    (row) =>
      status === "all" ||
      (status === "completed"
        ? row.status === "completed" || row.status === "decided"
        : failures.has(row.status)),
  );
  const ordered = [...matching].sort((a, b) => b.timestamp - a.timestamp);
  const groups = new Map<string, Receipt[]>();
  const now = new Date();
  for (const row of ordered.slice(0, limit)) {
    const label = dayLabel(row.timestamp, now);
    groups.set(label, [...(groups.get(label) ?? []), row]);
  }
  return (
    <Card data-tour="inspector">
      <div className="section-heading">
        <h2>Demandes enregistrées</h2>
        <Badge>{plural(matching.length, "demande")}</Badge>
      </div>
      <p className="muted">
        Retrouvez les décisions, mesures et erreurs, sans conserver vos messages
        ni les réponses.
      </p>
      <fieldset className="inspector-filter">
        <legend>État des demandes</legend>
        {(
          [
            ["all", "Toutes"],
            ["completed", "Terminées"],
            ["failed", "En échec"],
          ] as const
        ).map(([value, label]) => (
          <label key={value}>
            <input
              type="radio"
              name="inspector-status"
              checked={status === value}
              onChange={() => {
                setStatus(value);
                setLimit(50);
              }}
            />{" "}
            {label}
          </label>
        ))}
      </fieldset>
      {!matching.length ? (
        <div className="empty">
          <Search size={30} aria-hidden="true" />
          <h3>Aucune demande à afficher</h3>
          {rows.length && status !== "all" ? (
            <Button
              variant="secondary"
              onClick={() => {
                setStatus("all");
                setLimit(50);
              }}
            >
              Voir toutes les demandes
            </Button>
          ) : total > 0 && filteredOut ? (
            <Button variant="secondary" onClick={showAll}>
              Voir les 30 derniers jours
            </Button>
          ) : (
            <Button variant="secondary" onClick={openChat}>
              Ouvrir le Chat
            </Button>
          )}
        </div>
      ) : (
        <div className="receipt-list">
          {[...groups].map(([label, dayRows]) => (
            <section key={label} className="inspector-day">
              <h3>{label}</h3>
              {dayRows.map((row) => (
                <button
                  type="button"
                  className="receipt"
                  key={row.request_id}
                  onClick={() => onOpen(row)}
                >
                  <span
                    className={`receipt-dot ${row.status === "completed" ? "ok" : ""}`}
                    aria-hidden="true"
                  />
                  <span>
                    <b>{row.model_requested ?? "Modèle non sélectionné"}</b>
                    <small>
                      {new Date(row.timestamp * 1000).toLocaleTimeString(
                        "fr-FR",
                        { hour: "2-digit", minute: "2-digit" },
                      )}{" "}
                      ·{" "}
                      {row.mode === "direct"
                        ? "Direct"
                        : row.mode === "native"
                          ? "Session native"
                          : profileLabel(row.profile)}
                    </small>
                  </span>
                  <Badge tone={row.status === "completed" ? "good" : "warn"}>
                    {statusLabel(row.status)}
                  </Badge>
                  <span>{formatDuration(row.elapsed_ms)}</span>
                  <ArrowRight size={16} aria-hidden="true" />
                </button>
              ))}
            </section>
          ))}
          {ordered.length > limit && (
            <Button
              variant="secondary"
              className="inspector-more"
              onClick={() => setLimit((value) => value + 50)}
            >
              Afficher 50 de plus
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}
