// The OMR tab of omr-v2: what was set aside, per day and per project. Chart gestures follow Pilotage's Indicators view.
const periodDays = [
  [1, "aujourd’hui"],
  [7, "7 derniers jours"],
  [14, "14 derniers jours"],
  [30, "30 derniers jours"],
];
const metrics = {
  tokens: {
    field: "tokens_avoided",
    title: "Tokens évités par jour",
    text: (value) => compact(value),
  },
  cost: { field: "cost_avoided_usd", title: "Coût évité par jour", text: (value) => money(value) },
};
const noon = (day) => new Date(day + "T12:00:00Z");
const dayText = (day, more) =>
  new Intl.DateTimeFormat("fr-FR", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
    ...more,
  }).format(noon(day));
function shiftDay(day, by) {
  const d = noon(day);
  d.setUTCDate(d.getUTCDate() + by);
  return d.toISOString().slice(0, 10);
}
const isDay = (day) =>
  /^\d{4}-\d\d-\d\d$/.test(day) && !Number.isNaN(noon(day).getTime()) && shiftDay(day, 0) === day;
const localDay = () =>
  new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const projectKey = (p) => p.id ?? "none";
const projectName = (p) => (p.id == null ? "Sans projet" : p.name || p.id);
const swatch = (rank) => "omr-v2-swatch omr-series-" + Math.min(rank, 4);
const sum = (list) => {
  const known = list.filter((v) => v != null);
  return known.length ? known.reduce((a, b) => a + b, 0) : null;
};

// The address keeps the period, project and metric; the bundled desktop app has them in its hash route.
const pageQuery = () =>
  new URLSearchParams(desktop ? location.hash.split("?")[1] || "" : location.search);
function readPage() {
  const q = pageQuery(),
    start = q.get("start"),
    end = q.get("end");
  const range = isDay(start) && isDay(end) && start <= end && end <= shiftDay(start, 365);
  return {
    days: !range && [1, 14, 30].includes(+q.get("days")) ? +q.get("days") : 7,
    start: range ? start : null,
    end: range ? end : null,
    project: q.get("project") || null,
    metric: q.get("metric") === "cost" ? "cost" : null,
    before: history.state?.omrBefore || null,
  };
}
function writePage(page, replace) {
  if (desktop && !location.hash.startsWith("#/omr-v2")) return;
  const q = pageQuery();
  ["days", "start", "end", "project", "metric"].forEach((key) => {
    q.delete(key);
  });
  Object.entries(page.start ? { start: page.start, end: page.end } : { days: page.days })
    .concat([
      ["project", page.project],
      ["metric", page.metric],
    ])
    .forEach(([key, value]) => {
      if (value != null) q.set(key, value);
    });
  const url =
    location.pathname + (desktop ? location.search + "#/omr-v2?" + q : "?" + q + location.hash);
  history[replace ? "replaceState" : "pushState"]({ omrBefore: page.before }, "", url);
}

