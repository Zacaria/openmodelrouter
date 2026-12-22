import { ArrowRight, Search } from "lucide-react";
import { Badge, Card } from "./ui";
import type { Receipt } from "../types";
import { formatDuration, plural } from "../metrics";
import { profileNames, statusNames } from "./observability";

export function Inspector({
  rows: filtered,
  total,
  filteredOut,
  showAll,
  openChat,
  onOpen,
}: {
  rows: Receipt[];
  total: number;
  filteredOut: boolean;
  showAll: () => void;
  openChat: () => void;
  onOpen: (row: Receipt) => void;
}) {
  return (
    <Card data-tour="inspector">
      <div className="section-heading">
        <h2>Reçus de requêtes</h2>
        <Badge>{plural(filtered.length, "demande")}</Badge>
      </div>
      <p className="muted">
        Identités, décision, usage et erreurs bornées. Aucun prompt ni réponse
        enregistré.
      </p>
      {!filtered.length ? (
        <div className="empty">
          <Search size={30} />
          <h3>Aucun reçu pour cette période</h3>
          <p>
            Choisissez une route directe ou un profil dans votre client API.
          </p>
        </div>
      ) : (
        <div className="receipt-list">
          {filtered
            .slice()
            .reverse()
            .map((row) => (
              <button
                className="receipt"
                key={row.request_id}
                onClick={(event) => {
                  event.currentTarget.focus();
                  onOpen(row);
                }}
              >
                <span
                  className={`receipt-dot ${row.status === "completed" ? "ok" : ""}`}
                />
                <span>
                  <b>
                    {row.native ? `${row.native.action} · ` : ""}
                    {row.model_requested ?? "Route non sélectionnée"}
                  </b>
                  <small>
                    {new Date(row.timestamp * 1000).toLocaleString("fr-FR")} ·{" "}
                    {row.mode === "direct"
                      ? "Direct"
                      : row.mode === "native"
                        ? "Session native"
                        : (row.profile ?? "Automatique")}
                  </small>
                </span>
                <Badge tone={row.status === "completed" ? "good" : "warn"}>
                  {statusNames[row.status] || row.status}
                </Badge>
                <span>{formatDuration(row.elapsed_ms)}</span>
                <ArrowRight size={16} />
              </button>
            ))}
        </div>
      )}
    </Card>
  );
}
