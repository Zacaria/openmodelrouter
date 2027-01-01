// biome-ignore lint/correctness/noUnusedVariables: the register() wrapper that scripts/build.py adds uses it
function Page() {
  const [a, setA] = useState(getAddress);
  const [overview, setOverview] = useState(null);
  const [decisions, setDecisions] = useState(null);
  const [services, setServices] = useState(null);
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState(null);
  const [settingsError, setSettingsError] = useState(null);
  const [tick, setTick] = useState(0);
  const [busy, setBusy] = useState(true);
  const [updated, setUpdated] = useState(null);
  const queryRef = useRef("");
  const go = (patch) => {
    const next = { ...a, ...patch };
    setA(next);
    putAddress(next);
  };
  useEffect(() => {
    const read = () => setA(getAddress());
    window.addEventListener("popstate", read);
    window.addEventListener("hashchange", read);
    return () => {
      window.removeEventListener("popstate", read);
      window.removeEventListener("hashchange", read);
    };
  }, []);
  useEffect(() => {
    const timer = setInterval(() => {
      if (!document.hidden) setTick((x) => x + 1);
    }, 60000);
    return () => clearInterval(timer);
  }, []);
  const query = new URLSearchParams({
    days: a.days,
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  });
  ["source", "model", "effort", "mode", "status"].forEach((key) => {
    if (a[key]) query.set(key, a[key]);
  });
  const qs = query.toString();
  queryRef.current = qs;
  const loadSettings = async () => {
    try {
      const result = await api("settings");
      setSettings(result);
      setSettingsError(null);
      return result;
    } catch (e) {
      setSettingsError(e);
      throw e;
    }
  };
  useEffect(() => {
    loadSettings().catch(() => {});
  }, [tick]);
  useEffect(() => {
    let live = true;
    setBusy(true);
    async function load() {
      try {
        const [o, d, s] = await Promise.all([
          api("overview?" + qs),
          api("decisions?" + qs + "&limit=50"),
          api("services"),
        ]);
        if (!live) return;
        setOverview(o);
        setDecisions(d);
        setServices(s);
        setError(null);
        setUpdated(new Date());
      } catch (e) {
        if (live) setError(e);
      } finally {
        if (live) setBusy(false);
      }
    }
    load();
    return () => {
      live = false;
    };
  }, [qs, tick]);
  const more = async () => {
    const requestQuery = qs;
    try {
      const page = await api(
        "decisions?" + qs + "&limit=50&before=" + encodeURIComponent(decisions.next),
      );
      if (queryRef.current === requestQuery)
        setDecisions((previous) => ({ ...page, rows: [...previous.rows, ...page.rows] }));
    } catch (e) {
      setError(e);
    }
  };
  const tabKey = (event, index) => {
    const next =
      event.key === "ArrowRight"
        ? (index + 1) % 3
        : event.key === "ArrowLeft"
          ? (index + 2) % 3
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? 2
              : -1;
    if (next < 0) return;
    event.preventDefault();
    go({ tab: tabs[next][0] });
    document.getElementById("omr-tab-" + tabs[next][0])?.focus();
  };
  const t = overview?.totals || {};
  const metric = a.metric || "requests";
  const saved = t.saving_usd;
  const figures = [
    [
      "requests",
      "Demandes",
      number(t.requests, 0),
      number(t.choices, 0) + " choix de modèle · " + number(t.follow_ups, 0) + " suites d’outil",
    ],
    [
      "cost",
      "Coût",
      money(t.cost_usd),
      "équivalent API" +
        (t.cost_usd != null && t.unpriced > 0
          ? ", sans " + plural(t.unpriced, "demande") + " au prix inconnu"
          : ""),
    ],
    [
      "saving",
      "Écart face à Opus",
      t.saving_ratio == null
        ? "non mesuré"
        : (saved >= 0 ? "− " : "+ ") + percent(Math.abs(t.saving_ratio)),
      saved == null
        ? ""
        : money(Math.abs(saved)) +
          " de " +
          (saved >= 0 ? "moins" : "plus") +
          " qu’Opus 5.6 à tokens égaux",
    ],
    [
      "latency",
      "Latence de décision",
      duration(t.decision_ms?.p50),
      t.decision_ms?.p95 == null ? "" : "95 % des choix sous " + duration(t.decision_ms.p95),
    ],
    [
      "errors",
      "Erreurs et replis",
      plural(t.errors || 0, "erreur"),
      t.fallbacks == null ? "replis : non mesuré" : plural(t.fallbacks, "repli") + " sur Claude",
    ],
    [
      "tokens",
      "Tokens",
      compact(t.tokens?.total),
      t.tokens?.total ? percent(t.tokens.cache_read / t.tokens.total) + " lus en cache" : "",
    ],
  ];
  const down = (services?.services || []).filter((s) => s.responding === false);
  const responding = (services?.services || []).filter((s) => s.responding === true).length;
  const disabled = settings?.plugin?.values?.enabled === false;
  const status = down.length
    ? "Le service " + down[0].label + " ne répond pas"
    : disabled
      ? "Routage désactivé"
      : services
        ? "Routage actif · " +
          number(responding, 0) +
          " service" +
          (responding === 1 ? " répond" : "s répondent")
        : "État en cours de lecture";
  const failing = t.requests > 0 && t.errors / t.requests > 0.05 && a.status !== "error";
  const alerts = [
    ...down.map((s) => ({ text: "Le service « " + s.label + " » ne répond pas." })),
    disabled && {
      text: "OMR ne choisit plus le modèle des chats.",
      action: "Ouvrir les réglages",
      go: { tab: "settings" },
    },
    settings?.engine?.pending && {
      text: "Des réglages attendent la fin des conversations OMR en cours.",
      action: "Ouvrir les réglages",
      go: { tab: "settings" },
    },
    failing && {
      text: percent(t.errors / t.requests) + " des demandes ont échoué sur cette période.",
      action: "Voir les erreurs",
      go: { status: "error", tab: "decisions" },
    },
  ].filter(Boolean);
  const retry = h("button", { onClick: () => setTick((x) => x + 1) }, "Réessayer");
  const time = updated?.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const missing = (e) =>
    statusOf(e) === 404
      ? "Cette page s’affichera au prochain redémarrage de Hermes."
      : "Impossible de lire les données.";
  const failure = (e) =>
    h("section", { className: "omr-box", role: "alert" }, h("p", null, missing(e)), retry);
  const skeleton = h(
    "div",
    { className: "omr-skeleton", "aria-label": "Chargement" },
    h("div"),
    h("div"),
    h("div"),
  );

  const overviewTab = () =>
    h(
      SDK.React.Fragment,
      null,
      t.requests === 0 && h("p", null, "Aucune demande sur cette période."),
      h(
        "div",
        { className: "omr-figures" },
        figures.map(([id, label, value, sub]) =>
          h(
            "button",
            {
              key: id,
              className: "omr-figure",
              "aria-pressed": metric === id,
              onClick: () => go({ metric: id }),
            },
            h("span", null, label),
            h("strong", { className: value === "non mesuré" ? "omr-unmeasured" : "" }, value),
            h("small", null, sub),
          ),
        ),
      ),
      h(
        "section",
        { className: "omr-box" },
        h("h2", null, figures.find((x) => x[0] === metric)?.[1] || "Demandes"),
        ["cost", "saving", "tokens"].includes(metric) &&
          a.source !== "engine" &&
          h(
            "p",
            { className: "omr-muted" },
            overview.sources?.chat?.cost_since
              ? "Chats : consommation mesurée depuis le " +
                  shortDate(overview.sources.chat.cost_since) +
                  "."
              : "Chats : consommation pas encore mesurée, seuls les modèles OMR sont comptés.",
          ),
        h(Chart, { data: overview, metric }),
        metric === "latency" &&
          t.decision_ms?.count > 0 &&
          h(DurationHistogram, { bins: overview.decision_histogram || [] }),
        metric === "errors" &&
          h(ErrorList, { errors: overview.errors || [], status: a.status, go }),
      ),
      h(
        "div",
        { className: "omr-grid" },
        h(ModelList, { items: overview.models || [], total: t.requests, go, selected: a.model }),
        h(
          "div",
          { className: "omr-side" },
          h(ShareList, {
            title: "Efforts",
            items: overview.efforts || [],
            total: t.requests,
            label: (x) => effortName(x.effort),
            filter: (x) => ["effort", x.effort ?? "unset"],
            selected: a.effort,
            go,
          }),
          h(ShareList, {
            title: "Modes",
            items: overview.modes || [],
            total: t.requests,
            label: (x) => modes[x.mode] || x.mode,
            filter: (x) => ["mode", x.mode],
            selected: a.mode,
            go,
          }),
        ),
      ),
      h(
        "div",
        { className: "omr-grid omr-grid-half" },
        h(ShareList, {
          title: "Pourquoi ce modèle",
          items: overview.reasons || [],
          total: t.requests,
          label: (x) => reason(x.reason),
        }),
        h(ServiceList, { services }),
      ),
      h(
        "section",
        { className: "omr-box" },
        h("h2", null, "Dernières décisions"),
        h(Rows, { rows: (decisions?.rows || []).slice(0, 8) }),
        h("button", { onClick: () => go({ tab: "decisions" }) }, "Toutes les décisions"),
      ),
      h(Calculation, { overview }),
    );
  const decisionsTab = () =>
    h(
      "section",
      { className: "omr-box" },
      h("h2", null, plural(decisions?.total || 0, "décision")),
      h(Rows, { rows: decisions?.rows || [] }),
      decisions?.next && h("button", { onClick: more }, "Voir plus"),
    );
  const reading = () =>
    !overview
      ? error
        ? failure(error)
        : skeleton
      : h(
          SDK.React.Fragment,
          null,
          h(Filters, { a, go, data: overview }),
          h(
            "div",
            { className: busy ? "omr-reading omr-dim" : "omr-reading", "aria-busy": busy },
            a.tab === "overview" ? overviewTab() : decisionsTab(),
          ),
        );

  return h(
    "main",
    { className: "omr-root" },
    h(
      "header",
      { className: "omr-header" },
      h(
        "div",
        null,
        h("h1", null, "OMR"),
        h(
          "p",
          null,
          h("span", {
            className: "omr-dot" + (down.length || disabled ? " omr-dot-off" : ""),
            "aria-hidden": true,
          }),
          status,
        ),
      ),
      h(
        "div",
        { className: "omr-controls" },
        a.tab !== "settings" &&
          h(
            "div",
            { className: "omr-segments", role: "group", "aria-label": "Période" },
            [1, 7, 30, 90].map((n) =>
              h(
                "button",
                { key: n, "aria-pressed": a.days === n, onClick: () => go({ days: n }) },
                n === 1 ? "24 h" : n + " j",
              ),
            ),
          ),
        h(
          "button",
          { onClick: () => setTick((x) => x + 1), disabled: busy },
          busy ? "Actualisation…" : "Actualiser",
        ),
        time && h("span", { className: "omr-muted" }, "lu à " + time),
      ),
    ),
    h(
      "nav",
      { role: "tablist", "aria-label": "Pages OMR", className: "omr-tabs" },
      tabs.map(([id, label], i) =>
        h(
          "button",
          {
            key: id,
            id: "omr-tab-" + id,
            role: "tab",
            "aria-controls": "omr-panel",
            "aria-selected": a.tab === id,
            tabIndex: a.tab === id ? 0 : -1,
            onKeyDown: (e) => tabKey(e, i),
            onClick: () => go({ tab: id }),
          },
          label,
        ),
      ),
    ),
    error &&
      overview &&
      h(
        "div",
        { className: "omr-notice", role: "status" },
        h("span", null, "Dernière lecture à " + time + ", actualisation impossible."),
        retry,
      ),
    a.tab !== "settings" &&
      alerts.map((x) =>
        h(
          "div",
          { key: x.text, className: "omr-notice", role: "status" },
          h("span", null, x.text),
          x.action && h("button", { onClick: () => go(x.go) }, x.action),
        ),
      ),
    h(
      "div",
      { id: "omr-panel", role: "tabpanel", "aria-labelledby": "omr-tab-" + a.tab },
      a.tab !== "settings"
        ? reading()
        : settings
          ? h(Settings, { data: settings, reload: loadSettings })
          : settingsError
            ? failure(settingsError)
            : skeleton,
    ),
  );
}