function axisLabels(ticks, cost) {
  const step = ticks[1] - ticks[0],
    top = Math.max(...ticks.map(Math.abs));
  const [unit, suffix] = cost
    ? [1, " $"]
    : top >= 1e6
      ? [1e6, " M"]
      : top >= 1e3
        ? [1e3, " k"]
        : [1, ""];
  let digits = 0;
  // As many decimals as the step needs, so that two graduations never read the same.
  while (
    digits < 8 &&
    Math.abs((step / unit) * 10 ** digits - Math.round((step / unit) * 10 ** digits)) > 1e-6
  )
    digits++;
  if (cost && digits) digits = Math.max(2, digits);
  const format = new Intl.NumberFormat("fr-FR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return ticks.map((v) => (v === 0 ? "0" : format.format(v / unit) + suffix));
}

function Chart({ dates, values, series, today, metric, empty, onMetric, onRange }) {
  const [selected, setSelected] = useState(null),
    [brush, setBrush] = useState(null),
    drag = useRef(null);
  const n = dates.length,
    picked = dates.indexOf(selected),
    active = picked < 0 ? n - 1 : picked,
    m = metrics[metric];
  const stacks = dates.map((_, i) => {
    let up = 0,
      down = 0;
    const parts = [];
    if (values[i] != null)
      series.forEach((s) => {
        const value = s.values[i];
        if (!value) return;
        parts.push({
          s,
          from: value > 0 ? up : down + value,
          size: Math.abs(value),
          below: value < 0,
        });
        if (value > 0) up += value;
        else down += value;
      });
    return { parts, up, down };
  });
  const top = Math.max(0, ...stacks.map((s) => s.up)),
    bottom = Math.min(0, ...stacks.map((s) => s.down));
  // A step finer than four per axis: the bars fill the plot, above zero and below.
  const step = axisTicks(0.7 * (top - bottom || 1))[1];
  const low = Math.floor(bottom / step) * step,
    high = Math.max(Math.ceil(top / step - 1e-9) * step, low + step);
  const ticks = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, i) =>
    Number((low + i * step).toPrecision(12)),
  );
  const lead = values.findIndex((v) => v != null),
    labels = lead < 0 ? [] : axisLabels(ticks, metric === "cost");
  const at = (v) => (100 * (v - low)) / (high - low) + "%";
  const dayValue = (i) =>
    (dates[i] === today ? "aujourd’hui" : dayText(dates[i], { weekday: "short" })) +
    " · " +
    m.text(values[i]);
  const span = (b) => [Math.min(b.from, b.to), Math.max(b.from, b.to)];
  const brushText = (b) => {
    const [from, to] = span(b);
    return (
      dayText(dates[from]) +
      " → " +
      dayText(dates[to]) +
      " · " +
      (to - from + 1) +
      (to > from ? " jours" : " jour")
    );
  };
  const percent = (v) => (100 * v) / n + "%";

  const indexAt = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) / r.width) * n)));
  };
  const pick = (i) => setSelected(dates[i]);
  const down = (e) => {
    if (e.button != null && e.button !== 0) return;
    const i = indexAt(e);
    pick(i);
    drag.current = { x: e.clientX, y: e.clientY, index: i, id: e.pointerId, mode: "" };
    setBrush({ from: i, to: i });
    if (e.pointerType === "mouse") e.currentTarget.setPointerCapture(e.pointerId);
  };
  const move = (e) => {
    const d = drag.current;
    if (!d) {
      if (e.pointerType === "mouse") pick(indexAt(e));
      return;
    }
    const dx = e.clientX - d.x,
      dy = e.clientY - d.y;
    if (!d.mode && Math.max(Math.abs(dx), Math.abs(dy)) > 8) {
      d.mode = Math.abs(dx) > Math.abs(dy) ? "horizontal" : "vertical";
      if (d.mode === "horizontal") e.currentTarget.setPointerCapture(d.id);
      else setBrush(null);
    }
    if (d.mode === "horizontal") {
      const i = indexAt(e);
      pick(i);
      setBrush({ from: d.index, to: i });
    }
  };
  const cancel = () => {
    drag.current = null;
    setBrush(null);
  };
  const up = (e) => {
    const d = drag.current;
    cancel();
    if (d && d.mode === "horizontal" && n > 1) {
      const i = indexAt(e);
      onRange(dates[Math.min(d.index, i)], dates[Math.max(d.index, i)]);
    }
  };
  const keyDown = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      if (drag.current) cancel();
      else setSelected(null);
      return;
    }
    const next = { ArrowLeft: active - 1, ArrowRight: active + 1, Home: 0, End: n - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    pick(Math.max(0, Math.min(n - 1, next)));
  };

  // Dates counted back from the last day; a narrow page keeps every other one of them or fewer.
  const every = Math.ceil(n / 8),
    everyNarrow = every * Math.ceil(n / 4 / every);
  const centre = brush ? (brush.from + brush.to + 1) / 2 : active + 0.5;
  return h(
    "article",
    { className: "omr-v2-chart" },
    h(
      "header",
      null,
      h("h2", null, m.title),
      h("span", { className: "omr-v2-readout" }, brush ? brushText(brush) : dayValue(active)),
      h(
        "div",
        { className: "omr-segments", role: "group", "aria-label": "Mesure" },
        [
          ["tokens", "Tokens"],
          ["cost", "Coût"],
        ].map(([key, label]) =>
          h(
            "button",
            { key, type: "button", "aria-pressed": metric === key, onClick: () => onMetric(key) },
            label,
          ),
        ),
      ),
    ),
    h(
      "div",
      { className: "omr-v2-body" },
      h(
        "div",
        {
          className: "omr-v2-y",
          "aria-hidden": true,
          style: { width: Math.max(1, ...labels.map((l) => l.length)) + "ch" },
        },
        labels.map((label, i) => h("span", { key: i, style: { bottom: at(ticks[i]) } }, label)),
      ),
      h(
        "div",
        {
          className: "omr-v2-plot",
          role: "slider",
          tabIndex: 0,
          "aria-label": m.title,
          "aria-valuemin": 0,
          "aria-valuemax": n - 1,
          "aria-valuenow": active,
          "aria-valuetext": dayValue(active),
          onKeyDown: keyDown,
          onBlur: () => setSelected(null),
          onPointerDown: down,
          onPointerMove: move,
          onPointerUp: up,
          onPointerCancel: cancel,
          onPointerLeave: (e) => {
            if (e.pointerType === "mouse" && !drag.current) setSelected(null);
          },
        },
        labels.length > 0 &&
          ticks.map((v) =>
            h("i", {
              key: v,
              className: "omr-v2-grid" + (v === 0 ? " omr-v2-zero" : ""),
              style: { bottom: at(v) },
            }),
          ),
        brush
          ? h("i", {
              className: "omr-v2-brush",
              style: {
                left: percent(span(brush)[0]),
                width: percent(span(brush)[1] - span(brush)[0] + 1),
              },
            })
          : picked >= 0 &&
              h("i", {
                className: "omr-v2-hover",
                style: { left: percent(picked), width: percent(1) },
              }),
        dates.map((date, i) =>
          h(
            "div",
            {
              key: date,
              "data-day": date,
              className:
                "omr-v2-day" +
                (values[i] == null ? " omr-hatch" : "") +
                (date === today ? " omr-v2-today" : ""),
              style: { left: percent(i), width: percent(1) },
            },
            stacks[i].parts.map((part) =>
              h("i", {
                key: part.s.swatch,
                className:
                  "omr-v2-segment omr-series-" +
                  part.s.swatch +
                  (part.below ? " omr-v2-below" : ""),
                style: { bottom: at(part.from), height: (100 * part.size) / (high - low) + "%" },
              }),
            ),
          ),
        ),
        lead !== 0 &&
          h(
            "div",
            { className: "omr-v2-gap", style: { width: lead < 0 ? "100%" : percent(lead) } },
            h(
              "span",
              null,
              lead < 0 ? empty : "non mesuré avant le " + shortDate(noon(dates[lead])),
            ),
          ),
        brush &&
          h("i", { className: "omr-v2-dim", style: { left: 0, width: percent(span(brush)[0]) } }),
        brush &&
          h("i", {
            className: "omr-v2-dim",
            style: { left: percent(span(brush)[1] + 1), right: 0 },
          }),
        (brush || picked >= 0) &&
          h(
            "span",
            {
              className: "omr-v2-tag",
              style: { left: percent(centre), transform: "translateX(-" + percent(centre) + ")" },
            },
            brush ? brushText(brush) : dayValue(active),
          ),
      ),
      h(
        "div",
        { className: "omr-v2-x", "aria-hidden": true },
        dates.map((date, i) => {
          const back = n - 1 - i,
            x = (i + 0.5) / n;
          return (
            back % every === 0 &&
            h(
              "span",
              {
                key: date,
                className: back % everyNarrow ? "omr-wide-only" : "",
                style:
                  n > 8 && x > 0.94
                    ? { right: 0 }
                    : n > 8 && x < 0.06
                      ? { left: 0 }
                      : { left: 100 * x + "%", transform: "translateX(-50%)" },
              },
              dayText(date),
            )
          );
        }),
      ),
    ),
    series.length > 0 &&
      h(
        "ul",
        { className: "omr-v2-legend" },
        series.map((s) =>
          h(
            "li",
            { key: s.swatch },
            h("i", { className: swatch(s.swatch), "aria-hidden": true }),
            h("span", null, s.name),
            h("b", null, m.text(picked < 0 ? s.total : s.values[picked])),
          ),
        ),
      ),
  );
}

