#!/usr/bin/env python3
"""Keep the Terminal-Bench tasks that Sol solves in every series and Terra in none.

    python3 tbench_sol_only.py RESULTS.json REPLAYS.json OUT.json LIST.txt

RESULTS.json and REPLAYS.json are tbench_report.py outputs (arms sol and terra, same series numbers). A trial that
ends unsolved on an infrastructure failure (stream cut: NonZeroAgentExitCodeError; verifier over its limit:
VerifierTimeoutError) is replaced by its replay in REPLAYS.json when there is one. A replay that fails on the
infrastructure again counts as unsolved. OUT.json gets every task's cells and costs; LIST.txt the kept tasks.
"""

import json
import sys

INFRA = {"NonZeroAgentExitCodeError", "VerifierTimeoutError"}


def cells(report, arm):
    out = {}
    for series in report["arms"].get(arm, {}).get("series", []):
        for row in series["tasks"]:
            out[(row["task"], series["series"])] = row
    return out


def main(results, replays, out, listing):
    with open(results) as source, open(replays) as replay_source:
        results, replays = json.load(source), json.load(replay_source)
    table, kept = {}, []
    for task in results["tasks"]:
        row = {}
        for arm in ("sol", "terra"):
            first, again = cells(results, arm), cells(replays, arm)
            row[arm] = []
            for n in sorted({s for t, s in first if t == task}):
                cell = dict(first[(task, n)], series=n)
                replay = again.get((task, n))
                if (
                    not cell["solved"]
                    and cell["exception"] in INFRA
                    and replay
                    and replay["exception"] != "CancelledError"
                ):  # a replay stopped once the verdict was known
                    cell = dict(replay, series=n, replaces={k: cell[k] for k in ("exception", "usd", "requests")})
                row[arm].append(
                    {
                        k: cell.get(k)
                        for k in ("series", "solved", "exception", "usd", "requests", "agent_seconds", "replaces")
                    }
                )
        row["sol_only"] = (
            len(row["sol"]) == 2 and all(c["solved"] for c in row["sol"]) and not any(c["solved"] for c in row["terra"])
        )
        table[task] = row
        if row["sol_only"]:
            kept.append(task)
    summary = {
        arm: {
            "solved_per_series": [sum(table[t][arm][i]["solved"] for t in table) for i in range(2)],
            "usd_per_series": [round(sum(table[t][arm][i]["usd"] or 0 for t in table), 4) for i in range(2)],
        }
        for arm in ("sol", "terra")
    }
    with open(out, "w") as output:
        json.dump(
            {
                "benchmark": results["benchmark"],
                "rule": "Sol solved in both series, Terra in neither; infrastructure failures replayed once",
                "sol_only": kept,
                "after_replays": summary,
                "tasks": table,
            },
            output,
            indent=1,
        )
    with open(listing, "w") as output:
        output.write("".join(t + "\n" for t in kept))
    print(json.dumps({"sol_only": kept, "after_replays": summary}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
