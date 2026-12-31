#!/usr/bin/env python3
"""Turn the run directories of two arms into a published savings result.

    python3 summarize.py RUNS_DIR OUT.json [--arms default,routed] [--baseline gpt-6-luna]
                         [--environment-prefix omr-savings] [--date 2026-11-18]

RUNS_DIR holds, for each arm and series N (1, 2, ...), ARM-N.json (written by run.py) and ARM-N/ (its STATE_DIR
with receipts.jsonl and config.json). Series of one arm run one after the other, so their time windows do not
overlap. Receipts must already be in Langfuse (omr_langfuse.py export, environment PREFIX-ARM). Every dollar
comes from `omr_langfuse.py report`; nothing here prices a token. Per-task cost is the Langfuse report over that
task's time window, a series' cost the report over the series' window. `usd_at_baseline_price` is the same
tokens repriced at --baseline (Langfuse's estimate): it separates the price effect from the token-count effect. The first arm is the reference: failed
tasks of the second arm are "redone" at the reference's cost for the same task in the matching series. A task whose
`passed` is null (no judge could decide) counts neither as solved nor as failed; `unjudged` lists it.
RUNS_DIR/quota.jsonl, when present, holds the subscription usage headers read before and after the series.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def report(environment, baseline, since, until):
    command = [
        sys.executable,
        "-B",
        "omr_langfuse.py",
        "report",
        "--baseline-model",
        baseline,
        "--since",
        since,
        "--until",
        until,
        "--by",
        "all",
        "--environment",
        environment,
        "--json",
    ]
    out = subprocess.run(command, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["periods"].get(
        "all", {"calls": 0, "tokens": 0, "real_usd": 0.0, "baseline_usd": 0.0, "unpriced_calls": 0}
    )


def models(state):
    config = json.loads((state / "config.json").read_text())
    config = config.get("config", config)
    return {m["id"]: m for c in config["connections"] for m in c["models"]}


def label(receipt, names):
    model = names.get(receipt["route"], {}).get("upstream", receipt["route"])
    effort = receipt.get("effort_acknowledged") or receipt.get("effort_transmitted")
    return f"{model} {effort}" if effort else model


def series(runs, arm, n, environment, baseline):
    run = json.loads((runs / f"{arm}-{n}.json").read_text())
    receipts = [json.loads(line) for line in (runs / f"{arm}-{n}" / "receipts.jsonl").read_text().splitlines()]
    names = models(runs / f"{arm}-{n}")
    rows = []
    for task in run["tasks"]:
        window = [r for r in receipts if task["started"] <= r["ts"].replace("+00:00", "Z") <= task["ended"]]
        rows.append(
            {
                "task": task["task"],
                "passed": task["passed"],
                "seconds": task["seconds"],
                "requests_by_model": dict(Counter(label(r, names) for r in window)),
                "usd": round(report(environment, baseline, task["started"], task["ended"])["real_usd"], 6),
            }
        )
    total = report(environment, baseline, run["tasks"][0]["started"], run["tasks"][-1]["ended"])
    first = run["tasks"][0]["started"]
    last = run["tasks"][-1]["ended"]
    inside = [r for r in receipts if first <= r["ts"].replace("+00:00", "Z") <= last]
    return {
        "series": n,
        "task_set": run["set"],
        "solved": sum(r["passed"] is True for r in rows),
        "unjudged": [r["task"] for r in rows if r["passed"] is None],
        "requests": total["calls"],
        "tokens": total["tokens"],
        "unpriced_requests": total["unpriced_calls"],
        "usd": round(total["real_usd"], 6),
        "usd_at_baseline_price": round(total["baseline_usd"], 6),
        "requests_by_model": dict(Counter(label(r, names) for r in inside)),
        "tasks": rows,
    }


def setup(state):
    return [
        {k: m[k] for k in ("upstream", "quality", "effort", "input_price", "output_price")}
        for m in models(state).values()
        if m["enabled"]
    ]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--arms", default="default,routed")
    parser.add_argument("--baseline", default="gpt-6-luna", help="Langfuse model the report compares against")
    parser.add_argument("--environment-prefix", default="omr-savings")
    parser.add_argument("--date", default="2026-11-18")
    parser.add_argument("--client", default="Codex CLI 0.167.0")
    parser.add_argument("--gateway", default="OMR Desktop engine, headless, Linux VM")
    args = parser.parse_args(argv)
    reference, other = args.arms.split(",")
    runs = args.runs
    count = len(list(runs.glob(f"{reference}-*.json")))
    arms = {
        arm: {
            "langfuse_environment": f"{args.environment_prefix}-{arm}",
            "models": setup(runs / f"{arm}-1"),
            "series": [
                series(runs, arm, n, f"{args.environment_prefix}-{arm}", args.baseline) for n in range(1, count + 1)
            ],
        }
        for arm in (reference, other)
    }
    redo = []
    for ref, routed in zip(arms[reference]["series"], arms[other]["series"]):
        by_task = {t["task"]: t for t in ref["tasks"]}
        failed = [t["task"] for t in routed["tasks"] if t["passed"] is False]
        usd = round(sum(by_task[name]["usd"] for name in failed), 6)
        redo.append(
            {
                "series": routed["series"],
                "failed_tasks": failed,
                f"redo_usd_taken_from_{reference}_series": usd,
                "usd": round(routed["usd"] + usd, 6),
                "solved": routed["solved"] + sum(by_task[name]["passed"] is True for name in failed),
            }
        )
    redone = f"{other}_with_redo"
    arms[redone] = {"series": redo}
    names = (reference, other, redone)
    for arm in names:
        rows = arms[arm]["series"]
        arms[arm]["mean_usd"] = round(sum(s["usd"] for s in rows) / len(rows), 6)
        arms[arm]["solved"] = [s["solved"] for s in rows]
    for arm in (reference, other):
        rows = arms[arm]["series"]
        arms[arm]["mean_usd_at_baseline_price"] = round(sum(s["usd_at_baseline_price"] for s in rows) / len(rows), 6)
    mean = {arm: arms[arm]["mean_usd"] for arm in names}
    arms["saving_percent"] = round(100 * (mean[reference] - mean[redone]) / mean[reference], 2)
    arms["saving_percent_without_redo"] = round(100 * (mean[reference] - mean[other]) / mean[reference], 2)
    quota = runs / "quota.jsonl"
    result = {
        "date": args.date,
        "task_set": arms[reference]["series"][0]["task_set"],
        "task_count": len(arms[reference]["series"][0]["tasks"]),
        "series_per_arm": count,
        "reference_arm": reference,
        "compared_arm": other,
        "price_baseline_model": args.baseline,
        "setup": {"client": args.client, "gateway": args.gateway},
        "arms": arms,
    }
    if quota.exists():
        result["subscription_usage"] = [
            {k: v for k, v in json.loads(line).items() if k != "headers"}
            | {
                k: v
                for k, v in json.loads(line)["headers"].items()
                if k
                in ("x-codex-primary-used-percent", "x-codex-primary-window-minutes", "x-codex-secondary-used-percent")
            }
            for line in quota.read_text().splitlines()
        ]
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(
        json.dumps(
            {arm: {k: arms[arm][k] for k in ("solved", "mean_usd")} for arm in names}
            | {k: arms[k] for k in ("saving_percent", "saving_percent_without_redo")},
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