function chartData(data, chosen, field) {
  const of = (p) => p.daily.map((day) => day?.[field] ?? null);
  const one = (p, rank) => ({
    name: projectName(p),
    swatch: Math.min(rank, 4),
    values: of(p),
    total: p.total[field],
  });
  if (chosen) {
    const rank = data.projects.findIndex((p) => projectKey(p) === chosen);
    return rank < 0
      ? { series: [], values: data.dates.map(() => null) }
      : { series: [one(data.projects[rank], rank)], values: of(data.projects[rank]) };
  }
  const series = data.projects.slice(0, 4).map(one),
    rest = data.projects.slice(4);
  if (rest.length)
    series.push({
      name: "Autres projets",
      swatch: 4,
      values: data.dates.map((_, i) => sum(rest.map((p) => p.daily[i]?.[field]))),
      total: sum(rest.map((p) => p.total[field])),
    });
  return { series, values: data.daily.map((day) => day?.[field] ?? null) };
}

function Figures({ values }) {
  const figures = [
    ["Tokens évités", compact(values.tokens_avoided)],
    [
      "Coût évité",
      money(values.cost_avoided_usd),
      "estimation, tarif API",
      values.unpriced > 0 && "sans " + plural(values.unpriced, "résultat") + " au prix inconnu",
    ],
    ["Résultats mis de côté", number(values.buffered, 0)],
    ["Relectures", number(values.queries, 0), "fois où le modèle a relu le reste"],
  ];
  return h(
    "div",
    { className: "omr-figures omr-v2-figures" },
    figures.map(([label, value, ...notes]) =>
      h(
        "div",
        { key: label, className: "omr-figure" },
        h("span", null, label),
        h("strong", { className: value === "non mesuré" ? "omr-unmeasured" : "" }, value),
        h(
          "div",
          null,
          notes.map((note) => note && h("small", { key: note }, note)),
        ),
      ),
    ),
  );
}

