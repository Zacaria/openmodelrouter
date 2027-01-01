// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Filters({ a, go, data }) {
  const [expanded, setExpanded] = useState(false);
  const opts = data?.options || {};
  const defs = [
    ["source", "Source", opts.sources, sourceNames],
    ["model", "Modèle", opts.models, {}],
    ["effort", "Effort", opts.efforts, { ...effortNames, unset: effortName(null, a.source) }],
    ["mode", "Mode", opts.modes, modes],
    ["status", "Statut", opts.statuses, statuses],
  ];
  return h(
    "div",
    { className: "omr-filter-container" },
    h(
      "button",
      {
        className: "omr-filter-toggle",
        "aria-expanded": expanded,
        onClick: () => setExpanded(!expanded),
      },
      "Filtrer",
    ),
    h(
      "div",
      { className: "omr-filters" + (expanded ? " omr-filters-open" : "") },
      ...defs.map(([key, label, values, names]) =>
        h(
          "label",
          { key },
          label,
          h(
            "select",
            { value: a[key] || "", onChange: (e) => go({ [key]: e.target.value || null }) },
            h("option", { value: "" }, "Tous"),
            ...[...new Set([...(values || []), a[key]].filter(Boolean))].map((x) =>
              h("option", { value: x, key: x }, names[x] || x),
            ),
          ),
        ),
      ),
    ),
    h(
      "div",
      { className: "omr-chips" },
      ...defs
        .filter(([key]) => a[key])
        .map(([key, label, , names]) =>
          h(
            "button",
            { key, onClick: () => go({ [key]: null }), "aria-label": "Retirer " + label },
            label + " : " + (names[a[key]] || a[key]) + " ×",
          ),
        ),
      defs.some(([key]) => a[key]) &&
        h(
          "button",
          { onClick: () => go(Object.fromEntries(defs.map(([k]) => [k, null]))) },
          "Tout effacer",
        ),
    ),
  );
}
// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Rows({ rows }) {
  const [expanded, setExpanded] = useState(null);
  if (!rows?.length)
    return h("p", { className: "omr-muted" }, "Aucune décision pour cette période.");
  const unmeasured = "Mesuré par appel dans la vue d’ensemble.";
  return h(
    "table",
    { className: "omr-table" },
    h(
      "thead",
      null,
      h(
        "tr",
        null,
        ...["Heure", "Modèle · effort", "Pourquoi", "Décision", "Tokens", "Coût", "Statut", ""].map(
          (x, i) => h("th", { key: i }, x),
        ),
      ),
    ),
    h(
      "tbody",
      null,
      ...rows.flatMap((r, i) => {
        const open = expanded === (r.id || i);
        const count =
          r.tokens &&
          ["input", "output", "cache_read", "cache_write"].reduce(
            (n, k) => n + (r.tokens[k] || 0),
            0,
          );
        const cells = [
          ["Heure", date(r.at)],
          [
            "Modèle · effort",
            h(
              SDK.React.Fragment,
              null,
              modelName(r.model),
              " · ",
              effortName(r.effort, r.source),
              h("small", null, sourceNames[r.source] || "non mesuré"),
            ),
          ],
          [
            "Pourquoi",
            h(
              SDK.React.Fragment,
              null,
              r.reason == null && r.error ? errorName(r.error) : reason(r.reason),
              r.scored !== false &&
                r.score != null &&
                h("small", null, "Difficulté : " + number(r.score)),
            ),
          ],
          [
            "Décision",
            r.scored === false && r.decision_ms === 0
              ? h("span", { className: "omr-muted" }, "choix gardé")
              : duration(r.decision_ms),
          ],
          [
            "Tokens",
            h(
              "span",
              { title: r.source === "chat" ? unmeasured : undefined },
              count == null ? "non mesuré" : compact(count),
            ),
          ],
          [
            "Coût",
            h("span", { title: r.source === "chat" ? unmeasured : undefined }, money(r.cost_usd)),
          ],
          ["Statut", statuses[r.status] || "non mesuré"],
        ];
        const row = h(
          "tr",
          { key: "row-" + i, className: r.status === "error" ? "omr-decision-error" : "" },
          ...cells.map(([label, value]) => h("td", { key: label, "data-label": label }, value)),
          h(
            "td",
            { "data-label": "Détails" },
            h(
              "button",
              {
                className: "omr-chevron",
                "aria-label":
                  "Détails de la décision de " +
                  new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" }).format(
                    new Date(r.at),
                  ),
                "aria-expanded": open,
                onClick: () => setExpanded(open ? null : r.id || i),
              },
              h("span", { "aria-hidden": true }, "›"),
            ),
          ),
        );
        if (!open) return [row];
        return [
          row,
          h(
            "tr",
            { key: "detail-" + i, className: "omr-detail" },
            h(
              "td",
              { colSpan: 8 },
              h(
                "p",
                null,
                "Durée totale : " +
                  duration(r.elapsed_ms) +
                  (r.reference_usd == null ? "" : " · au prix d’Opus : " + money(r.reference_usd)) +
                  (r.mode ? " · mode " + (modes[r.mode] || r.mode) : "") +
                  (r.error ? " · " + errorName(r.error) : ""),
              ),
              h(
                "p",
                null,
                r.tokens
                  ? "Tokens : " +
                      [
                        ["entrée", "input"],
                        ["lus en cache", "cache_read"],
                        ["écrits en cache", "cache_write"],
                        ["sortie", "output"],
                      ]
                        .map(([label, k]) => label + " " + number(r.tokens[k], 0))
                        .join(" · ")
                  : r.source === "chat"
                    ? "Tokens et coût : mesurés par appel, dans la vue d’ensemble."
                    : "Tokens : non mesuré",
              ),
            ),
          ),
        ];
      }),
    ),
  );
}
