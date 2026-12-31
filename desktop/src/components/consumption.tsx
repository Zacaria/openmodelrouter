import { pricedModels } from "../prices";
import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { Model, Receipt, Snapshot } from "../types";
import {
  buckets,
  catchups,
  chooseModel,
  formatCost,
  modelName,
  priceCost,
  receiptCost,
  simulate,
  strongestModel,
  sumCosts,
} from "../consumption";
import { number } from "../metrics";

type Selection = { section: string; title: string; rows: Receipt[] };
type Props = {
  state: Snapshot;
  rows: Receipt[];
  period: number;
  onOpen: (row: Receipt) => void;
};
const tokens = (r: Receipt) =>
  r.observed_input_tokens == null || r.observed_output_tokens == null
    ? null
    : r.observed_input_tokens + r.observed_output_tokens;
const label = (r: Receipt, models: Model[]) =>
  modelName(r, models) ?? "Sans réponse";
const count = (n: number) => `${number(n)} demande${n > 1 ? "s" : ""}`;
const pct = (n: number) =>
  new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 }).format(n);
const score = (n: number) =>
  new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 3 }).format(n);
const dateLabel = (t: number, hourly: boolean) =>
  new Date(t).toLocaleString(
    "fr-FR",
    hourly
      ? { hour: "2-digit", minute: "2-digit" }
      : { day: "numeric", month: "short" },
  );