function Projects({ data, chosen, onPick }) {
  const columns = ["Projet", "Tokens évités", "Coût évité", "Mis de côté", "Relectures"];
  const cells = (f) =>
    [
      number(f.tokens_avoided, 0),
      money(f.cost_avoided_usd),
      number(f.buffered, 0),
      number(f.queries, 0),
    ].map((value, i) => h("td", { key: i, "data-label": columns[i + 1] }, value));
  return h(
    "section",
    { className: "omr-v2-projects" },
    h(
      "table",
      null,
      h("caption", { className: "omr-sr-only" }, "Gains par projet"),
      h(
        "thead",
        null,
        h(
          "tr",
          null,
          columns.map((c) => h("th", { key: c, scope: "col" }, c)),
        ),
      ),
      h(
        "tbody",
        null,
        data.projects.map((p, rank) => {
          const key = projectKey(p),
            on = chosen === key;
          return h(
            "tr",
            {
              key,
              className: "omr-v2-row" + (on ? " omr-v2-chosen" : ""),
              onClick: () => onPick(on ? null : key),
            },
            h(
              "th",
              { scope: "row" },
              h(
                "button",
                { type: "button", className: "omr-v2-name", "aria-pressed": on },
                h("i", { className: swatch(rank), "aria-hidden": true }),
                h("span", null, projectName(p)),
              ),
            ),
            cells(p.total),
          );
        }),
        h(
          "tr",
          { className: "omr-v2-total" },
          h("th", { scope: "row" }, "Total"),
          cells(data.total),
        ),
      ),
    ),
  );
}

function Loading() {
  const bar = (className, key) => h("i", { key, className });
  return h(
    "div",
    { className: "omr-v2-loading", role: "status", "aria-label": "Chargement" },
    h(
      "div",
      { className: "omr-figures omr-v2-figures" },
      [0, 1, 2, 3].map((n) => bar("omr-v2-tile", n)),
    ),
    bar("omr-v2-ghost-chart"),
    h(
      "div",
      { className: "omr-v2-ghost-table" },
      [0, 1, 2, 3, 4].map((n) => bar("omr-v2-ghost-row", n)),
    ),
  );
}

