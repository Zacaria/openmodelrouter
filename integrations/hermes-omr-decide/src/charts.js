const errorNames = {
  unsupported_decision_context: "Message qu’OMR ne sait pas évaluer",
  upstream_timeout: "Le fournisseur n’a pas répondu à temps",
  subscription_expired: "Connexion à l’abonnement expirée",
  request_failed: "La demande a échoué",
  continuity_route_unavailable: "Le modèle de la conversation n’était plus disponible",
  decision_failed: "OMR n’a pas pu choisir",
  invalid_request: "Demande refusée",
};
const errorName = (name) => errorNames[name] || "Autre erreur";
const errorHelp = {
  unsupported_decision_context:
    "OMR a refusé la demande : le dernier message contient une image ou un fichier, est vide, ou dépasse 64 Ko.",
};

/** Series of a metric: name, value in a bucket, and what the axis counts. */
function chartSeries(data, metric) {
  if (metric === "requests") {
    const totals = new Map();
    (data.models || [])
      .filter((x) => x.model != null)
      .forEach((x) => {
        totals.set(x.model, (totals.get(x.model) || 0) + x.requests);
      });
    const names = [...totals]
      .filter((x) => x[1] > 0)
      .sort((a, b) => b[1] - a[1])
      .map((x) => x[0])
      .slice(0, 4);
    const known = (b) => names.reduce((sum, name) => sum + (b.models?.[name] || 0), 0);
    const rest = (b) => (b.requests == null ? null : b.requests - known(b));
    const series = names.map((name) => ({
      name,
      get: (b) => (b.requests == null ? null : b.models?.[name] || 0),
    }));
    return (data.buckets || []).some((b) => rest(b) > 0)
      ? [...series, { name: "Autres ou refusées", get: rest }]
      : series;
  }
  if (metric === "tokens")
    return [
      { name: "Lus en cache", get: (b) => b.tokens?.cache_read },
      { name: "Entrée", get: (b) => b.tokens?.input },
      { name: "Écrits en cache", get: (b) => b.tokens?.cache_write },
      { name: "Sortie", get: (b) => b.tokens?.output },
    ];
  if (metric === "errors")
    return [
      { name: "Erreurs", get: (b) => b.errors },
      { name: "Replis", get: (b) => b.fallbacks },
    ];
  if (metric === "latency")
    return [
      { name: "Médiane", get: (b) => b.decision_p50 },
      { name: "95 % sous", get: (b) => b.decision_p95 },
    ];
  if (metric === "cost")
    return [
      { name: "Coût", get: (b) => b.cost_usd },
      { name: "Au prix d’Opus 5.6", get: (b) => b.reference_usd },
    ];
  return [
    {
      name: "Économie",
      get: (b) =>
        b.reference_usd == null || b.cost_usd == null ? null : b.reference_usd - b.cost_usd,
    },
  ];
}

