const scopes = {
  chatEnabled: {
    name: "Choix du modèle des chats",
    on: "Les chats ouverts sur Opus : application, web, terminal et messageries. Éteint, chacun garde son modèle.",
    off: "Les cartes Kanban, les tâches planifiées, les agents délégués et les chats ouverts sur un autre modèle.",
    when: "Dès le clic, au prochain message de chaque chat.",
  },
  chatPreference: {
    name: "Préférence de routage",
    on: "Les deux seuils des chats ouverts sur Opus. Éco les monte, Qualité les baisse.",
    off: "Les modes Éco, Équilibré et Qualité des modèles OMR, les cartes Kanban, les tâches planifiées et les agents délégués.",
    when: "Après « Enregistrer », au prochain message. La réponse en cours garde son modèle.",
  },
  chatLevels: {
    name: "Modèle et effort des chats",
    on: "Le modèle et l’effort de réflexion des réponses, dans les chats ouverts sur Opus. « Celui du chat » laisse l’effort choisi dans le chat.",
    off: "Les modèles OMR, les cartes Kanban, les tâches planifiées et les agents délégués.",
    when: "Après « Enregistrer », au prochain message. La réponse en cours garde son modèle.",
  },
  chatLevelsGrid: {
    name: "Modèle et effort des chats",
    on: "Le modèle, le fournisseur et l’effort des réponses, dans les chats ouverts sur Opus. « Celui du chat » laisse l’effort choisi dans le chat.",
    off: "Les modèles OMR, les cartes Kanban, les tâches planifiées et les agents délégués.",
    when: "Dès que la grille change dans Routage, au prochain message. La réponse en cours garde son modèle.",
  },
  chatThresholds: {
    name: "Seuils des chats",
    on: "Le niveau Facile, Moyen ou Difficile donné à chaque message, dans les chats ouverts sur Opus.",
    off: "Les seuils des modèles OMR, les cartes Kanban, les tâches planifiées et les agents délégués.",
    when: "Après « Enregistrer », au prochain message. La réponse en cours garde son modèle.",
  },
  engineLevels: {
    name: "Modèles OMR par niveau",
    on: "Toutes les demandes omr/… : chats, tâches, agents délégués et cartes Kanban, y compris celles que le routage des cartes envoie en omr/economy. Facile sert en Éco, Moyen en Éco et Équilibré, Difficile dans les trois modes.",
    off: "Les chats ouverts sur Claude et l’application OMR Desktop, qui a ses propres réglages.",
    when: "Après « Enregistrer », dès qu’aucune demande omr/… n’a tourné depuis une minute. « Appliquer maintenant » n’attend pas et coupe les réponses en cours.",
  },
  engineThresholds: {
    name: "Seuils des modèles OMR",
    on: "Le niveau de chaque nouvelle demande omr/…, cartes Kanban comprises. Le premier seuil compte en Éco, le second en Éco et Équilibré.",
    off: "Le mode Qualité, toujours sur Difficile, les suites d’outil, qui gardent leur modèle, et les chats ouverts sur Claude.",
    when: "Après « Enregistrer », dès qu’aucune demande omr/… n’a tourné depuis une minute. « Appliquer maintenant » n’attend pas et coupe les réponses en cours.",
  },
  engineEffort: {
    name: "Effort des modèles OMR",
    on: "L’effort de réflexion des demandes omr/…, dans les trois modes, cartes Kanban comprises.",
    off: "Le choix du modèle et l’effort des chats ouverts sur Opus.",
    when: "Après « Enregistrer », dès qu’aucune demande omr/… n’a tourné depuis une minute. « Appliquer maintenant » n’attend pas et coupe les réponses en cours.",
  },
  picker: {
    name: "Mode par défaut",
    on: "Le mode affiché en premier quand vous choisissez OMR dans Hermes, et celui utilisé si aucun mode n’est précisé.",
    off: "Les chats déjà ouverts, les cartes Kanban et les tâches qui indiquent leur mode.",
    when: "Après « Enregistrer », au prochain choix de modèle. Rien ne redémarre.",
  },
  providers: {
    name: "Fournisseurs",
    on: "Les chats ouverts sur Opus chez l’un de ces fournisseurs. OMR ne change le modèle que pour eux.",
    off: "Les chats passant par un autre fournisseur, qui gardent leur modèle, et les modèles OMR.",
    when: "Après « Enregistrer », au prochain appel du modèle. Rien ne redémarre.",
  },
  log: {
    name: "Journal",
    on: "Une ligne dans le journal de Hermes quand le modèle ou l’effort change dans un chat, sans le texte des messages.",
    off: "Le choix du modèle, les chiffres et décisions de cette page, et les avertissements en cas d’échec.",
    when: "Après « Enregistrer », au prochain changement de modèle.",
  },
};

// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Scope({ id, children }) {
  const data = scopes[id],
    tooltipId = useId(),
    root = useRef(null),
    tip = useRef(null);
  const timer = useRef(null),
    pointerFocus = useRef(false),
    pinned = useRef(false);
  const [open, setOpen] = useState(false),
    [above, setAbove] = useState(false);
  const close = () => {
    clearTimeout(timer.current);
    pinned.current = false;
    setOpen(false);
  };
  const show = () => {
    clearTimeout(timer.current);
    window.dispatchEvent(new CustomEvent("omr-scope-open", { detail: tooltipId }));
    setOpen(true);
  };
  useEffect(() => {
    const other = (e) => {
      if (e.detail !== tooltipId) close();
    };
    const outside = (e) => {
      if (!root.current?.contains(e.target)) close();
    };
    const onEscape = (e) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", onEscape);
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("omr-scope-open", other);
    return () => {
      clearTimeout(timer.current);
      document.removeEventListener("keydown", onEscape);
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("omr-scope-open", other);
    };
  }, [tooltipId]);
  SDK.React.useLayoutEffect(() => {
    if (!open || !root.current || !tip.current) return;
    const r = root.current.getBoundingClientRect(),
      height = tip.current.offsetHeight;
    setAbove(window.innerHeight - r.bottom < height && r.top > window.innerHeight - r.bottom);
  }, [open]);
  return h(
    "div",
    {
      className: "omr-scope",
      ref: root,
      onPointerEnter: (e) => {
        if (e.pointerType === "mouse") {
          clearTimeout(timer.current);
        }
      },
      onPointerLeave: (e) => {
        if (e.pointerType === "mouse" && !pinned.current)
          timer.current = setTimeout(() => setOpen(false), 150);
      },
    },
    children,
    h(
      "button",
      {
        type: "button",
        className: "omr-scope-button",
        "aria-label": "Périmètre : " + data.name,
        "aria-describedby": tooltipId,
        "aria-expanded": open,
        onPointerEnter: (e) => {
          if (e.pointerType === "mouse") show();
        },
        onPointerDown: () => {
          pointerFocus.current = true;
        },
        onFocus: () => {
          if (!pointerFocus.current) show();
        },
        onBlur: () => {
          pointerFocus.current = false;
          close();
        },
        onClick: () => {
          pointerFocus.current = false;
          if (pinned.current) close();
          else {
            pinned.current = true;
            show();
          }
        },
        onKeyDown: (e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            close();
          }
        },
      },
      h("span", { "aria-hidden": true }, "i"),
    ),
    h(
      "div",
      {
        id: tooltipId,
        role: "tooltip",
        ref: tip,
        hidden: !open,
        className: "omr-scope-tooltip" + (above ? " omr-scope-above" : ""),
      },
      h(
        "dl",
        null,
        ...[
          ["Agit sur", data.on],
          ["N’agit pas sur", data.off],
          ["Prend effet", data.when],
        ].map(([label, text]) =>
          h("div", { key: label }, h("dt", null, label), h("dd", null, text)),
        ),
      ),
    ),
  );
}
