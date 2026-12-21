import { useEffect, useRef, useState } from "react";
import { Button, Card, Switch } from "./ui";

const clients = [
  {
    name: "Codex",
    command: "context-mode setup --agents codex",
    note: "Ajoute le serveur et ses hooks à ~/.codex/config.toml",
    removal: "codex mcp remove context-mode",
  },
  {
    name: "Claude Code",
    command:
      "claude plugin marketplace add mksglu/context-mode && claude plugin install context-mode@context-mode",
    removal: "claude plugin marketplace remove context-mode",
  },
  {
    name: "Hermes",
    command: "hermes mcp add context-mode -- context-mode",
    removal: "hermes mcp remove context-mode",
  },
];

function ClientRow({ client }: { client: (typeof clients)[number] }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(client.command);
      setFailed(false);
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
      setFailed(true);
    }
  }
  return (
    <div className="context-mode-row">
      <strong>{client.name}</strong>
      <div className="context-mode-command">
        <code>{client.command}</code>
        <Button
          variant="secondary"
          onClick={() => void copy()}
          aria-label={`${copied ? "Copié" : "Copier"} — ${client.name}`}
        >
          {copied ? "Copié" : "Copier"}
        </Button>
      </div>
      {client.note && <small>{client.note}</small>}
      <small>
        Pour retirer : <code>{client.removal}</code>
      </small>
      {failed && (
        <small role="alert">Copie impossible : sélectionnez la commande.</small>
      )}
    </div>
  );
}

export function ContextMode() {
  const [enabled, setEnabled] = useState(() => {
    try {
      return localStorage.getItem("omr.contextMode") === "1";
    } catch {
      return false;
    }
  });
  function toggle(value: boolean) {
    setEnabled(value);
    try {
      if (value) localStorage.setItem("omr.contextMode", "1");
      else localStorage.removeItem("omr.contextMode");
    } catch {
      /* The controls remain usable if storage is unavailable. */
    }
  }
  return (
    <Card className="context-mode">
      <Switch label="context-mode" checked={enabled} onCheckedChange={toggle} />
      <p>
        Garde les gros résultats d’outils hors de la conversation de l’agent.
        context-mode s’installe à part (npm, licence Elastic 2.0) : OMR ne
        l’embarque pas.
      </p>
      <p>
        Node 24.15 ou plus récent : <code>npm i -g context-mode</code>
      </p>
      {enabled &&
        clients.map((client) => (
          <ClientRow key={client.name} client={client} />
        ))}
    </Card>
  );
}