export function Consumption({ state, rows: source, period, onOpen }: Props) {
  const rows = source.filter((r) => r.mode !== "native");
  const models = pricedModels(state);
  const qualities = {
    ...Object.fromEntries(models.map((m) => [m.id, m.quality])),
    ...(state.routing?.qualities ?? {}),
  };
  const enabled = models
    .filter((m) => m.enabled)
    .sort(
      (a, b) =>
        (qualities[a.id] ?? a.quality) - (qualities[b.id] ?? b.quality) ||
        (a.input_price ?? Infinity) +
          (a.output_price ?? Infinity) -
          ((b.input_price ?? Infinity) + (b.output_price ?? Infinity)) ||
        a.id.localeCompare(b.id),
    );
  const strongest = strongestModel(models, qualities);
  const [metric, setMetric] = useState<"requests" | "tokens" | "cost">(
    "requests",
  );
  const [selection, setSelection] = useState<Selection | null>(null);
  const [limit, setLimit] = useState(8);
  const selectionRef = useRef<HTMLDivElement>(null);
  const cuts = state.routing?.score_cuts ?? null;
  useEffect(() => {
    if (selection) selectionRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [selection]);
  const openSelection = (
    section: string,
    title: string,
    selected: Receipt[],
  ) => {
    setLimit(8);
    setSelection({ section, title, rows: selected });
  };
  const keyboard =
    (callback: () => void) => (event: KeyboardEvent<SVGElement>) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        callback();
      }
    };
  const selectionCard = (section: string) =>
    selection?.section === section && (
      <div className="card consumption-selection" ref={selectionRef}>
        <div className="section-heading">
          <h2>
            {selection.title} · {count(selection.rows.length)}
          </h2>
          <button type="button" onClick={() => setSelection(null)}>Fermer</button>
        </div>
        <div className="receipt-list">
          {selection.rows.slice(0, limit).map((r, i) => (
            <button
              type="button"
              className="receipt"
              // biome-ignore lint/suspicious/noArrayIndexKey: Request IDs can repeat; the position disambiguates receipt rows.
              key={`${r.request_id}-${i}`}
              onClick={() => onOpen(r)}
            >
              <span>
                <b>{label(r, models)}</b>
                <small>
                  {new Date(r.timestamp * 1000).toLocaleString("fr-FR")}
                </small>
              </span>
              <span>
                Score :{" "}
                {r.decision_score == null
                  ? "non mesuré"
                  : score(r.decision_score)}
              </span>
              <span>
                {tokens(r) == null
                  ? "tokens non mesurés"
                  : `${number(tokens(r))} tokens`}
              </span>
              <span>{formatCost(receiptCost(r))}</span>
            </button>
          ))}
        </div>
        {selection.rows.length > limit && (
          <button type="button" onClick={() => setLimit((n) => n + 8)}>Afficher plus</button>
        )}
      </div>
    );
  const answered = rows.filter(
    (r) => r.status === "completed" && r.model_requested,
  );
  const series = [
    ...new Set([
      ...enabled.map((m) => m.upstream),
      ...answered.map((r) => label(r, models)),
    ]),
  ];
  const color = (name: string | undefined) =>
    name && series.includes(name)
      ? `var(--m${(series.indexOf(name) % 6) + 1})`
      : "var(--muted)";
  const days = buckets(answered, period);
  const values = (r: Receipt) =>
    metric === "requests"
      ? 1
      : metric === "tokens"
        ? tokens(r)
        : receiptCost(r);
  const totals = days.map((day) =>
    day.rows.reduce((sum, r) => sum + (values(r) ?? 0), 0),
  );
  const maxBar = Math.max(...totals, 1);
  const unknownChart =
    metric === "requests"
      ? 0
      : answered.filter((r) => values(r) == null).length;
  const cost = sumCosts(rows);
  const compared = strongest
    ? rows
        .map((r) => ({
          row: r,
          actual: receiptCost(r),
          reference: priceCost(r, strongest),
        }))
        .filter((x) => x.actual != null && x.reference != null)
    : [];
  const actual = compared.reduce((s, x) => s + x.actual!, 0),
    reference = compared.reduce((s, x) => s + x.reference!, 0);
  const difference = compared.length ? reference - actual : null;
  const catches = catchups(rows, qualities, models);
  const examined = catches.filter((c) => c.caught != null),
    caught = examined.filter((c) => c.caught);
  const costs = new Map(compared.map((pair) => [pair.row, pair]));
  const cumulative = buckets(rows, period).map((day) => ({
    ...day,
    pairs: day.rows.flatMap((row) => (costs.has(row) ? [costs.get(row)!] : [])),
  }));
  let runningA = 0,
    runningB = 0;
  const points = cumulative.map((day) => {
    runningA += day.pairs.reduce((s, x) => s + x.actual!, 0);
    runningB += day.pairs.reduce((s, x) => s + x.reference!, 0);
    return { ...day, a: runningA, b: runningB };
  });
  const graphMax = Math.max(runningA, runningB, 0.000001);
  const x = (i: number) => 20 + (i * 660) / Math.max(points.length - 1, 1);
  const y = (v: number) => 165 - (140 * v) / graphMax;
  const yA = y(runningA),
    yB = y(runningB);
  const labelA = Math.abs(yA - yB) < 16 ? Math.max(15, yA - 9) : yA;
  const labelB = Math.abs(yA - yB) < 16 ? Math.min(175, yB + 9) : yB;
  return (
    <div className="consumption">
      <div className="stats consumption-stats">
        <div className="stat">
          <small>Demandes</small>
          <strong>{rows.length}</strong>
          <small>
            {
              rows.filter((r) => r.status !== "completed" || !r.model_requested)
                .length
            }{" "}
            sans réponse
          </small>
        </div>
        <div className="stat">
          <small>Coût estimé</small>
          <strong>{formatCost(cost.value)}</strong>
          <small>
            Prix catalogue
            {cost.unmeasured ? ` · ${count(cost.unmeasured)} sans mesure` : ""}
          </small>
        </div>
        <div className="stat">
          <small>
            Écart avec tout {strongest?.upstream ?? "modèle le plus fort"}
          </small>
          <strong>{formatCost(difference)}</strong>
          <small>
            {difference != null && reference
              ? `${pct(Math.abs((difference / reference) * 100))} % de ${difference >= 0 ? "moins" : "plus"}`
              : "Non mesuré"}
            {rows.length > compared.length
              ? ` · ${rows.length - compared.length} sans mesure`
              : ""}
          </small>
        </div>
        <div className="stat">
          <small>Rattrapages</small>
          <strong>{examined.length ? caught.length : "Non mesuré"}</strong>
          <small>
            {examined.length
              ? `${pct((caught.length / examined.length) * 100)} % des choix examinés`
              : "Non mesuré"}
            {catches.length > examined.length
              ? ` · ${catches.length - examined.length} sans mesure`
              : ""}
          </small>
        </div>
      </div>
      <section className="card">
        <div className="section-heading">
          <h2>Qui a répondu</h2>
          <div className="consumption-toggle">
            {(
              [
                ["requests", "Requêtes"],
                ["tokens", "Tokens"],
                ["cost", "Coût"],
              ] as const
            ).map(([v, t]) => (
              <button
                type="button"
                key={v}
                aria-pressed={metric === v}
                onClick={() => setMetric(v)}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
        {/* biome-ignore lint/a11y/useSemanticElements: SVG groups cannot be fieldsets. */}
        <svg
          viewBox="0 0 720 190"
          role="group"
          aria-label="Réponses par période"
        >
          {days.map((day, i) => {
            let offset = 0;
            const w = 700 / days.length;
            const date = dateLabel(day.start, period === 1);
            const select = () => openSelection("bars", date, day.rows);
            const groups = new Map<string, Receipt[]>();
            for (const r of day.rows) {
              const g = groups.get(label(r, models)) ?? [];
              g.push(r);
              groups.set(label(r, models), g);
            }
            return (
              <g key={day.start}>
                {/* biome-ignore lint/a11y/useSemanticElements: SVG hit targets cannot be HTML buttons. */}
                <rect
                  className="chart-hit"
                  role="button"
                  tabIndex={0}
                  aria-label={`${date} : ${count(day.rows.length)}`}
                  x={10 + i * w}
                  y={5}
                  width={w}
                  height={150}
                  onClick={select}
                  onKeyDown={keyboard(select)}
                />
                {series.map((name) => {
                  const selected = groups.get(name) ?? [];
                  const value = selected.reduce(
                    (sum, r) => sum + (values(r) ?? 0),
                    0,
                  );
                  const height = (145 * value) / maxBar;
                  const bottom = offset;
                  offset += height;
                  return (
                    // biome-ignore lint/a11y/noStaticElementInteractions: Preserve mouse-only model selection; keyboard users can select the day.
                    <rect
                      key={name}
                      x={10 + i * w}
                      y={155 - bottom - height}
                      width={Math.max(w - 2, 1)}
                      height={height}
                      fill={color(name)}
                      style={{ cursor: "pointer" }}
                      onClick={() =>
                        openSelection("bars", `${name}, ${date}`, selected)
                      }
                    >
                      <title>
                        {name}, {date} :{" "}
                        {metric === "cost" ? formatCost(value) : number(value)}
                      </title>
                    </rect>
                  );
                })}
                {(i === 0 ||
                  i === days.length - 1 ||
                  (i % Math.ceil(days.length / 6) === 0 &&
                    i < days.length - 2)) && (
                  <text
                    x={i === days.length - 1 ? 710 : 10 + i * w}
                    y="178"
                    textAnchor={i === days.length - 1 ? "end" : "start"}
                  >
                    {date}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        <div className="consumption-legend">
          {series.map((name) => (
            <span key={name}>
              <i style={{ background: color(name) }} />
              {name}
            </span>
          ))}
        </div>
        {unknownChart > 0 && (
          <p className="muted">
            {count(unknownChart)} sans{" "}
            {metric === "tokens" ? "tokens mesurés" : "coût mesuré"}
          </p>
        )}
      </section>
      {selectionCard("bars")}
      <DecisionCard
        state={state}
        rows={rows}
        models={models}
        qualities={qualities}
        color={color}
        openSelection={openSelection}
        keyboard={keyboard}
      />
      {selectionCard("hist")}
      <section className="card">
        <h2>Coût estimé cumulé</h2>
        <p className="muted">
          Contre les mêmes demandes envoyées toutes à{" "}
          {strongest?.upstream ?? "un modèle de référence"}. Estimation au prix
          catalogue, sans remise de cache, pas une facture.
        </p>
        {!compared.length ? (
          <p>Non mesuré</p>
        ) : (
          // biome-ignore lint/a11y/useSemanticElements: SVG groups cannot be fieldsets.
          <svg
            viewBox="0 0 860 190"
            role="group"
            aria-label="Coût estimé cumulé"
          >
            <polyline
              fill="none"
              stroke="var(--accent)"
              strokeWidth="3"
              points={points.map((p, i) => `${x(i)},${y(p.a)}`).join(" ")}
            />
            <polyline
              fill="none"
              stroke="var(--m3)"
              strokeWidth="3"
              points={points.map((p, i) => `${x(i)},${y(p.b)}`).join(" ")}
            />
            <text x="855" textAnchor="end" y={labelA}>
              OMR {formatCost(runningA)}
            </text>
            <text x="855" textAnchor="end" y={labelB}>
              Tout {strongest?.upstream} {formatCost(runningB)}
            </text>
            {points.map((day, i) => {
              const select = () =>
                openSelection(
                  "cost",
                  dateLabel(day.start, period === 1),
                  day.rows,
                );
              return (
                <g key={day.start}>
                  {/* biome-ignore lint/a11y/useSemanticElements: SVG hit targets cannot be HTML buttons. */}
                  <rect
                    className="chart-hit"
                    role="button"
                    tabIndex={0}
                    aria-label={`${dateLabel(day.start, period === 1)} : ${count(day.rows.length)}`}
                    x={x(i) - 330 / Math.max(points.length, 1)}
                    y="0"
                    width={660 / Math.max(points.length, 1)}
                    height="170"
                    onClick={select}
                    onKeyDown={keyboard(select)}
                  />
                  {(i === 0 ||
                    i === points.length - 1 ||
                    (i % Math.ceil(points.length / 6) === 0 &&
                      i < points.length - 2)) && (
                    <text
                      x={x(i)}
                      y="185"
                      textAnchor={i === points.length - 1 ? "end" : "start"}
                    >
                      {dateLabel(day.start, period === 1)}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
        {rows.length > compared.length && (
          <p className="muted">
            {count(rows.length - compared.length)} sans coût mesuré, hors
            comparaison.
          </p>
        )}
      </section>
      {selectionCard("cost")}
      <section className="card">
        <h2>Rattrapages</h2>
        <p className="muted">
          Un choix est rattrapé si le prochain choix de la même session est plus
          fort dans les 10 minutes suivant sa dernière demande.
        </p>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Choix initial</th>
                <th>Demandes</th>
                <th>Rattrapées</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {series
                .filter((name) => name !== strongest?.upstream)
                .map((name) => {
                  const choices = catches.filter(
                    (c) => label(c.choice, models) === name,
                  );
                  const known = choices.filter((c) => c.caught != null);
                  const yes = known.filter((c) => c.caught);
                  return (
                    <tr key={name}>
                      <td>{name}</td>
                      <td>{choices.length}</td>
                      <td>
                        {known.length
                          ? `${yes.length} · ${pct((yes.length / known.length) * 100)} %`
                          : "Non mesuré"}
                        {choices.length > known.length
                          ? ` · ${choices.length - known.length} sans mesure`
                          : ""}
                      </td>
                      <td>
                        <button
                          type="button"
                          disabled={!yes.length}
                          onClick={() =>
                            openSelection(
                              "catches",
                              `Rattrapages après ${name}`,
                              yes.map((c) => c.choice),
                            )
                          }
                        >
                          Voir
                        </button>
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
      </section>
      {selectionCard("catches")}
    </div>
  );
}
function DecisionCard({
  state,
  rows,
  models,
  qualities,
  color,
  openSelection,
  keyboard,
}: {
  state: Snapshot;
  rows: Receipt[];
  models: Model[];
  qualities: Record<string, number>;
  color: (id: string | undefined) => string;
  openSelection: (section: string, title: string, rows: Receipt[]) => void;
  keyboard: (
    callback: () => void,
  ) => (event: KeyboardEvent<SVGElement>) => void;
}) {
  const cuts = state.routing?.score_cuts ?? null;
  const levels = state.routing?.levels ?? [1, 2, 3];
  const [simulationCuts, setSimulationCuts] = useState<[number, number] | null>(
    cuts,
  );
  useEffect(() => setSimulationCuts(cuts), [cuts?.[0], cuts?.[1]]);
  const { scored, histogram, maxHist } = useMemo(() => {
    const scored = rows.filter(
      (r) =>
        r.decision_score != null &&
        r.decision_score >= 0 &&
        r.decision_score <= 1,
    );
    const histogram: Receipt[][] = Array.from({ length: 40 }, () => []);
    for (const r of scored)
      histogram[Math.min(39, Math.floor(r.decision_score! * 40))].push(r);
    return {
      scored,
      histogram,
      maxHist: Math.max(...histogram.map((h) => h.length), 1),
    };
  }, [rows]);
  const activeCuts = simulationCuts ?? cuts;
  const changed = !!(
    cuts &&
    activeCuts &&
    (cuts[0] !== activeCuts[0] || cuts[1] !== activeCuts[1])
  );
  const effect =
    cuts && activeCuts
      ? simulate(
          rows,
          models,
          qualities,
          cuts,
          activeCuts,
          state.config.expected_output,
          levels,
        )
      : null;
  const setCut = (index: number, value: number) =>
    setSimulationCuts((old) => {
      const next: [number, number] = [...(old ?? cuts ?? [0, 1])];
      next[index] = Math.max(0, Math.min(1, value));
      if (index === 0) next[0] = Math.min(next[0], next[1]);
      else next[1] = Math.max(next[0], next[1]);
      return next;
    });
  const drag = (index: number) => (event: PointerEvent<SVGLineElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    const svg = event.currentTarget.ownerSVGElement;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    setCut(index, (event.clientX - rect.left) / rect.width);
  };
  const dragMove = (index: number) => (event: PointerEvent<SVGLineElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      drag(index)(event);
  };
  return (
    <>
      {" "}
      <section className="card">
        <h2>Carte des décisions</h2>
        <p className="muted">
          Chaque barre regroupe les demandes de même score de complexité.
          Déplacez un seuil pour voir ce qui change de modèle et de prix.
        </p>
        {!cuts ? (
          <p>Le décideur actuel ne donne pas de score : non mesuré.</p>
        ) : !scored.length ? (
          <p>Scores : non mesuré.</p>
        ) : (
          <>
            {/* biome-ignore lint/a11y/useSemanticElements: SVG groups cannot be fieldsets. */}
            <svg
              viewBox="0 0 720 180"
              role="group"
              aria-label="Scores de décision"
            >
              {histogram.map((bin, i) => {
                const scoreValue = (i + 0.5) / 40;
                const level =
                  levels[
                    scoreValue < activeCuts![0]
                      ? 0
                      : scoreValue < activeCuts![1]
                        ? 1
                        : 2
                  ];
                const model = chooseModel(
                  models,
                  qualities,
                  level,
                  state.config.expected_output,
                );
                const h = (140 * bin.length) / maxHist;
                const select = () =>
                  openSelection(
                    "hist",
                    `Score ${score(i / 40)}–${score((i + 1) / 40)}`,
                    bin,
                  );
                return (
                  // biome-ignore lint/suspicious/noArrayIndexKey: Histogram bins are fixed score intervals.
                  <g key={i}>
                    <title>
                      Score {score(i / 40)}–{score((i + 1) / 40)} :{" "}
                      {count(bin.length)}
                    </title>
                    <rect
                      x={i * 18}
                      y={150 - h}
                      width="16"
                      height={h}
                      fill={color(model?.upstream)}
                    />
                    {/* biome-ignore lint/a11y/useSemanticElements: SVG hit targets cannot be HTML buttons. */}
                    <rect
                      className="chart-hit"
                      x={i * 18}
                      y="0"
                      width="18"
                      height="150"
                      role="button"
                      tabIndex={0}
                      aria-label={`Score ${score(i / 40)} à ${score((i + 1) / 40)} : ${count(bin.length)}`}
                      onClick={select}
                      onKeyDown={keyboard(select)}
                    />
                  </g>
                );
              })}
              {activeCuts?.map((cut, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: These are two fixed threshold slots, which may coincide.
                <g key={i}>
                  <line
                    x1={cut * 720}
                    x2={cut * 720}
                    y1="0"
                    y2="150"
                    className="cut-line"
                  />
                  <line
                    x1={cut * 720}
                    x2={cut * 720}
                    y1="0"
                    y2="150"
                    className="cut-grab"
                    onPointerDown={drag(i)}
                    onPointerMove={dragMove(i)}
                  />
                </g>
              ))}
              <text x="0" y="175">
                simple
              </text>
              <text x="720" y="175" textAnchor="end">
                complexe
              </text>
            </svg>
            {[0, 1].map((i) => (
              <label className="consumption-slider" key={i}>
                {chooseModel(
                  models,
                  qualities,
                  levels[i],
                  state.config.expected_output,
                )?.upstream ?? `Niveau ${i + 1}`}{" "}
                jusqu’à{" "}
                <input
                  aria-label={`${chooseModel(models, qualities, levels[i], state.config.expected_output)?.upstream ?? `Niveau ${i + 1}`} jusqu’à`}
                  type="range"
                  min="0"
                  max="1"
                  step="0.001"
                  value={activeCuts![i]}
                  onChange={(e) => setCut(i, Number(e.target.value))}
                />
                <output>{score(activeCuts![i])}</output>
              </label>
            ))}
            {changed && (
              <button type="button" onClick={() => setSimulationCuts(cuts)}>
                Revenir aux seuils actuels
              </button>
            )}
            <p aria-live="polite">
              {!changed ? (
                `Seuils actuels : ${chooseModel(models, qualities, levels[0], state.config.expected_output)?.upstream ?? "Aucun modèle"} sous ${score(cuts[0])}, ${chooseModel(models, qualities, levels[1], state.config.expected_output)?.upstream ?? "aucun modèle"} sous ${score(cuts[1])}, ${chooseModel(models, qualities, levels[2], state.config.expected_output)?.upstream ?? "aucun modèle"} au-delà.`
              ) : !effect?.changed ? (
                "Aucune demande ne changerait de modèle."
              ) : (
                <>
                  <b>{count(effect.changed)}</b>{" "}
                  {effect.changed > 1 ? "changeraient" : "changerait"} de
                  modèle, soit{" "}
                  <b>
                    {effect.difference == null
                      ? "Non mesuré"
                      : `${effect.difference < 0 ? "−" : "+"}${formatCost(Math.abs(effect.difference))}`}
                  </b>{" "}
                  estimés, suites d’outils comprises.
                </>
              )}
              {changed && effect?.unmeasured
                ? ` · ${effect.unmeasured} sans mesure`
                : ""}
            </p>
          </>
        )}
        <p className="muted">
          {count(rows.length - scored.length)} sans score ; les suites d’outils
          gardent le modèle de leur session. Simulation seulement : les réglages
          ne changent pas.
        </p>
      </section>
    </>
  );
}
