const SetNames = ["Facile", "Moyen", "Difficile"];
const SetEfforts = {
  "": "Celui du chat",
  none: "Aucun",
  low: "Faible",
  medium: "Moyen",
  high: "Élevé",
  xhigh: "Très élevé",
  max: "Maximal",
};
const SetClone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
const SetEqual = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const SetName = (count, i) => (count === 3 ? SetNames[i] : "Niveau " + (i + 1));
const SetBounds = (t, i) => [i ? t[i - 1] + 0.01 : 0, i < t.length - 1 ? t[i + 1] - 0.01 : 1];
const SetIndex = (score, t) => {
  const i = t.findIndex((x) => score < x);
  return i < 0 ? t.length : i;
};

const SetSubtitles = {
  chat: "Pour les chats ouverts sur Opus.",
  engine:
    "Pour les demandes omr/… : cartes Kanban envoyées en omr/economy et chats où un modèle OMR est choisi.",
};
function SetSubtitle({ name, levels }) {
  const models = [...new Set(levels.map((level) => level.model))];
  const list = new Intl.ListFormat("fr", { type: "conjunction" }).format(models);
  return h(
    "p",
    { className: "omr-set-subtitle" },
    SetSubtitles[name] +
      (models.length > 1 ? " OMR y choisit entre " + list + "." : " OMR y utilise " + list + "."),
  );
}

function SetGridNote({ levels }) {
  const others = [...new Set(levels.filter((level) => level.switches).map((level) => level.model))];
  const list = new Intl.ListFormat("fr", { type: "conjunction" }).format(others);
  return h(
    SDK.React.Fragment,
    null,
    h("p", null, "Ces modèles se règlent dans Routage › Réglages."),
    others.length > 0 &&
      h(
        "p",
        { className: "omr-set-muted" },
        "Les réponses de " +
          list +
          " s’affichent d’un bloc, à la fin. " +
          (others.length > 1 ? "Si l’un d’eux" : "Si ce modèle") +
          " ne répond pas, Claude prend le relais.",
      ),
  );
}
function SetRead({ label, value }) {
  return h(
    "div",
    { className: "omr-set-read" },
    h("span", { className: "omr-set-muted" }, label),
    h("span", null, value),
  );
}

