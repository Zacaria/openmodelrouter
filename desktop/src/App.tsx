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
  statusLabel,
  profileLabel,
} from "./components/observability";
import type { Config, Connection, Receipt, Snapshot } from "./types";
import {
  comparisonTotals,
  formatDuration,
  plural,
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
        l’effort de chaque demande. Si le décideur n’en choisit pas, celui de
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
  Inspecteur: "Comprendre chaque demande.",
  Réglages: "Votre environnement de travail.",
};
const clone = <T,>(value: T): T => structuredClone(value);

export function AttentionNeeded({
  state,
  navigate,
}: {
  state: Snapshot;
  navigate: (page: Page) => void;
}) {
  const failed = state.config.connections.filter(
    (c) => state.connection_states[c.id]?.discovery === "failed",
  );
  const decider =
    state.config.connections.length > 0 && !state.config.decider?.consent;
  if (!decider && !failed.length) return null;
  return (
    <Card className="attention">
      <h2>À régler</h2>
      {decider && (
        <Button variant="ghost" onClick={() => navigate("Profils & règles")}>
          Les profils automatiques attendent un décideur{" "}
          <ArrowRight size={14} />
        </Button>
      )}
      {failed.map((c) => (
        <Button
          key={c.id}
          variant="ghost"
          onClick={() => navigate("Fournisseurs")}
        >
          {c.name} ne répond pas <ArrowRight size={14} />
        </Button>
      ))}
    </Card>
  );
}

