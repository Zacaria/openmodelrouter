import { expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Consumption } from "./components/consumption";
import type { Snapshot, Receipt } from "./types";
const config = { connections: [], expected_output: 500 };
const row: Receipt = {
  request_id: "synthetic",
  timestamp: Date.now() / 1000,
  status: "failed",
  mode: "automatic",
  usage: {},
};
const render = (rows: Receipt[], cuts: [number, number] | null) =>
  renderToStaticMarkup(
    <Consumption
      state={
        {
          config,
          prices: {
            models: {},
            refreshing: false,
            refreshed_at: null,
            error: null,
          },
          routing: { score_cuts: cuts, qualities: {} },
        } as unknown as Snapshot
      }
      rows={rows}
      period={7}
      onOpen={vi.fn()}
    />,
  );
it("renders unmeasured values without inventing zero cost", () => {
  const html = render([row], null);
  expect(html).toContain("Non mesuré");
  expect(html).not.toContain("0,00 $");
  expect(html).toContain("Le décideur actuel ne donne pas de score");
});
it("preserves score precision and the name of a removed model", () => {
  const html = render(
    [
      {
        ...row,
        status: "completed",
        route: "removed",
        model_requested: "ancien modèle",
        decision_score: 0.625,
      },
    ],
    [0.2, 0.625],
  );
  expect(html).toContain("0,2");
  expect(html).toContain("0,625");
  expect(html).toContain("ancien modèle");
  expect(html).toContain("simple");
  expect(html).toContain("complexe");
  expect(html.match(/type="range"/g)).toHaveLength(2);
});
it("shows one legend entry per model when its route was recreated", () => {
  const answered = { ...row, status: "completed", model_requested: "modèle x" };
  const html = render(
    [
      { ...answered, request_id: "1", route: "old-1" },
      { ...answered, request_id: "2", route: "old-2" },
    ],
    [0.2, 0.625],
  );
  const legend = html.split("consumption-legend")[1].split("</div>")[0];
  expect(legend.match(/modèle x/g)).toHaveLength(1);
});
