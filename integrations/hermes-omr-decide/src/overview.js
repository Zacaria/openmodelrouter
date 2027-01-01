// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
const plural = (n, word) => number(n, 0) + " " + word + (Math.abs(n) >= 2 ? "s" : "");

function Bar({ share }) {
  return h(
    "span",
    { className: "omr-progress" },
    h("i", { style: { width: Math.max(0, Math.min(1, share || 0)) * 100 + "%" } }),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function ModelList({ items, total, go, selected }) {
  return h(
    "section",
    { className: "omr-box omr-models" },
    h("h2", null, "Modèles choisis"),
    !items.length && h("p", { className: "omr-muted" }, "Aucun modèle sur cette période."),
    items.length > 0 &&
      h(
        "div",
        { className: "omr-model omr-model-head", "aria-hidden": true },
        ["Modèle", "", "Demandes", "Coût", "Prix d’Opus", "Cache"].map((x, i) =>
          h("span", { key: i }, x),
        ),
      ),
    items.map((item) => {
      const refused = item.model == null;
      const cell = (label, value) => h("span", { "data-label": label }, value);
      const content = [
        h(
          "span",
          { key: "name", className: "omr-model-name" },
          h("b", null, modelName(item.model)),
          h("small", null, sourceNames[item.source]),
        ),
        h(Bar, { key: "bar", share: item.requests / (total || 1) }),
        h(
          "span",
          { key: "n" },
          number(item.requests, 0),
          h("small", null, " " + percent(item.requests / (total || 1))),
        ),
        !refused &&
          h(
            SDK.React.Fragment,
            { key: "cost" },
            item.cost_usd == null
              ? h("span", { className: "omr-cost-missing" }, "coût non mesuré")
              : h(
                  SDK.React.Fragment,
                  null,
                  cell("Coût", money(item.cost_usd)),
                  cell("Prix d’Opus", money(item.reference_usd)),
                  cell("Cache", percent(item.cache_ratio)),
                ),
          ),
      ];
      const key = item.source + item.model;
      if (refused) return h("div", { key, className: "omr-model" }, content);
      return h(
        "button",
        {
          key,
          className: "omr-model omr-row",
          "aria-pressed": selected === item.model,
          onClick: () => go({ model: selected === item.model ? null : item.model }),
        },
        content,
      );
    }),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function ShareList({ title, items, total, label, filter, selected, go }) {
  return h(
    "section",
    { className: "omr-box" },
    h("h2", null, title),
    !items.length && h("p", { className: "omr-muted" }, "Rien sur cette période."),
    items.map((item, i) => {
      const content = [
        h("b", { key: "label" }, label(item)),
        h(
          "span",
          { key: "n" },
          number(item.requests, 0),
          h("small", null, " " + percent(item.requests / (total || 1))),
        ),
        h(Bar, { key: "bar", share: item.requests / (total || 1) }),
      ];
      if (!filter) return h("div", { key: i, className: "omr-share" }, content);
      const [name, value] = filter(item);
      return h(
        "button",
        {
          key: i,
          className: "omr-share omr-row",
          "aria-pressed": selected === value,
          onClick: () => go({ [name]: selected === value ? null : value }),
        },
        content,
      );
    }),
  );
}

const serviceStates = {
  active: "actif",
  inactive: "arrêté",
  failed: "en échec",
  activating: "démarrage",
};
// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function ServiceList({ services }) {
  const list = services?.services || [];
  return h(
    "section",
    { className: "omr-box" },
    h("h2", null, "Services"),
    !list.length && h("p", { className: "omr-muted" }, "Aucun service trouvé."),
    list.map((service) => {
      const healthy =
        service.responding !== false && service.state !== "failed" && service.state !== "inactive";
      return h(
        "div",
        { className: "omr-service", key: service.unit },
        h("span", { className: "omr-dot" + (healthy ? "" : " omr-dot-off"), "aria-hidden": true }),
        h(
          "span",
          null,
          h("b", null, service.label),
          h(
            "small",
            null,
            (serviceStates[service.state] || "état inconnu") +
              (service.since ? " depuis " + date(service.since) : ""),
          ),
        ),
        service.responding != null &&
          h("span", null, service.responding ? "répond" : h("b", null, "ne répond pas")),
      );
    }),
  );
}

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Calculation({ overview }) {
  const since = overview.sources?.chat?.cost_since;
  return h(
    "details",
    { className: "omr-box omr-calculation" },
    h("summary", null, "Comment c’est calculé"),
    h(
      "p",
      null,
      "Une demande est un appel reçu par OMR. Pour un choix de modèle, OMR évalue la difficulté ; une suite d’outil garde le modèle déjà choisi.",
    ),
    h(
      "p",
      null,
      "Le coût est un équivalent API, au tarif public du jour. Un abonnement n’est pas facturé au token.",
    ),
    h("p", null, "L’écart face à Opus compare ce coût aux mêmes tokens au prix d’Opus 5.6."),
    h(
      "p",
      null,
      "Un repli est un message de chat pour lequel OMR ou le modèle choisi n’a pas répondu : Claude a répondu à la place.",
    ),
    h(
      "p",
      null,
      since
        ? "Les tokens des chats sont mesurés depuis le " + shortDate(since) + "."
        : "Les tokens des chats ne sont pas encore mesurés.",
    ),
  );
}
