import { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { enable, disable, isEnabled } from "@tauri-apps/plugin-autostart";
import {
  Activity,
  ArrowDownToLine,
  ArrowRight,
  CircleDot,
  Gauge,
  GitBranch,
  Layers,
  Plus,
  MessageSquare,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Unplug,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  Field,
  Input,
  Modal,
  Select,
  Switch,
} from "./components/ui";
import { version } from "../package.json";
import { command, errorMessage } from "./api";
import { useErrorToast, useNotify } from "./notifications";
import { NativeStrategies } from "./components/native-strategies";
import { Consumption } from "./components/consumption";
import { ConnectionCard } from "./components/connection-card";
import { Inspector } from "./components/inspector";
import { Profiles } from "./components/profiles";
import { ContextMode } from "./components/context-mode";
import { ChatPlayground } from "./chat-playground";
import { SetupTour, readTour, saveTour } from "./setup-tour";
import { ProviderSetup, ConfigFilePanel } from "./provider-setup";
import { ConfigAutosave, type SaveStatus, type Grant } from "./config-autosave";
import { ModelRanking } from "./components/model-ranking";
import {
  Onboarding,
  deciderTarget,
  needsOnboarding,
  writeOnboarding,
} from "./components/onboarding";
import {
  Topology,
  ReceiptDetails,
  profileNames,
  statusNames,
} from "./components/observability";
import type { Config, Connection, Receipt, Snapshot } from "./types";
import {
  comparisonTotals,
  money,
  number,
  routeStats,
  usageTotals,
} from "./metrics";

export function ReasoningEffortSettings({
  draft,
  edit,
}: {
  draft: Config;
  edit: (config: Config) => void;
}) {
  return (
    <Card>
      <h2>Niveau de réflexion</h2>
      <p>
        Celui de l’agent : OMR transmet au modèle choisi l’effort demandé par
        Codex, Hermes ou Claude Code. Choisi par OMR : le décideur choisit
        l’effort de chaque requête. Si le décideur n’en choisit pas, celui de
        l’agent est transmis.
      </p>
      <Field label="Effort transmis au modèle">
        <Select
          value={draft.reasoning_effort}
          onValueChange={(value) =>
            edit({
              ...draft,
              reasoning_effort: value as Config["reasoning_effort"],
            })
          }
          options={[
            { value: "harness", label: "Celui de l’agent" },
            { value: "decider", label: "Choisi par OMR" },
          ]}
        />
      </Field>
    </Card>
  );
}

const pages = [
  "État",
  "Fournisseurs",
  "Profils & règles",
  "Stratégies natives",
  "Chat",
  "Consommation",
  "Inspecteur",
  "Réglages",
] as const;
type Page = (typeof pages)[number];
const everydayPages: Page[] = [
  "État",
  "Fournisseurs",
  "Chat",
  "Consommation",
  "Réglages",
];
const pageIcons = [
  Activity,
  Unplug,
  GitBranch,
  Layers,
  MessageSquare,
  Gauge,
  Search,
  Settings2,
];
const descriptions: Record<Page, string> = {
  État: "Le routage, sur votre appareil.",
  Fournisseurs: "Vos connexions. Vos modèles.",
  "Profils & règles": "Une politique pour chaque intention.",
  "Stratégies natives": "Des commandes explicites, dans une session isolée.",
  Chat: "Choisissez un profil automatique ou un modèle direct.",
  Consommation: "Mesurer ce qui a réellement circulé.",
  Inspecteur: "Comprendre chaque requête.",
  Réglages: "Votre environnement de travail.",
};
const clone = <T,>(value: T): T => structuredClone(value);

export default function App() {
  const notify = useNotify();
  const [page, setPage] = useState<Page>("État");
  const [onboarding, setOnboarding] = useState<boolean>();
  const [tour, setTour] = useState<number | null>(null);
  const [state, setState] = useState<Snapshot>();
  const [draft, setDraft] = useState<Config>();
  const [baseRevision, setBaseRevision] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [saveStatus, setSaveStatus] = useState<SaveStatus>("saved");
  const [saveError, setSaveError] = useState("");
  const [healthy, setHealthy] = useState(false);
  const [error, setError] = useState("");
  useErrorToast(!healthy && state ? error : undefined);
  useErrorToast(saveError !== error ? saveError : undefined);
  useErrorToast(
    state?.receipt_storage === "unavailable"
      ? "Le stockage des reçus est indisponible. Les mesures restent en mémoire et peuvent être perdues à la fermeture. Vérifiez l’espace et les droits du dossier de l’application."
      : "",
  );
  const [busy, setBusy] = useState(false);
  const [reloading, setReloading] = useState(false);
  const reloadLock = useRef(false);
  const [credentials, setCredentials] = useState<{
    endpoint: string;
    key: string;
  }>();
  const [quitting, setQuitting] = useState(false);
  const [force, setForce] = useState(false);
  const consentFor = useRef<Grant>(null);
  const draftRef = useRef<Config | null>(null);
  const [autosave] = useState(
    () =>
      new ConfigAutosave(
        (config, revision, grant) =>
          command<Snapshot>({
            command: "save_config",
            config,
            revision,
            consent_for: grant,
          }),
        (snapshot, current) => {
          setState(snapshot);
          setBaseRevision(snapshot.revision);
          if (current) {
            draftRef.current = clone(snapshot.config);
            setDraft(draftRef.current);
            setDirty(false);
            consentFor.current = null;
          }
        },
        (status, error) => {
          setSaveStatus(status);
          setSaveError(status === "error" ? errorMessage(error) : "");
        },
      ),
  );
  function setConsentFor(grant: Grant) {
    consentFor.current = grant;
    if (draftRef.current) autosave.edit(draftRef.current, grant);
  }
  const setQuitOpen = useCallback((open: boolean) => {
    setForce(false);
    setQuitting(open);
  }, []);
  const [autostart, setAutostart] = useState<boolean>();
  const [theme, setTheme] = useState("system");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const refresh = useCallback(async () => {
    try {
      const snapshot = await command<Snapshot>({ command: "snapshot" });
      setState(snapshot);
      setHealthy(true);
      return snapshot;
    } catch (e) {
      setHealthy(false);
      setError(errorMessage(e));
    }
  }, []);
  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), 4000);
    return () => clearInterval(id);
  }, [refresh]);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [page]);
  useEffect(() => {
    if (state && !draft) {
      autosave.reset(state);
      draftRef.current = clone(state.config);
      setDraft(clone(state.config));
      setBaseRevision(state.revision);
      const progress = readTour();
      setOnboarding(false);
      if (progress?.open || (!progress && needsOnboarding(state.config)))
        setTour(progress?.step ?? 0);
    }
  }, [state, draft]);
  useEffect(() => () => autosave.dispose(), [autosave]);
  useEffect(() => {
    const unlisten = listen("quit-requested", () => setQuitOpen(true)).catch(
      () => () => {},
    );
    const navigation = listen<string>("navigate", (event) => {
      if (pages.includes(event.payload as Page)) setPage(event.payload as Page);
    }).catch(() => () => {});
    void isEnabled()
      .then(setAutostart)
      .catch(() => setAutostart(undefined));
    return () => {
      void unlisten.then((fn) => fn());
      void navigation.then((fn) => fn());
    };
  }, []);
  function edit(next: Config) {
    if (reloadLock.current) return;
    if (
      JSON.stringify(deciderTarget(draftRef.current ?? undefined)) !==
      JSON.stringify(deciderTarget(next))
    ) {
      consentFor.current = null;
      if (next.decider)
        next = { ...next, decider: { ...next.decider, consent: false } };
    }
    draftRef.current = next;
    setDraft(next);
    setDirty(true);
    autosave.edit(next, consentFor.current);
  }
  async function act<T>(
    action: () => Promise<T>,
    success?: string,
  ): Promise<T | undefined> {
    setBusy(true);
    setError("");
    try {
      const result = await autosave.run(action);
      await refresh();
      if (success) notify(success);
      return result;
    } catch (e) {
      const message = errorMessage(e);
      setError(message);
      notify(message, "error");
      await refresh();
    } finally {
      setBusy(false);
    }
  }
  async function save(config = draftRef.current, grant = consentFor.current) {
    if (!config) return false;
    draftRef.current = config;
    setDraft(config);
    setDirty(true);
    autosave.edit(config, grant);
    return Boolean(await act(async () => true));
  }
  const reload = async () => {
    if (reloadLock.current) return;
    reloadLock.current = true;
    setReloading(true);
    setBusy(true);
    try {
      const accepted = await autosave.discard();
      const latest = (await refresh()) ?? accepted;
      if (!latest) return;
      autosave.reset(latest);
      consentFor.current = null;
      draftRef.current = clone(latest.config);
      setDraft(draftRef.current);
      setBaseRevision(latest.revision);
      setDirty(false);
      notify("Brouillon abandonné.");
    } finally {
      reloadLock.current = false;
      setReloading(false);
      setBusy(false);
    }
  };
  const models =
    state?.config.connections.flatMap((c) => c.models.map((m) => ({ c, m }))) ??
    [];
  const receipts = state?.receipts ?? [];
  async function loadConfigFile() {
    if (dirty || reloadLock.current) return;
    reloadLock.current = true;
    setReloading(true);
    try {
      await act(async () => {
        const next = await command<Snapshot>({
          command: "save_config",
          source: "file",
          revision: baseRevision,
        });
        setState(next);
        autosave.reset(next);
        draftRef.current = clone(next.config);
        setDraft(structuredClone(next.config));
        setBaseRevision(next.revision);
        consentFor.current = null;
        notify(
          "Fichier chargé. Les prochaines requêtes utilisent ces réglages.",
        );
      });
    } finally {
      reloadLock.current = false;
      setReloading(false);
    }
  }
  const changeConnection = (connection: Connection) => {
    if (draft)
      edit({
        ...draft,
        connections: draft.connections.map((c) =>
          c.id === connection.id ? connection : c,
        ),
        baseline:
          draft.baseline &&
          draft.connections
            .find((c) => c.id === connection.id)
            ?.models.some((m) => m.id === draft.baseline) &&
          !connection.models.some((m) => m.id === draft.baseline)
            ? null
            : draft.baseline,
      });
  };
  const [selected, setSelected] = useState<Receipt>();
  const [period, setPeriod] = useState(30);
  const [mode, setMode] = useState("all");
  const filtered = receipts.filter(
    (r) =>
      r.timestamp * 1000 >= Date.now() - period * 86400000 &&
      (mode === "all" ||
        (mode === "direct" || mode === "native"
          ? r.mode === mode
          : r.profile === mode)),
  );
  const totals = usageTotals(filtered.filter((r) => r.mode !== "native"));
  const comparisons = comparisonTotals(
    filtered.filter((r) => r.mode !== "native"),
  );
  function navigationItem(name: Page) {
    const Icon = pageIcons[pages.indexOf(name)];
    return (
      <button
        key={name}
        className={page === name ? "nav active" : "nav"}
        aria-current={page === name ? "page" : undefined}
        onClick={() => setPage(name)}
      >
        <Icon size={18} />
        {name}
        {name === "Inspecteur" && receipts.length > 0 && (
          <span className="nav-count">{receipts.length}</span>
        )}
      </button>
    );
  }
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <img
            className="brand-icon"
            src="/brand/app-128.png"
            alt=""
            width="40"
            height="40"
          />
          <div>
            <b>Open Model Router</b>
            <small>ESPACE LOCAL</small>
          </div>
        </div>
        <nav aria-label="Navigation principale">
          {everydayPages.map(navigationItem)}
          <details
            className="nav-advanced"
            open={!everydayPages.includes(page)}
          >
            <summary>Avancé</summary>
            {pages
              .filter((name) => !everydayPages.includes(name))
              .map(navigationItem)}
          </details>
        </nav>
        <div className="sidebar-bottom">
          <Badge tone={healthy ? "good" : "warn"}>
            <CircleDot size={11} />
            {healthy ? "Moteur disponible" : "Moteur indisponible"}
          </Badge>
          <p>
            Clés fournisseurs : coffre OS.
            <br />
            Vos reçus restent sur cet appareil.
          </p>
          <Button variant="ghost" onClick={() => setQuitOpen(true)}>
            Quitter OMR Desktop…
          </Button>
          {reloading && <p role="status">Rechargement de la configuration…</p>}
        </div>
      </aside>
      <main inert={reloading} aria-busy={reloading}>
        <header>
          <div className="breadcrumb" aria-label="Fil de navigation">
            <span>Espace local</span>
            <span aria-hidden="true">/</span>
            <strong>{page}</strong>
          </div>
          <div className="header-actions">
            {draft && saveStatus === "saved" && !dirty && (
              <span className="save-state" role="status">
                <ShieldCheck size={14} />
                Réglages enregistrés
              </span>
            )}
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => void refresh()}
              aria-label="Actualiser"
            >
              <RefreshCw size={16} />
            </Button>
          </div>
        </header>
        {tour !== null && state && (
          <SetupTour
            initialStep={tour}
            navigate={setPage}
            close={() => setTour(null)}
          />
        )}
        <div className="page-intro">
          <h1>{page === "État" ? "Votre routage, en un regard." : page}</h1>
          <p className="page-description">{descriptions[page]}</p>
        </div>

        {draft && (
          <ModelRanking
            config={draft}
            change={edit}
            visible={page === "Fournisseurs"}
            run={act}
          />
        )}
        {state?.receipt_storage === "unavailable" && (
          <div className="alert error" role="alert">
            Le stockage des reçus est indisponible. Les mesures restent en
            mémoire et peuvent être perdues à la fermeture. Vérifiez l’espace et
            les droits du dossier de l’application.
          </div>
        )}

        {draft && (saveStatus !== "saved" || dirty) && (
          <div className="save-bar" data-state={saveStatus}>
            <span role="status" aria-live="polite">
              {
                {
                  saved: "Réglages enregistrés",
                  pending: "Enregistrement en attente…",
                  saving: "Enregistrement…",
                  error: "Réglages non enregistrés",
                }[saveStatus]
              }
              {dirty && state?.revision !== baseRevision
                ? " · une autre révision existe"
                : ""}
            </span>
            {saveError && <span role="alert">{saveError}</span>}
            {dirty && (
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => void reload()}
              >
                Abandonner le brouillon
              </Button>
            )}
            {saveError && (
              <Button disabled={busy || !healthy} onClick={() => void save()}>
                Réessayer l’enregistrement
              </Button>
            )}
          </div>
        )}
        {!state || !draft ? (
          <Card className="empty" role="status" aria-busy={!error}>
            <Unplug size={32} />
            <h2>
              {error ? "Le moteur ne répond pas" : "Démarrage du moteur…"}
            </h2>
            {error && (
              <>
                <p>Réessayez ou quittez OMR Desktop avant de le relancer.</p>
                <div className="actions">
                  <Button onClick={() => void refresh()}>Réessayer</Button>
                  <Button variant="secondary" onClick={() => setQuitOpen(true)}>
                    Quitter OMR Desktop…
                  </Button>
                </div>
              </>
            )}
          </Card>
        ) : (
          <>
            {page === "État" && onboarding && (
              <Onboarding
                config={draft}
                state={state}
                busy={busy}
                change={edit}
                grant={setConsentFor}
                persist={save}
                act={act}
                close={() => {
                  writeOnboarding(false);
                  setOnboarding(false);
                }}
              />
            )}
            {page === "État" && (
              <>
                <div className="overview-heading">
                  <div className="service-strip" aria-label="État du service">
                    <span
                      className={
                        healthy ? "service-state" : "service-state unavailable"
                      }
                    >
                      <CircleDot size={15} />
                      {healthy ? "Moteur disponible" : "Moteur indisponible"}
                    </span>
                    <span>
                      {state.config.connections.length} fournisseur
                      {state.config.connections.length > 1 ? "s" : ""}
                    </span>
                    <span>
                      {models.filter(({ m }) => m.enabled).length} modèle
                      {models.filter(({ m }) => m.enabled).length > 1
                        ? "s"
                        : ""}
                    </span>
                    <span title="Fermer la fenêtre n’arrête pas les requêtes">
                      {state.active} en cours
                    </span>
                  </div>
                  <div className="overview-actions">
                    <Button
                      onClick={() => {
                        if (state.config.connections.length) setPage("Chat");
                        else {
                          writeOnboarding(true);
                          setOnboarding(true);
                        }
                      }}
                    >
                      <MessageSquare size={15} />
                      {state.config.connections.length
                        ? "Ouvrir le Chat"
                        : "Configurer OMR"}
                      <ArrowRight size={14} />
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={() => setPage("Fournisseurs")}
                    >
                      <Plus size={15} />
                      Ajouter un fournisseur
                    </Button>
                  </div>
                </div>
                <Topology
                  config={state.config}
                  receipts={receipts}
                  revision={state.revision}
                />
                <div className="columns overview-panels">
                  <Card>
                    <div className="section-heading">
                      <h2>Activité récente</h2>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setPage("Inspecteur")}
                      >
                        Tout voir <ArrowRight size={14} />
                      </Button>
                    </div>
                    {!receipts.length ? (
                      <div className="empty compact">
                        <Activity size={25} />
                        <h3>Aucune requête observée</h3>
                        <p>
                          Essayez un modèle dans le Chat. Les reçus apparaîtront
                          ici, sans enregistrer le contenu de vos échanges.
                        </p>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setPage("Chat")}
                        >
                          Ouvrir le Chat
                          <ArrowRight size={14} />
                        </Button>
                      </div>
                    ) : (
                      receipts
                        .slice(-4)
                        .reverse()
                        .map((row) => (
                          <button
                            className="receipt"
                            key={row.request_id}
                            onClick={(event) => {
                              event.currentTarget.focus();
                              setSelected(row);
                            }}
                          >
                            <span
                              className={`receipt-dot ${row.status === "completed" ? "ok" : ""}`}
                            />
                            <span>
                              <b>
                                {row.native ? `${row.native.action} · ` : ""}
                                {row.model_requested ||
                                  "Route non sélectionnée"}
                              </b>
                              <small>
                                {row.mode === "direct"
                                  ? "Direct"
                                  : profileNames[row.profile || ""] ||
                                    "Automatique"}{" "}
                                · {statusNames[row.status] || row.status}
                              </small>
                            </span>
                            <ArrowRight size={14} />
                          </button>
                        ))
                    )}
                  </Card>
                  <Card>
                    <div className="section-heading">
                      <h2>Connexions</h2>
                      <Badge>{state.config.connections.length}</Badge>
                    </div>
                    <div className="connection-list">
                      {state.config.connections.length ? (
                        state.config.connections.map((connection) => (
                          <div
                            className="connection-summary"
                            key={connection.id}
                          >
                            <span className="connection-icon">
                              <Unplug size={17} />
                            </span>
                            <div>
                              <strong>{connection.name}</strong>
                              <small>
                                {
                                  connection.models.filter(
                                    (model) => model.enabled,
                                  ).length
                                }{" "}
                                modèle(s) autorisé(s)
                              </small>
                            </div>
                            <Badge>Configuré</Badge>
                          </div>
                        ))
                      ) : (
                        <p>
                          Aucun fournisseur. Ajoutez votre serveur local ou
                          votre API pour commencer.
                        </p>
                      )}
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setPage("Fournisseurs")}
                    >
                      Gérer les fournisseurs <ArrowRight size={14} />
                    </Button>
                  </Card>
                </div>
                <details className="client-access card" data-tour="client">
                  <summary>
                    Brancher un client API<span>URL locale et clé d’accès</span>
                  </summary>
                  <div className="columns">
                    <Card>
                      <div className="section-heading">
                        <h2>Accès sur cet appareil</h2>
                        <ShieldCheck size={18} />
                      </div>
                      <p>
                        Chat Completions, Responses ou Messages. Accès limité à
                        cet appareil.
                      </p>
                      <Field label="URL de base">
                        <Input
                          readOnly
                          value={`http://127.0.0.1:${state.port}/v1`}
                        />
                      </Field>
                      <p className="muted">
                        La clé et le port changent au redémarrage. Ne partagez
                        pas la clé.
                      </p>
                      <Button
                        variant="secondary"
                        disabled={busy}
                        onClick={() =>
                          void act(async () => {
                            const value = await command<{
                              endpoint: string;
                              key: string;
                            }>({ command: "credentials" });
                            setCredentials(value);
                          })
                        }
                      >
                        Afficher la clé locale
                      </Button>
                      {credentials && (
                        <Field label="Clé API locale — sélectionnez pour copier">
                          <Input
                            readOnly
                            autoComplete="off"
                            value={credentials.key}
                            onFocus={(e) => e.currentTarget.select()}
                          />
                          <Button
                            variant="ghost"
                            onClick={() => setCredentials(undefined)}
                          >
                            Masquer
                          </Button>
                        </Field>
                      )}
                      <p className="muted">
                        Continuité : envoyez X-OMR-Session avec un UUID par
                        conversation. Sans cet en-tête, chaque requête est
                        indépendante.
                      </p>
                    </Card>
                    <Card>
                      <h2>Règles actives</h2>
                      <dl>
                        <dt>Réévaluation</dt>
                        <dd>
                          {state.config.reevaluate
                            ? "À chaque tour utilisateur"
                            : "Choix conservé par session"}
                        </dd>
                        <dt>Budget de contexte estimé</dt>
                        <dd>{number(state.config.context_tokens)} tokens</dd>
                        <dt>Décideur</dt>
                        <dd>
                          {state.config.decider?.consent
                            ? "Autorisé"
                            : "Non configuré · profils bloqués"}
                        </dd>
                      </dl>
                      <Button
                        variant="secondary"
                        onClick={() => setPage("Profils & règles")}
                      >
                        Modifier les règles <ArrowRight size={16} />
                      </Button>
                    </Card>
                  </div>
                  <ContextMode />
                </details>
              </>
            )}
            {page === "Chat" && (
              <ChatPlayground config={state.config} revision={state.revision} />
            )}
            {page === "Réglages" && (
              <>
                <Card>
                  <h2>Apparence</h2>
                  <p>
                    Le thème système suit les préférences de votre appareil.
                  </p>
                  <Field label="Thème de l’interface">
                    <Select
                      value={theme}
                      onValueChange={setTheme}
                      options={[
                        { value: "system", label: "Système" },
                        { value: "dark", label: "Sombre" },
                        { value: "light", label: "Clair" },
                      ]}
                    />
                  </Field>
                  <small>
                    Le choix manuel reste actif jusqu’au prochain lancement.
                  </small>
                </Card>
                <Card>
                  <h2>Fonctionnement en arrière-plan</h2>
                  <p>
                    {typeof navigator !== "undefined" &&
                    /Linux/i.test(navigator.userAgent)
                      ? "Sous Linux, fermer minimise la fenêtre."
                      : "La fenêtre est masquée si l’icône système est disponible ; sinon, l’arrêt est proposé avec confirmation."}
                  </p>
                  <Switch
                    label="Lancer OMR à l’ouverture de session"
                    checked={autostart ?? false}
                    disabled={busy || autostart === undefined}
                    onCheckedChange={(value) =>
                      void act(async () => {
                        await (value ? enable() : disable());
                        setAutostart(await isEnabled());
                      })
                    }
                  />
                  {autostart === undefined && (
                    <p className="muted">Autostart non vérifié sur cet hôte.</p>
                  )}
                </Card>
                <ReasoningEffortSettings draft={draft} edit={edit} />
                <Card>
                  <h2>Aide et version</h2>
                  <Badge>{`v${version}`}</Badge>
                  <div className="actions">
                    <Button
                      variant="secondary"
                      onClick={() => {
                        setPage("État");
                        writeOnboarding(true);
                        setOnboarding(true);
                      }}
                    >
                      Reprendre la configuration
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={() => {
                        saveTour(true, 0);
                        setOnboarding(false);
                        setTour(0);
                      }}
                    >
                      Visite guidée
                    </Button>
                  </div>
                </Card>
              </>
            )}
            {page === "Fournisseurs" && (
              <>
                <ConfigFilePanel
                  state={state}
                  busy={busy || !healthy}
                  dirty={dirty}
                  load={() => void loadConfigFile()}
                />
                <div data-tour="providers">
                  <ProviderSetup
                    busy={busy}
                    add={(connection) =>
                      edit({
                        ...draft,
                        connections: [...draft.connections, connection],
                        decider:
                          !draft.decider &&
                          connection.url === "https://api.typesafe.ai/v1"
                            ? {
                                connection: connection.id,
                                model: "jev-1.13.0",
                                mode: "byok",
                                protocol: "jev",
                                consent: false,
                              }
                            : draft.decider,
                      })
                    }
                  />
                </div>
                {!draft.connections.length && (
                  <Card className="empty">
                    <Unplug size={32} />
                    <h2>Aucun fournisseur configuré</h2>
                    <p>
                      Ajoutez votre endpoint API et ses modèles. Aucune clé
                      n’est importée automatiquement.
                    </p>
                  </Card>
                )}
                {draft.connections.map((c) => (
                  <ConnectionCard
                    key={c.id}
                    connection={c}
                    state={state}
                    busy={busy}
                    change={changeConnection}
                    remove={() =>
                      edit({
                        ...draft,
                        connections: draft.connections.filter(
                          (value) => value.id !== c.id,
                        ),
                        decider:
                          draft.decider?.connection === c.id
                            ? null
                            : draft.decider,
                        baseline: c.models.some((m) => m.id === draft.baseline)
                          ? null
                          : draft.baseline,
                      })
                    }
                    act={act}
                  />
                ))}
              </>
            )}
            {page === "Profils & règles" && (
              <Profiles
                draft={draft}
                state={state}
                busy={busy}
                dirty={dirty}
                edit={edit}
                grant={setConsentFor}
                act={act}
                restore={(config) => void save(config)}
              />
            )}
            {page === "Stratégies natives" && state.native && (
              <NativeStrategies
                state={state.native}
                run={async (request) => {
                  await command({ command: "native", request });
                  await refresh();
                }}
              />
            )}
            {(page === "Consommation" || page === "Inspecteur") && (
              <div className="filters">
                <label>
                  Période
                  <Select
                    value={String(period)}
                    onValueChange={(value) => setPeriod(Number(value))}
                    options={[
                      { value: "1", label: "24 heures" },
                      { value: "7", label: "7 jours" },
                      { value: "30", label: "30 jours" },
                    ]}
                  />
                </label>
                <label>
                  Route
                  <Select
                    value={mode}
                    onValueChange={setMode}
                    options={[
                      { value: "all", label: "Toutes" },
                      { value: "direct", label: "Direct" },
                      { value: "native", label: "Session native" },
                      ...Object.entries(profileNames).map(([value, label]) => ({
                        value,
                        label,
                      })),
                    ]}
                  />
                </label>
                <Button
                  variant="secondary"
                  disabled={busy}
                  onClick={() =>
                    void act(async () => {
                      const result = await command<{ path: string }>({
                        command: "export_receipts",
                      });
                      notify(`Reçus exportés sans transcript : ${result.path}`);
                    })
                  }
                >
                  <ArrowDownToLine size={16} />
                  Exporter tous les reçus
                </Button>
              </div>
            )}
            {page === "Consommation" && (
              <>
                {filtered.some((r) => r.mode !== "native") && (
                  <Consumption
                    state={state}
                    rows={filtered}
                    period={period}
                    onOpen={(row) => {
                      setPage("Inspecteur");
                      setSelected(row);
                    }}
                  />
                )}
                {!filtered.some((r) => r.mode !== "native") && (
                  <Card>
                    <div className="empty">
                      <Gauge size={30} />
                      <h3>Aucune consommation observée</h3>
                      <p>
                        Les appels de vos clients et les tests explicites
                        apparaîtront ici.
                      </p>
                    </div>
                  </Card>
                )}
                {filtered.some((r) => r.mode !== "native") && (
                  <details className="consumption-detail">
                    <summary>Détail des tokens et des routes</summary>
                    <Card>
                      <div className="section-heading">
                        <h2>Détail des catégories</h2>
                        <Badge>Pas une facture</Badge>
                      </div>
                      <div className="category-row">
                        <div>
                          <small>Cache lu · sous-catégorie</small>
                          <strong>{number(totals.cache)}</strong>
                        </div>
                        <div>
                          <small>Raisonnement · sous-catégorie</small>
                          <strong>{number(totals.reasoning)}</strong>
                        </div>
                        <div>
                          <small>Décideur · entrée + sortie séparées</small>
                          <strong>{number(totals.decision)}</strong>
                        </div>
                      </div>
                      <p className="muted">
                        Référence configurée · écart :{" "}
                        {money(comparisons.difference)} · {comparisons.measured}{" "}
                        reçu(s) comparables, hors décideur.
                      </p>
                      <p className="muted">
                        Cache et raisonnement ne sont pas ajoutés aux totaux. Un
                        écart négatif signifie que le modèle choisi est plus
                        cher que la référence. Les tarifs cache inconnus ne sont
                        pas déduits.
                      </p>
                    </Card>
                    <Card>
                      <h2>Modèles & routes</h2>
                      {!filtered.length ? (
                        <div className="empty">
                          <Gauge size={30} />
                          <h3>Aucune consommation observée</h3>
                          <p>
                            Les appels de vos clients et les tests explicites
                            apparaîtront ici.
                          </p>
                        </div>
                      ) : (
                        <div className="table-scroll">
                          <table>
                            <thead>
                              <tr>
                                <th>Modèle demandé / confirmé</th>
                                <th>Mode</th>
                                <th>Appels / erreurs</th>
                                <th>Entrée / sortie</th>
                                <th>Durée moyenne</th>
                              </tr>
                            </thead>
                            <tbody>
                              {routeStats(
                                filtered.filter((r) => r.mode !== "native"),
                              ).map((group) => (
                                <tr key={group.key}>
                                  <td>
                                    <b>{group.model}</b>
                                    <small>{group.confirmed}</small>
                                    <small>
                                      {state.config.connections.find(
                                        (c) =>
                                          c.id === group.rows[0].connection,
                                      )?.name ?? "Connexion inconnue"}
                                    </small>
                                  </td>
                                  <td>{group.mode}</td>
                                  <td>
                                    {group.calls} / {group.failures}
                                  </td>
                                  <td>
                                    {number(usageTotals(group.rows).input)} /{" "}
                                    {number(usageTotals(group.rows).output)}
                                  </td>
                                  <td>
                                    {number(group.duration / group.calls)} ms
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </Card>
                  </details>
                )}
              </>
            )}
            {page === "Inspecteur" && (
              <Inspector
                rows={filtered}
                total={receipts.length}
                filteredOut={period < 30 || mode !== "all"}
                showAll={() => {
                  setPeriod(30);
                  setMode("all");
                }}
                openChat={() => setPage("Chat")}
                onOpen={setSelected}
              />
            )}
          </>
        )}
        <footer>
          <span>
            <ShieldCheck size={13} />
            Contrôle local · reçus sans transcript
          </span>
          <span>
            OMR Desktop /{" "}
            {state ? `configuration r${state.revision}` : "moteur non connecté"}
          </span>
        </footer>
      </main>
      <Modal
        open={!!selected}
        onOpenChange={(value) => !value && setSelected(undefined)}
        title="Détail du reçu"
        description="Métadonnées locales uniquement. Aucun lien de conversation natif disponible."
      >
        {selected && <ReceiptDetails receipt={selected} />}
      </Modal>
      <Modal
        open={quitting}
        onOpenChange={setQuitOpen}
        title="Quitter OMR Desktop ?"
        description="Le gateway local sera arrêté. Vos clients devront être reconnectés après un redémarrage."
      >
        <p>{state?.active ?? "?"} requête(s) en cours.</p>
        <Switch
          checked={force}
          onCheckedChange={setForce}
          label="J’accepte d’interrompre les requêtes en cours"
        />
        <div className="dialog-actions">
          <Button variant="secondary" onClick={() => setQuitOpen(false)}>
            Garder OMR ouvert
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() => {
              const confirmed = force;
              setForce(false);
              void act(() => invoke("quit", { force: confirmed }));
            }}
          >
            Arrêter le moteur et quitter
          </Button>
        </div>
      </Modal>
    </div>
  );
}