/** Round graduations from 0 to just above `value`. */
function axisTicks(value) {
  if (!(value > 0)) return [0, 1];
  const base = 10 ** Math.floor(Math.log10(value / 3));
  const step = [1, 2, 2.5, 5, 10].map((x) => x * base).find((x) => value / x <= 4);
  return Array.from({ length: Math.ceil(value / step - 1e-9) + 1 }, (_, i) => i * step);
}
function axisLabel(value, metric) {
  if (value === 0) return "0";
  if (metric === "latency")
    return value >= 1000 ? number(value / 1000, 1) + " s" : number(value, 0) + " ms";
  if (metric === "cost" || metric === "saving") return number(value, 2) + " $";
  return compact(value);
}
function exact(value, metric) {
  if (metric === "cost" || metric === "saving") return money(value);
  if (metric === "latency") return duration(value);
  return number(value, 0);
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Chart({ data, metric }) {
  const [active, setActive] = useState(null);
  const hourly = data.period?.unit === "hour";
  const all = data.buckets || [];
  const first = all.findIndex((b) => b.requests != null);
  const buckets = first < 0 ? [] : all.slice(first);
  const gap = first < 0 ? all.length : first;
  const series = chartSeries(data, metric);
  const lines = metric === "latency";
  const overlaid = lines || metric === "cost";
  const values = buckets.map((b) => series.map((s) => s.get(b) ?? null));
  const tops = values.map((row) =>
    overlaid ? Math.max(0, ...row) : row.reduce((sum, x) => sum + Math.max(0, x || 0), 0),
  );
  const ticks = axisTicks(Math.max(0, ...tops));
  const max = ticks[ticks.length - 1];
  const label = (bucket) =>
    hourly
      ? shortDate(bucket.start, true)
      : new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" }).format(
          new Date(bucket.start),
        );
  const count = buckets.length;
  const every = Math.ceil(count / 8);
  const everyNarrow = Math.ceil(count / 4);
  const keyboard = (event) => {
    if (event.key === "Escape") return setActive(null);
    const move = {
      ArrowLeft: (i) => i - 1,
      ArrowRight: (i) => i + 1,
      Home: () => 0,
      End: () => count - 1,
    }[event.key];
    if (!move || !count) return;
    event.preventDefault();
    setActive((i) => Math.max(0, Math.min(count - 1, move(i ?? 0))));
  };
  const column = (bucket, i) => {
    const row = values[i];
    const fromEnd = count - 1 - i;
    const missing = bucket.requests > 0 && row.every((x) => x == null);
    return h(
      "div",
      {
        key: bucket.start,
        className: "omr-column" + (active === i ? " omr-column-active" : ""),
        onMouseEnter: () => setActive(i),
        onMouseLeave: () => setActive(null),
        onClick: () => setActive(i),
      },
      missing && !lines && h("span", { className: "omr-hatch omr-bar-missing" }),
      !lines &&
        h(
          "div",
          { className: overlaid ? "omr-overlay" : "omr-stack" },
          row.map(
            (value, j) =>
              value > 0 &&
              h("span", {
                key: j,
                className: "omr-bar " + (overlaid && j === 1 ? "omr-reference" : "omr-series-" + j),
                style: { height: (value / max) * 100 + "%" },
              }),
          ),
        ),
      lines &&
        row.map(
          (value, j) =>
            value != null &&
            h("span", {
              key: j,
              className: "omr-point omr-series-" + j,
              style: { bottom: (value / max) * 100 + "%" },
            }),
        ),
      fromEnd % every === 0 &&
        h(
          "small",
          { className: fromEnd % everyNarrow === 0 ? "" : "omr-wide-only" },
          shortDate(bucket.start, hourly),
        ),
    );
  };
  const segments = (j) =>
    buckets.slice(1).map(
      (_, i) =>
        values[i][j] != null &&
        values[i + 1][j] != null &&
        h("line", {
          key: j + "-" + i,
          className: "omr-line-" + j,
          vectorEffect: "non-scaling-stroke",
          x1: ((i + 0.5) / count) * 100,
          x2: ((i + 1.5) / count) * 100,
          y1: 100 - (values[i][j] / max) * 100,
          y2: 100 - (values[i + 1][j] / max) * 100,
        }),
    );
  return h(
    "div",
    { className: "omr-chart-wrap" },
    h(
      "div",
      { className: "omr-legend" },
      series.map((s, j) =>
        h(
          "span",
          { key: s.name },
          h("i", {
            className:
              (metric === "cost" && j === 1 ? "omr-reference" : "omr-series-" + j) +
              (lines ? " omr-swatch-line" : ""),
          }),
          s.name,
        ),
      ),
    ),
    h(
      "div",
      {
        className: "omr-chart omr-chart-" + metric,
        tabIndex: 0,
        role: "group",
        "aria-label": "Graphique. Les flèches parcourent les dates.",
        onKeyDown: keyboard,
        onFocus: () => setActive((i) => i ?? (count ? count - 1 : null)),
        onBlur: () => setActive(null),
      },
      ticks.map((tick) =>
        h(
          "div",
          {
            key: tick,
            className: "omr-tick",
            style: { bottom: (tick / max) * 100 + "%" },
            "aria-hidden": true,
          },
          h("span", null, axisLabel(tick, metric)),
        ),
      ),
      h(
        "div",
        { className: "omr-plot" },
        gap > 0 &&
          h(
            "div",
            {
              className: "omr-hatch omr-gap",
              style: { flexBasis: (count ? Math.min(22, (gap / all.length) * 100) : 100) + "%" },
            },
            h(
              "span",
              null,
              count ? "non mesuré avant le " + shortDate(buckets[0].start) : "non mesuré",
            ),
          ),
        h(
          "div",
          { className: "omr-columns" },
          lines &&
            h(
              "svg",
              { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": true },
              series.flatMap((_, j) => segments(j)),
            ),
          buckets.map(column),
          active != null &&
            buckets[active] &&
            h(
              "div",
              {
                className: "omr-tooltip",
                role: "status",
                style: { "--omr-x": ((active + 0.5) / count) * 100 + "%" },
              },
              h("strong", null, label(buckets[active])),
              series.map((s, j) =>
                h(
                  "div",
                  { key: s.name },
                  h("span", null, s.name),
                  h("b", null, exact(values[active][j], metric)),
                ),
              ),
              !overlaid &&
                series.length > 1 &&
                metric !== "errors" &&
                h(
                  "div",
                  null,
                  h("span", null, "Total"),
                  h(
                    "b",
                    null,
                    values[active].every((x) => x == null) ? "non mesuré" : number(tops[active], 0),
                  ),
                ),
            ),
        ),
      ),
    ),
    h(
      "table",
      { className: "omr-sr-only" },
      h("caption", null, "Données du graphique"),
      h(
        "thead",
        null,
        h(
          "tr",
          null,
          h("th", null, "Date"),
          series.map((s) => h("th", { key: s.name }, s.name)),
        ),
      ),
      h(
        "tbody",
        null,
        buckets.map((b, i) =>
          h(
            "tr",
            { key: b.start },
            h("th", null, label(b)),
            values[i].map((x, j) => h("td", { key: j }, exact(x, metric))),
          ),
        ),
      ),
    ),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function DurationHistogram({ bins }) {
  const top = Math.max(1, ...bins.map((b) => b.requests));
  return h(
    "div",
    { className: "omr-durations" },
    h("h3", null, "Répartition des durées"),
    bins.map((bin, i) =>
      h(
        "div",
        { key: i, className: "omr-duration" },
        h(
          "span",
          null,
          bin.upto_ms == null
            ? "plus de " + duration(bins[i - 1]?.upto_ms)
            : (i ? duration(bins[i - 1].upto_ms) + " à " : "moins de ") + duration(bin.upto_ms),
        ),
        h(
          "span",
          { className: "omr-progress" },
          h("i", { style: { width: (bin.requests / top) * 100 + "%" } }),
        ),
        h("b", null, number(bin.requests, 0)),
      ),
    ),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function ErrorList({ errors, status, go }) {
  if (!errors.length) return h("p", { className: "omr-muted" }, "Aucune erreur sur cette période.");
  return h(
    "div",
    { className: "omr-errors" },
    errors.map((e) =>
      h(
        "button",
        {
          key: e.source + e.error,
          className: "omr-row",
          title: e.error,
          "aria-pressed": status === "error",
          onClick: () => go({ status: status === "error" ? null : "error" }),
        },
        h(
          "span",
          null,
          h("b", null, errorName(e.error)),
          errorHelp[e.error] && h("small", null, errorHelp[e.error]),
        ),
        h("b", null, number(e.requests, 0)),
        h("small", null, "dernière : " + date(e.last_at)),
      ),
    ),
  );
}
