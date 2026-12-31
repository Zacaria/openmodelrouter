#!/usr/bin/env python3
"""Score and price Terminal-Bench arms run by tbench.py.

    python3 tbench_report.py RUNS_DIR OUT.json [--arms sol,terra,omr] [--tasks tbench-tasks.txt] [--environment-prefix omr-tbench]

RUNS_DIR holds, per arm and series N, ARM-N/ (the STATE_DIR: receipts.jsonl, config.json) and jobs/ARM-N/ (Harbor's
job directory). Receipts must already be in Langfuse (omr_langfuse.py export --environment PREFIX-ARM).

Solved = Harbor's verifier reward 1.0. A trial that ends in an exception (agent timeout, setup failure) counts as
unsolved, and its exception is listed. Every dollar comes from Langfuse: each receipt is one generation whose id is
derived from the receipt's request id, so a generation maps to its trial through the receipt's session, which OMR
stores as sha256(Codex thread id)[:16]; the thread id is in the trial's codex.txt. Nothing here prices a token.
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import omr_langfuse

THREAD = re.compile(r'"thread_id":"([^"]+)"')


def trials(job):
    for path in sorted(job.glob("*/result.json")):
        result = json.loads(path.read_text())
        codex = path.parent / "agent" / "codex.txt"
        thread = THREAD.search(codex.read_text()) if codex.exists() else None
        rewards = (result.get("verifier_result") or {}).get("rewards") or {}
        yield {
            "task": result["task_name"],
            "solved": rewards.get("reward") == 1.0,
            "exception": (result.get("exception_info") or {}).get("exception_type"),
            "session": hashlib.sha256(thread.group(1).encode()).hexdigest()[:16] if thread else None,
            "agent_seconds": seconds(result.get("agent_execution")),
            "window": (result["started_at"], result["finished_at"]),
        }


def seconds(phase):
    from datetime import datetime

    if not phase or not phase.get("finished_at"):
        return None
    return round(
        (datetime.fromisoformat(phase["finished_at"]) - datetime.fromisoformat(phase["started_at"])).total_seconds()
    )


def label(receipt, models):
    model = models.get(receipt["route"], {}).get("upstream", receipt.get("model_observed"))
    effort = receipt.get("effort_acknowledged") or receipt.get("effort_transmitted")
    return f"{model} {effort}" if effort else model


def attach_costs(rows, receipts, models, generations):
    """Give each trial row its requests and Langfuse dollars; returns (receipts not in Langfuse, receipts without trial)."""
    by_session = {}
    for r in receipts:
        g = generations.get(omr_langfuse._hex(r["request_id"], 16))
        by_session.setdefault(r.get("session"), []).append((r, g))
    missing = sum(1 for r in receipts if omr_langfuse._hex(r["request_id"], 16) not in generations)
    for row in rows:
        pairs = by_session.pop(row["session"], [])
        row["requests"] = len(pairs)
        row["requests_by_model"] = dict(Counter(label(r, models) for r, _ in pairs))
        row["requests_by_effort_sent"] = dict(Counter(str(r.get("effort_transmitted")) for r, _ in pairs))
        row["usd"] = round(sum((g or {}).get("totalCost") or 0.0 for _, g in pairs), 6)
        row["unpriced_requests"] = sum(1 for _, g in pairs if g is None or g.get("totalCost") is None)
        row["failed_receipts"] = [
            {k: r.get(k) for k in ("request_id", "status", "error", "elapsed_ms", "ts")}
            for r, _ in pairs
            if r.get("status") != "completed"
        ]
        del row["session"], row["window"]
    return missing, sum(len(v) for v in by_session.values())


def series(runs, arm, n, creds, prefix="omr-tbench"):
    state = runs / f"{arm}-{n}"
    config = json.loads((state / "config.json").read_text())
    config = config.get("config", config)
    models = {m["id"]: m for c in config["connections"] for m in c["models"]}
    receipts = [json.loads(line) for line in (state / "receipts.jsonl").read_text().splitlines()]
    rows = list(trials(runs / "jobs" / f"{arm}-{n}"))
    since = min(r["window"][0] for r in rows)
    until = max(r["window"][1] for r in rows)
    generations = {
        g["id"]: g
        for g in omr_langfuse.fetch_generations(
            creds, since.replace("+00:00", "Z"), until.replace("+00:00", "Z"), f"{prefix}-{arm}"
        )
    }
    missing, orphans = attach_costs(rows, receipts, models, generations)
    return {
        "series": n,
        "langfuse_environment": f"{prefix}-{arm}",
        "window": [since, until],
        "solved": sum(r["solved"] for r in rows),
        "trials": len(rows),
        "usd": round(sum(r["usd"] for r in rows), 6),
        "requests": sum(r["requests"] for r in rows),
        "requests_by_model": dict(sum((Counter(r["requests_by_model"]) for r in rows), Counter())),
        "requests_by_effort_sent": dict(sum((Counter(r["requests_by_effort_sent"]) for r in rows), Counter())),
        "receipts_not_in_langfuse": missing,
        "receipts_without_trial": orphans,
        "exceptions": dict(Counter(r["exception"] for r in rows if r["exception"])),
        "tasks": sorted(rows, key=lambda r: r["task"]),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--arms", default="sol,terra,omr,omr-harness,omr-decider")
    parser.add_argument("--tasks", type=Path, default=Path(__file__).parent / "tbench-tasks.txt")
    parser.add_argument("--environment-prefix", default="omr-tbench")
    args = parser.parse_args(argv)
    creds = omr_langfuse.load_credentials()
    arms = {}
    for arm in args.arms.split(","):
        count = len(list((args.runs / "jobs").glob(f"{arm}-[0-9]*")))
        rows = [series(args.runs, arm, n, creds, args.environment_prefix) for n in range(1, count + 1)]
        arms[arm] = {
            "solved": [s["solved"] for s in rows],
            "usd": [s["usd"] for s in rows],
            "mean_usd": round(sum(s["usd"] for s in rows) / max(len(rows), 1), 6),
            "series": rows,
        }
    result = {
        "benchmark": "terminal-bench@2.0 (Harbor verifiers)",
        "tasks": args.tasks.read_text().split(),
        "arms": arms,
    }
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({arm: {k: v[k] for k in ("solved", "usd", "mean_usd")} for arm, v in arms.items()}, indent=1))


if __name__ == "__main__":
    main()