function RangeForm({ start, end, today, onRange, onUndo }) {
  const [from, setFrom] = useState(start || ""),
    [to, setTo] = useState(end || "");
  useEffect(() => {
    setFrom(start || "");
    setTo(end || "");
  }, [start, end]);
  const last = isDay(from) && shiftDay(from, 365) < today ? shiftDay(from, 365) : today;
  const field = (label, value, set, bounds) =>
    h(
      "label",
      null,
      label,
      h("input", {
        type: "date",
        required: true,
        value,
        ...bounds,
        onChange: (e) => set(e.target.value),
      }),
    );
  return h(
    "form",
    {
      className: "omr-v2-range",
      onSubmit: (e) => {
        e.preventDefault();
        if (isDay(from) && isDay(to) && from <= to) onRange(from, to);
      },
    },
    field("Du", from, setFrom, {
      max: to || today,
      min: isDay(to) ? shiftDay(to, -365) : undefined,
    }),
    field("au", to, setTo, { min: from || undefined, max: last }),
    h("button", { type: "submit" }, "Appliquer"),
    onUndo && h("button", { type: "button", onClick: onUndo }, "Annuler"),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: the register() wrapper that scripts/build.py adds uses it
function Page() {
  const [view, setView] = useState(readPage);
  const [loaded, setLoaded] = useState(null);
  const [failure, setFailure] = useState(null);
  const [enabled, setEnabled] = useState(null);
  const [saveError, setSaveError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [tick, setTick] = useState(0);
  // Bumped when a save starts and ends (odd while saving): the switch of a read that overlaps one is stale.
  const writes = useRef(0);
  const names = useRef({});
  const query = view.start ? "start=" + view.start + "&end=" + view.end : "days=" + view.days;
  const go = (patch, replace) => {
    const next = { ...view, ...patch };
    writePage(next, replace);
    setView(next);
  };
  useEffect(() => {
    const restore = () => {
      if (!desktop || location.hash.startsWith("#/omr-v2")) setView(readPage());
    };
    addEventListener("popstate", restore);
    addEventListener("hashchange", restore);
    const timer = setInterval(() => {
      if (!document.hidden) setTick((x) => x + 1);
    }, 60000);
    return () => {
      removeEventListener("popstate", restore);
      removeEventListener("hashchange", restore);
      clearInterval(timer);
    };
  }, []);
  useEffect(() => {
    let live = true;
    const seen = writes.current;
    setFailure((f) => (f && f.query === query ? f : null));
    api("buffer?" + query).then(
      (data) => {
        if (!live) return;
        data.projects.forEach((p) => {
          names.current[projectKey(p)] = projectName(p);
        });
        setLoaded({ query, data });
        setFailure(null);
        if (seen === writes.current && seen % 2 === 0) setEnabled(data.enabled);
      },
      (error) => {
        if (!live) return;
        // A range from the address that the server refuses (it ends after its own today) is not kept.
        if (statusOf(error) === 422 && view.start)
          go({ days: 7, start: null, end: null, before: null }, true);
        else setFailure({ query, error });
      },
    );
    return () => {
      live = false;
    };
  }, [query, tick]);
  const toggle = async (next) => {
    writes.current++;
    setSaving(true);
    setSaveError(null);
    setEnabled(next);
    try {
      setEnabled((await post("buffer", { enabled: next })).enabled);
    } catch (e) {
      setEnabled(!next);
      setSaveError(e);
    } finally {
      writes.current++;
      setSaving(false);
    }
  };

  const data = loaded?.query === query ? loaded.data : null;
  const error = failure?.query === query ? failure.error : null;
  const today = loaded?.data.today || localDay();
  const chosen = view.project,
    metric = view.metric || "tokens";
  const range = (start, end) => {
    if (start !== view.start || end !== view.end)
      go({
        start,
        end,
        before: { days: view.days, start: view.start, end: view.end, before: view.before },
      });
  };
  const chart = data && chartData(data, chosen, metrics[metric].field);
  const unpriced =
    metric === "cost" &&
    data &&
    chartData(data, chosen, "tokens_avoided").values.some((v) => v != null);

  return h(
    "main",
    { className: "omr-root omr-v2" },
    h(
      "header",
      { className: "omr-header omr-v2-header" },
      h("h1", null, "OMR"),
      h(
        "label",
        null,
        "sur",
        h(
          "select",
          {
            value: view.start ? "custom" : String(view.days),
            onChange: (e) =>
              go({ days: Number(e.target.value), start: null, end: null, before: null }),
          },
          view.start && h("option", { value: "custom", disabled: true }, "Personnalisée"),
          periodDays.map(([days, label]) => h("option", { key: days, value: String(days) }, label)),
        ),
      ),
      h(RangeForm, {
        start: view.start,
        end: view.end,
        today,
        onRange: range,
        onUndo: view.before && (() => go(view.before)),
      }),
      enabled != null
        ? h(SetSwitch, {
            checked: enabled,
            disabled: saving,
            onChange: toggle,
            label: h(
              "span",
              null,
              h("span", { "aria-hidden": true }, "Mise de côté"),
              h("span", { className: "omr-sr-only" }, "Mettre de côté les gros résultats d’outils"),
            ),
          })
        : null,
    ),
    enabled != null &&
      h(
        "p",
        { className: "omr-muted" },
        enabled
          ? "Un gros résultat entre résumé dans la discussion. Le reste est gardé et le modèle peut le relire."
          : "Chaque résultat d’outil entre en entier dans la discussion.",
      ),
    saveError && h("p", { className: "omr-set-error", role: "alert" }, messageOf(saveError)),
    error &&
      h(
        "div",
        { className: "omr-notice", role: "alert" },
        h(
          "span",
          null,
          statusOf(error) === 404
            ? "Cette page s’affichera au prochain redémarrage de Hermes."
            : "Impossible de lire les données.",
        ),
        h(
          "button",
          {
            type: "button",
            onClick: () => {
              setFailure(null);
              setTick((x) => x + 1);
            },
          },
          "Réessayer",
        ),
      ),
    chosen &&
      h(
        "div",
        { className: "omr-v2-chip" },
        h(
          "span",
          null,
          "Projet : ",
          h("b", null, chosen === "none" ? "Sans projet" : names.current[chosen] || "inconnu"),
        ),
        h("button", { type: "button", onClick: () => go({ project: null }) }, "Tous les projets"),
      ),
    !data
      ? !error && h(Loading)
      : h(
          SDK.React.Fragment,
          null,
          h(Figures, {
            values: chosen
              ? data.projects.find((p) => projectKey(p) === chosen)?.total || {}
              : data.total,
          }),
          h(Chart, {
            key: query,
            dates: data.dates,
            ...chart,
            today: data.today,
            metric,
            empty: unpriced ? "Prix inconnu sur cette période" : "Aucune mesure sur cette période",
            onMetric: (key) => {
              if (key !== metric) go({ metric: key === "cost" ? "cost" : null });
            },
            onRange: range,
          }),
          data.projects.length > 0 &&
            h(Projects, { data, chosen, onPick: (project) => go({ project }) }),
          h(
            "details",
            { className: "omr-calculation omr-v2-calculation" },
            h("summary", null, "Comment c’est calculé"),
            h(
              "p",
              null,
              "Un résultat est mis de côté au-dessus de 2\u00a0500 caractères, 8\u00a0000 pour une lecture de fichier.",
            ),
            h(
              "p",
              null,
              "Tokens évités : la taille retirée de la discussion, moins ce que le modèle a relu, à 4 caractères par token.",
            ),
            h(
              "p",
              null,
              "Coût évité : ces tokens écrits une fois en cache, au tarif API public du modèle de la discussion. Un abonnement n’est pas facturé au token.",
            ),
            h(
              "p",
              null,
              "L’estimation ne compte ni les relectures du cache aux messages suivants, qui augmentent le gain, ni les appels en plus dus aux relectures, qui le réduisent.",
            ),
            h(
              "p",
              null,
              "Concerne tes discussions. Les cartes Kanban, les tâches planifiées et les agents délégués reçoivent les résultats en entier.",
            ),
            h(
              "p",
              null,
              "Les jours sont comptés à l’heure du serveur Hermes. Un jour sans mesure est hachuré.",
            ),
            h(
              "p",
              null,
              "Un projet est celui de la discussion ; « Sans projet » regroupe les autres.",
            ),
            data.since && h("p", null, "Mesuré depuis le " + shortDate(data.since) + "."),
          ),
        ),
  );
}