export function restoreConnection(
  current: Config,
  connection: Connection,
  index: number,
  decider: Config["decider"],
  baseline: Config["baseline"],
): Config {
  if (current.connections.some((c) => c.id === connection.id)) return current;
  const connections = [...current.connections];
  connections.splice(Math.min(index, connections.length), 0, connection);
  return {
    ...current,
    connections,
    decider: current.decider ?? decider,
    baseline: current.baseline ?? baseline,
  };
}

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
    const id = setInterval(
      () => void refresh(),
      state?.prices.refreshing ? 1000 : 4000,
    );
    return () => clearInterval(id);
  }, [refresh, state?.prices.refreshing]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: Scroll resets on navigation.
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
  }, [state, draft, autosave.reset]);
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
  }, [setQuitOpen]);
  function edit(next: Config, restoreConsent = false) {
    if (reloadLock.current) return;
    if (
      JSON.stringify(deciderTarget(draftRef.current ?? undefined)) !==
      JSON.stringify(deciderTarget(next))
    ) {
      consentFor.current = null;
      if (next.decider && !restoreConsent)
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
    leaving = false,
  ): Promise<T | undefined> {
    setBusy(true);
    setError("");
    try {
      const result = await (leaving
        ? autosave.leave(action)
        : autosave.run(action));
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
          "Fichier chargé. Les prochaines demandes utilisent ces réglages.",
        );
      });
    } finally {
      reloadLock.current = false;
      setReloading(false);
    }
  }
  const changeConnection = (connection: Connection) => {
    const current = draftRef.current;
    if (!current) return;
    const old = current.connections.find((c) => c.id === connection.id);
    if (!old) return;
    const removed = old.models
      .map((model, index) => ({ model, index }))
      .filter(({ model }) => !connection.models.some((m) => m.id === model.id));
    const baseline = removed.some(({ model }) => model.id === current.baseline)
      ? current.baseline
      : null;
    edit({
      ...current,
      connections: current.connections.map((c) =>
        c.id === connection.id ? connection : c,
      ),
      baseline: baseline ? null : current.baseline,
    });
    if (removed.length)
      notify(
        removed.length === 1
          ? `${removed[0].model.upstream || "Modèle"} retiré`
          : `${plural(removed.length, "modèle retiré", "modèles retirés")}`,
        "success",
        {
          label: "Annuler",
          run: () => {
            const latest = draftRef.current;
            if (!latest) return;
            const target = latest.connections.find(
              (c) => c.id === connection.id,
            );
            if (!target) return;
            const models = [...target.models];
            for (const { model, index } of removed)
              if (!models.some((m) => m.id === model.id))
                models.splice(Math.min(index, models.length), 0, model);
            edit({
              ...latest,
              baseline: latest.baseline ?? baseline,
              connections: latest.connections.map((c) =>
                c.id === connection.id ? { ...c, models } : c,
              ),
            });
          },
        },
      );
  };
  const removeConnection = (id: string) => {
    const current = draftRef.current;
    if (!current) return;
    const index = current.connections.findIndex((c) => c.id === id);
    if (index < 0) return;
    const connection = clone(current.connections[index]);
    const decider =
      current.decider?.connection === id ? clone(current.decider) : null;
    const baseline = connection.models.some((m) => m.id === current.baseline)
      ? current.baseline
      : null;
    const grant = decider?.consent ? deciderTarget(current) : null;
    edit({
      ...current,
      connections: current.connections.filter((c) => c.id !== id),
      decider: decider ? null : current.decider,
      baseline: baseline ? null : current.baseline,
    });
    notify(
      `${connection.name} retirée. Sa clé reste dans le coffre OS.`,
      "success",
      {
        label: "Annuler",
        run: () => {
          const latest = draftRef.current;
          if (!latest || latest.connections.some((c) => c.id === id)) return;
          const restoringDecider = !!decider && !latest.decider;
          const next = restoreConnection(
            latest,
            connection,
            index,
            decider,
            baseline,
          );
          if (restoringDecider && grant) consentFor.current = grant;
          edit(next, restoringDecider);
          if (restoringDecider && grant) {
            consentFor.current = grant;
            autosave.edit(next, grant);
          }
        },
      },
    );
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
        type="button"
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
          <nav className="breadcrumb" aria-label="Fil de navigation">
            <span>Espace local</span>
            <span aria-hidden="true">/</span>
            <strong>{page}</strong>
          </nav>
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
                <AttentionNeeded state={state} navigate={setPage} />
                <div className="overview-heading">
                  <section className="service-strip" aria-label="État du service">
                    <span
                      className={
                        healthy ? "service-state" : "service-state unavailable"
                      }
                    >
                      <CircleDot size={15} />
                      {healthy ? "Moteur disponible" : "Moteur indisponible"}
                    </span>
                    <span>
                      {plural(state.config.connections.length, "fournisseur")}
                    </span>
                    <span>
                      {plural(
                        models.filter(({ m }) => m.enabled).length,
                        "modèle",
                      )}
                    </span>
                    <span title="Fermer la fenêtre n’arrête pas les demandes">
                      {state.active} en cours
                    </span>
                  </section>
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
                        <h3>Aucune demande observée</h3>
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
                            type="button"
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
                                  "Modèle non sélectionné"}
                              </b>
                              <small>
                                {row.mode === "direct"
                                  ? "Direct"
                                  : row.profile
                                    ? profileLabel(row.profile)
                                    : "Automatique"}{" "}
                                · {statusLabel(row.status)} ·{" "}
                                {new Date(
                                  row.timestamp * 1000,
                                ).toLocaleTimeString("fr-FR", {
                                  hour: "2-digit",
                                  minute: "2-digit",
                                })}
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
                                {plural(
                                  connection.models.filter(
                                    (model) => model.enabled,
                                  ).length,
                                  "modèle autorisé",
                                  "modèles autorisés",
                                )}
                              </small>
                            </div>
                            <Badge
                              tone={
                                { reachable: "good", failed: "warn" }[
                                  state.connection_states[connection.id]
                                    ?.discovery ?? ""
                                ] ?? ""
                              }
                            >
                              {state.connection_states[connection.id]
                                ?.discovery === "reachable"
                                ? "Joignable"
                                : state.connection_states[connection.id]
                                      ?.discovery === "failed"
                                  ? "Ne répond pas"
                                  : "Non testée"}
                            </Badge>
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
                        conversation. Sans cet en-tête, chaque demande est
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
                    <p className="muted">
                      OMR n’a pas pu lire ce réglage sur cet appareil.
                    </p>
                  )}
                </Card>
                <ReasoningEffortSettings draft={draft} edit={edit} />
                <Card>
                  <h2>Aide et version</h2>
                  <p>OMR Desktop {version}</p>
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
                {/* biome-ignore lint/a11y/noLabelWithoutControl: Select renders a labelable Radix button. */}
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
                {/* biome-ignore lint/a11y/noLabelWithoutControl: Select renders a labelable Radix button. */}
                <label>
                  Choix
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
                    <summary>Détail des tokens et des modèles</summary>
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
                        {money(comparisons.difference)} ·{" "}
                        {plural(
                          comparisons.measured,
                          "reçu comparable",
                          "reçus comparables",
                        )}
                        , hors décideur.
                      </p>
                      <p className="muted">
                        Cache et raisonnement ne sont pas ajoutés aux totaux. Un
                        écart négatif signifie que le modèle choisi est plus
                        cher que la référence. Les tarifs cache inconnus ne sont
                        pas déduits.
                      </p>
                    </Card>
                    <Card>
                      <h2>Modèles</h2>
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
                                  <td>
                                    {profileNames[group.mode] ??
                                      (group.mode === "Direct"
                                        ? "Direct"
                                        : "Automatique")}
                                  </td>
                                  <td>
                                    {group.calls} / {group.failures}
                                  </td>
                                  <td>
                                    {number(usageTotals(group.rows).input)} /{" "}
                                    {number(usageTotals(group.rows).output)}
                                  </td>
                                  <td>
                                    {formatDuration(
                                      group.rows.some(
                                        (r) => r.elapsed_ms != null,
                                      )
                                        ? group.rows
                                            .filter((r) => r.elapsed_ms != null)
                                            .reduce(
                                              (sum, r) => sum + r.elapsed_ms!,
                                              0,
                                            ) /
                                            group.rows.filter(
                                              (r) => r.elapsed_ms != null,
                                            ).length
                                        : null,
                                    )}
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
                filterKey={`${period}-${mode}`}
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
        {state && draft && (
          <div hidden={page !== "Fournisseurs"}>
            {draft.connections.map((c) => (
              <ConnectionCard
                key={c.id}
                connection={c}
                refresh={refresh}
                state={state}
                busy={busy}
                change={changeConnection}
                remove={() => removeConnection(c.id)}
                act={act}
              />
            ))}
            <div data-tour="providers">
              <ProviderSetup
                busy={busy}
                add={(connection) => {
                  const current = draftRef.current;
                  if (!current) return;
                  edit({
                    ...current,
                    connections: [...current.connections, connection],
                    decider:
                      !current.decider &&
                      connection.url === "https://api.typesafe.ai/v1"
                        ? {
                            connection: connection.id,
                            model: "jev-1.13.0",
                            mode: "byok",
                            protocol: "jev",
                            consent: false,
                          }
                        : current.decider,
                  });
                }}
              />
            </div>
            <ModelRanking
              config={draft}
              change={edit}
              visible={page === "Fournisseurs"}
              run={act}
            />
            <details className="card">
              <summary>Fichier de configuration</summary>
              <ConfigFilePanel
                state={state}
                busy={busy || !healthy}
                dirty={dirty}
                load={() => void loadConfigFile()}
              />
            </details>
          </div>
        )}
        <footer>
          <span>
            <ShieldCheck size={13} />
            Vos messages ne sont pas conservés
          </span>
          <span>
            OMR Desktop ·{" "}
            {state
              ? `version ${state.revision} des réglages`
              : "moteur non connecté"}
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
        description="Le moteur local sera arrêté. Vos clients devront être reconnectés après un redémarrage."
      >
        <p>
          {state
            ? plural(state.active, "demande en cours", "demandes en cours")
            : "Nombre de demandes en cours inconnu"}
          .
        </p>
        <Switch
          checked={force}
          onCheckedChange={setForce}
          label="J’accepte d’interrompre les demandes en cours"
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
              void act(
                () => invoke("quit", { force: confirmed }),
                undefined,
                true,
              );
            }}
          >
            Arrêter le moteur et quitter
          </Button>
        </div>
      </Modal>
    </div>
  );
}