function SetSwitch({ label, checked, onChange, disabled }) {
  return h(
    "button",
    {
      type: "button",
      role: "switch",
      "aria-checked": !!checked,
      disabled,
      onClick: () => onChange(!checked),
      className: "omr-set-switch",
    },
    h("span", { "aria-hidden": true, className: "omr-set-track" }, h("span")),
    label,
  );
}
function SetNumber({ value, bounds, label, onCommit, onInvalid }) {
  const [text, setText] = useState(String(value).replace(".", ","));
  const [error, setError] = useState(false);
  useEffect(() => {
    setText(String(value).replace(".", ","));
    setError(false);
    onInvalid(false);
  }, [value]);
  const commit = () => {
    const s = text.trim().replace(",", ".");
    const n = Number(s);
    if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(s) || n < bounds[0] - 1e-9 || n > bounds[1] + 1e-9) {
      setError(true);
      onInvalid(true);
      return;
    }
    setError(false);
    onInvalid(false);
    setText(String(n).replace(".", ","));
    onCommit(n);
  };
  return h(
    "label",
    { className: "omr-set-number" },
    label,
    h("input", {
      type: "text",
      inputMode: "decimal",
      role: "spinbutton",
      "aria-valuemin": bounds[0],
      "aria-valuemax": bounds[1],
      "aria-valuenow": value,
      "aria-invalid": error,
      value: text,
      onChange: (e) => {
        setText(e.target.value);
        setError(true);
        onInvalid(true);
      },
      onBlur: commit,
      onKeyDown: (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          commit();
        }
      },
    }),
    error &&
      h(
        "span",
        { className: "omr-set-error" },
        "Saisissez un seuil valide entre " +
          number(bounds[0], 3) +
          " et " +
          number(bounds[1], 3) +
          ".",
      ),
  );
}
function SetEditor({ section, values, onChange, onInvalid, scope }) {
  const chart = useRef(null);
  const thresholds = values.thresholds;
  const scores = section.scores || [];
  const bins = Array.from(
    { length: 20 },
    (_, i) => scores.filter((x) => x >= i / 20 && (i === 19 ? x <= 1 : x < (i + 1) / 20)).length,
  );
  const max = Math.max(1, ...bins);
  const update = (i, n) => {
    const [lo, hi] = SetBounds(thresholds, i);
    const next = thresholds.slice();
    next[i] = Math.round(Math.max(lo, Math.min(hi, n)) * 1000) / 1000;
    onChange({ ...values, thresholds: next });
  };
  return h(
    "div",
    { className: "omr-set-editor" },
    h(Scope, { id: scope }, h("h3", null, "Seuils de difficulté")),
    h(
      "div",
      { className: "omr-set-chart-wrap" },
      h(
        "div",
        { className: "omr-set-chart", ref: chart },
        ...bins.map((count, i) => {
          // A bin crossed by a threshold shows both levels.
          const cuts = [
            i / 20,
            ...thresholds.filter((x) => x > i / 20 && x < (i + 1) / 20),
            (i + 1) / 20,
          ];
          return h(
            "div",
            { key: i, className: "omr-set-bin", style: { height: (count / max) * 100 + "%" } },
            ...cuts.slice(1).map((end, j) =>
              h("span", {
                key: j,
                className: "omr-set-color-" + (SetIndex((cuts[j] + end) / 2, thresholds) % 3),
                style: { flexGrow: (end - cuts[j]) * 1000 },
              }),
            ),
          );
        }),
        ...thresholds.map((value, i) => {
          const [lo, hi] = SetBounds(thresholds, i);
          const label =
            "Seuil " +
            SetName(values.levels.length, i) +
            " / " +
            SetName(values.levels.length, i + 1);
          const pointer = (e) => {
            const r = chart.current.getBoundingClientRect();
            update(i, (e.clientX - r.left) / r.width);
          };
          return h(
            "div",
            {
              key: i,
              role: "slider",
              tabIndex: 0,
              "aria-label": label,
              "aria-valuemin": lo,
              "aria-valuemax": hi,
              "aria-valuenow": value,
              "aria-valuetext": number(value, 3),
              className: "omr-set-handle",
              style: { left: value * 100 + "%" },
              onPointerDown: (e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                pointer(e);
              },
              onPointerMove: (e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId)) pointer(e);
              },
              onKeyDown: (e) => {
                const steps = {
                  ArrowLeft: -0.01,
                  ArrowDown: -0.01,
                  ArrowRight: 0.01,
                  ArrowUp: 0.01,
                  PageDown: -0.05,
                  PageUp: 0.05,
                };
                if (e.key in steps) {
                  e.preventDefault();
                  update(i, value + steps[e.key]);
                } else if (e.key === "Home" || e.key === "End") {
                  e.preventDefault();
                  update(i, e.key === "Home" ? lo : hi);
                }
              },
            },
            h("span", { "aria-hidden": true }),
          );
        }),
      ),
      h("div", { className: "omr-set-axis" }, h("span", null, "0"), h("span", null, "1")),
    ),
    h(
      "div",
      { className: "omr-set-inputs" },
      ...thresholds.map((value, i) =>
        h(SetNumber, {
          key: i,
          value,
          bounds: SetBounds(thresholds, i),
          label:
            "Seuil " +
            SetName(values.levels.length, i) +
            " / " +
            SetName(values.levels.length, i + 1),
          onCommit: (n) => update(i, n),
          onInvalid: (v) => onInvalid(i, v),
        }),
      ),
    ),
    h(
      "p",
      { className: "omr-set-muted" },
      scores.length
        ? "Sur les " + number(scores.length, 0) + " dernières décisions (30 jours)"
        : "Aucune décision passée à comparer",
    ),
  );
}
function SetLevels({ section, values, chat, grid, onChange }) {
  const scores = section.scores || [];
  const saved = section.values.thresholds;
  return h(
    "div",
    { className: "omr-set-levels" },
    ...values.levels.map((level, i) => {
      const count = scores.filter((x) => SetIndex(x, values.thresholds) === i).length;
      const share = scores.length ? Math.round((count * 100) / scores.length) : null;
      const savedShare = scores.length
        ? Math.round((scores.filter((x) => SetIndex(x, saved) === i).length * 100) / scores.length)
        : null;
      const change = (patch) =>
        onChange({
          ...values,
          levels: values.levels.map((v, j) => (j === i ? { ...v, ...patch } : v)),
        });
      return h(
        "div",
        { className: "omr-set-level" + (chat ? "" : " omr-set-level-engine"), key: i },
        h(
          "div",
          { className: "omr-set-level-title" },
          h(
            "strong",
            null,
            h("i", { className: "omr-set-swatch omr-set-color-" + (i % 3), "aria-hidden": true }),
            SetName(values.levels.length, i),
          ),
          h(
            "span",
            { className: "omr-set-muted" },
            "de " +
              number(values.thresholds[i - 1] ?? 0, 3) +
              " à " +
              number(values.thresholds[i] ?? 1, 3),
          ),
          h(
            "span",
            { className: "omr-set-share" },
            share === null ? "non mesuré" : share + " % · " + plural(count, "décision"),
            savedShare !== share && h("small", null, "réglage actuel : " + savedShare + " %"),
          ),
        ),
        grid && h(SetRead, { label: "Modèle", value: grid[i].model }),
        grid &&
          h(SetRead, {
            label: "Effort",
            value: SetEfforts[grid[i].effort ?? ""] || grid[i].effort,
          }),
        !grid &&
          h(
            "label",
            null,
            "Modèle",
            h(
              "select",
              {
                value: level.model,
                onChange: (e) => change({ model: e.target.value }),
              },
              ...[...new Set([...(section.models || []), level.model])].map((m) =>
                h("option", { key: m, value: m }, m),
              ),
            ),
          ),
        !grid &&
          chat &&
          h(
            "label",
            null,
            "Effort",
            h(
              "select",
              {
                value: level.effort ?? "",
                onChange: (e) => change({ effort: e.target.value || null }),
              },
              ...(section.efforts || [null, "none", "low", "medium", "high", "xhigh", "max"]).map(
                (e) => h("option", { key: e ?? "", value: e ?? "" }, SetEfforts[e ?? ""] || e),
              ),
            ),
          ),
      );
    }),
  );
}
// biome-ignore lint/correctness/noUnusedVariables: used by other files of the bundle scripts/build.py concatenates
function Settings({ data, reload }) {
  const [sections, setSections] = useState({});
  const [drafts, setDrafts] = useState({});
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState({});
  const [invalid, setInvalid] = useState({});
  const [toast, setToast] = useState(null);
  const [confirm, setConfirm] = useState(false);
  const [resetKeys, setResetKeys] = useState({});
  const sectionsRef = useRef({});
  const draftsRef = useRef({});
  sectionsRef.current = sections;
  draftsRef.current = drafts;
  useEffect(() => {
    if (!data) return;
    const next = { ...draftsRef.current };
    const updated = {};
    Object.entries(data).forEach(([key, s]) => {
      const previous = sectionsRef.current[key];
      const dirty =
        previous &&
        (!SetEqual(next[key], previous.values) || Object.values(invalid[key] || {}).some(Boolean));
      if (dirty) {
        updated[key] = {
          ...s,
          values: previous.values,
          revision: previous.revision,
        };
      } else {
        updated[key] = s;
        next[key] = SetClone(s.values);
      }
    });
    setSections(updated);
    setDrafts(next);
  }, [data]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 10000);
    return () => clearTimeout(t);
  }, [toast]);
  useEffect(() => {
    if (!sections.engine?.pending) return;
    const t = setInterval(() => reload().catch(() => {}), 10000);
    return () => clearInterval(t);
  }, [sections.engine?.pending, reload]);
  const edit = (name, value) => setDrafts((old) => ({ ...old, [name]: value }));
  const reset = (name) => {
    edit(name, SetClone(sectionsRef.current[name].values));
    setInvalid((old) => ({ ...old, [name]: {} }));
    setErrors((old) => ({ ...old, [name]: null }));
    setResetKeys((old) => ({ ...old, [name]: (old[name] || 0) + 1 }));
  };
  const run = async (
    name,
    undo = false,
    values = draftsRef.current[name],
    preserve = false,
    revision = sectionsRef.current[name].revision,
  ) => {
    setBusy((old) => ({ ...old, [name]: true }));
    setErrors((old) => ({ ...old, [name]: null }));
    try {
      const result = await post(
        "settings/" + name + (undo ? "/undo" : ""),
        undo ? { revision } : { revision, values },
      );
      const next = result.settings;
      setSections((old) => ({ ...old, [name]: next }));
      setDrafts((old) => ({
        ...old,
        [name]: preserve ? { ...old[name], enabled: next.values.enabled } : SetClone(next.values),
      }));
      setToast(
        undo
          ? { message: "Réglage précédent rétabli" }
          : { message: "Réglages enregistrés", name, revision: next.revision },
      );
    } catch (error) {
      setErrors((old) => ({
        ...old,
        [name]: {
          conflict: statusOf(error) === 409,
          message: statusOf(error) === 409 ? "Les réglages ont changé ailleurs." : messageOf(error),
        },
      }));
    } finally {
      setBusy((old) => ({ ...old, [name]: false }));
    }
  };
  const apply = async () => {
    setBusy((old) => ({ ...old, engine: true }));
    try {
      await post("settings/engine/apply", {});
      setConfirm(false);
      await reload();
    } catch (e) {
      setErrors((old) => ({ ...old, engine: { message: messageOf(e) } }));
    } finally {
      setBusy((old) => ({ ...old, engine: false }));
    }
  };
  const conflictReload = async (name) => {
    try {
      const fresh = await api("settings");
      setSections((old) => ({ ...old, [name]: fresh[name] }));
      edit(name, SetClone(fresh[name].values));
      setErrors((old) => ({ ...old, [name]: null }));
      setInvalid((old) => ({ ...old, [name]: {} }));
    } catch (e) {
      setErrors((old) => ({ ...old, [name]: { message: messageOf(e) } }));
    }
  };
  const list = [
    ["chat", "Routage des chats"],
    ["engine", "Modèles OMR (Éco, Équilibré, Qualité)"],
    ["picker", "Mode par défaut dans Hermes"],
    ["plugin", "Réglages du plugin"],
  ];
  if (!data || !sections.chat) return null;
  return h(
    "div",
    { className: "omr-set" },
    toast &&
      h(
        "div",
        { className: "omr-set-toast", role: "status" },
        toast.message,
        toast.name &&
          h(
            "button",
            {
              onClick: () => run(toast.name, true, undefined, false, toast.revision),
            },
            "Annuler",
          ),
      ),
    ...list.map(([name, title]) => {
      const section = sections[name];
      const values = drafts[name];
      if (!section?.supported)
        return h(
          "section",
          { className: "omr-box omr-set-section", key: name },
          h("h2", null, title),
          h("p", null, section?.reason || "Ce réglage n’est pas disponible ici."),
        );
      if (!values) return null;
      const changed = !SetEqual(values, section.values);
      const bad = Object.values(invalid[name] || {}).some(Boolean);
      const setInvalidAt = (i, v) =>
        setInvalid((old) => ({ ...old, [name]: { ...old[name], [i]: v } }));
      const routing = name === "chat" || name === "engine";
      const grid = name === "chat" ? section.grid : null;
      const gridLevels = grid?.valid ? grid.levels : null;
      return h(
        "section",
        { className: "omr-box omr-set-section", key: name },
        name === "picker" ? h(Scope, { id: "picker" }, h("h2", null, title)) : h("h2", null, title),
        routing && h(SetSubtitle, { name, levels: gridLevels || section.values.levels }),
        name === "chat" &&
          sections.plugin?.supported &&
          h(
            "div",
            { className: "omr-set-block" },
            h(
              Scope,
              { id: "chatEnabled" },
              h(SetSwitch, {
                label: "OMR choisit le modèle de mes chats",
                checked: sections.plugin.values.enabled,
                disabled: busy.plugin,
                onChange: (enabled) =>
                  run("plugin", false, { ...sections.plugin.values, enabled }, true),
              }),
            ),
            h(
              "p",
              { className: "omr-set-muted" },
              sections.plugin.values.enabled
                ? "OMR choisit le modèle à chaque message."
                : "Chaque chat garde son modèle.",
            ),
          ),
        name === "chat" &&
          h(
            "div",
            { className: "omr-set-block" },
            h(Scope, { id: "chatPreference" }, h("h3", null, "Préférence de routage")),
            h(
              "div",
              { className: "omr-segments" },
              ...(section.presets || []).map((p) =>
                h(
                  "button",
                  {
                    key: p.id,
                    "aria-pressed": SetEqual(values.thresholds, p.thresholds),
                    onClick: () =>
                      edit(name, {
                        ...values,
                        thresholds: p.thresholds.slice(),
                      }),
                  },
                  modes[p.id] || p.id,
                ),
              ),
              !(section.presets || []).some((p) => SetEqual(values.thresholds, p.thresholds)) &&
                h("span", { className: "omr-set-custom" }, "Personnalisé"),
            ),
            h(
              "p",
              { className: "omr-set-muted" },
              {
                economy: "Plus souvent le modèle simple.",
                balanced: "Un compromis entre modèles.",
                quality: "Plus souvent le modèle avancé.",
              }[
                (section.presets || []).find((p) => SetEqual(values.thresholds, p.thresholds))?.id
              ] || "Seuils personnalisés.",
            ),
          ),
        name === "engine" &&
          h(
            "div",
            null,
            h(
              "p",
              { className: "omr-set-muted" },
              "S’applique dès qu’aucune conversation OMR ne tourne.",
            ),
            h(
              "p",
              { className: "omr-set-muted" },
              "Équilibré ne descend jamais sous Moyen et Qualité utilise toujours Difficile.",
            ),
            section.pending &&
              h(
                "div",
                { className: "omr-set-pending", role: "status" },
                h("p", null, "Enregistré. En attente de la fin des conversations OMR en cours."),
                !confirm
                  ? h(
                      "button",
                      {
                        disabled: busy.engine,
                        onClick: () => setConfirm(true),
                      },
                      "Appliquer maintenant",
                    )
                  : h(
                      "div",
                      { className: "omr-set-actions" },
                      h(
                        "button",
                        { disabled: busy.engine, onClick: apply },
                        "Couper les réponses en cours et appliquer",
                      ),
                      h("button", { onClick: () => setConfirm(false) }, "Attendre"),
                    ),
              ),
          ),
        routing &&
          h(
            SDK.React.Fragment,
            null,
            h(
              Scope,
              {
                id:
                  name === "chat" ? (gridLevels ? "chatLevelsGrid" : "chatLevels") : "engineLevels",
              },
              h("h3", null, name === "chat" ? "Modèle et effort par niveau" : "Modèle par niveau"),
            ),
            grid &&
              !grid.valid &&
              h(
                "p",
                null,
                "La grille de Routage est illisible : OMR utilise les modèles ci-dessous.",
              ),
            h(SetLevels, {
              section,
              values,
              chat: name === "chat",
              grid: gridLevels,
              onChange: (v) => edit(name, v),
            }),
            gridLevels && h(SetGridNote, { levels: gridLevels }),
            h(SetEditor, {
              scope: name === "chat" ? "chatThresholds" : "engineThresholds",
              key: resetKeys[name] || 0,
              section,
              values,
              onChange: (v) => edit(name, v),
              onInvalid: setInvalidAt,
            }),
            name === "chat" &&
              h(
                "p",
                { className: "omr-set-muted" },
                "Une réponse courte (« oui », « continue ») ne descend jamais sous le niveau du tour précédent.",
              ),
          ),
        name === "engine" &&
          h(
            "div",
            {
              className: "omr-set-fieldset",
              role: "radiogroup",
              "aria-labelledby": "omr-engine-effort",
            },
            h(
              Scope,
              { id: "engineEffort" },
              h("h3", { id: "omr-engine-effort" }, "Effort de réflexion"),
            ),
            ...[
              ["harness", "Celui demandé par l’agent"],
              ["decider", "Choisi par OMR selon la difficulté"],
            ].map(([value, label]) =>
              h(
                "label",
                { className: "omr-set-radio", key: value },
                h("input", {
                  type: "radio",
                  name: "omr-set-effort",
                  value,
                  checked: values.reasoning_effort === value,
                  onChange: () => edit(name, { ...values, reasoning_effort: value }),
                }),
                label,
              ),
            ),
          ),
        name === "picker" &&
          h(
            "fieldset",
            { className: "omr-set-fieldset" },
            h("legend", { className: "omr-sr-only" }, "Mode par défaut"),
            h(
              "div",
              { className: "omr-segments" },
              ...Object.entries(modes).map(([id, label]) =>
                h(
                  "label",
                  { className: "omr-set-segment-radio", key: id },
                  h("input", {
                    type: "radio",
                    name: "omr-set-mode",
                    value: id,
                    checked: values.default_mode === id,
                    onChange: () => edit(name, { ...values, default_mode: id }),
                  }),
                  h("span", null, label),
                ),
              ),
            ),
          ),
        name === "plugin" &&
          h(
            "div",
            { className: "omr-set-block" },
            h(Scope, { id: "providers" }, h("label", { htmlFor: "omr-providers" }, "Fournisseurs")),
            h("input", {
              id: "omr-providers",
              value: values.providers,
              onChange: (e) => edit(name, { ...values, providers: e.target.value }),
            }),
            h("span", { className: "omr-set-muted" }, "Identifiants séparés par des virgules"),
            h(
              Scope,
              { id: "log" },
              h(SetSwitch, {
                label: "Noter les changements de modèle dans le journal",
                checked: values.log_selection,
                onChange: (log_selection) => edit(name, { ...values, log_selection }),
              }),
            ),
          ),
        errors[name] &&
          h(
            "div",
            { className: "omr-set-error", role: "alert" },
            errors[name].message,
            errors[name].conflict &&
              h("button", { onClick: () => conflictReload(name) }, "Recharger"),
          ),
        h(
          "div",
          { className: "omr-set-actions" },
          h(
            "button",
            {
              className: "omr-set-primary",
              disabled: !changed || bad || busy[name],
              onClick: () => run(name),
            },
            busy[name] ? "Enregistrement…" : "Enregistrer",
          ),
          (changed || bad) &&
            h(
              "button",
              {
                disabled: busy[name],
                onClick: () => reset(name),
              },
              "Abandonner",
            ),
          section.can_undo &&
            h(
              "button",
              { disabled: busy[name], onClick: () => run(name, true) },
              "Revenir au réglage précédent",
            ),
        ),
        busy[name] && name === "chat" && h("p", { role: "status" }, "Le service redémarre"),
      );
    }),
  );
}
