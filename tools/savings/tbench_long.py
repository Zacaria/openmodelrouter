#!/usr/bin/env python3
"""Run and report task-major Terminal-Bench comparisons."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import swebench
import swebench_chat
import tbench_report

import omr_langfuse


def read_quota():
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(HERE / "quota.py")], capture_output=True, text=True, timeout=90, check=False
        )
        if result.returncode:
            raise ValueError("quota.py exited " + str(result.returncode))
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("quota check failed:", error, flush=True)
        return {}


def credits(headers):
    """Codex credit balance when the account has credits (they take over past the weekly limit), else None."""
    if headers.get("x-codex-credits-has-credits") != "True":
        return None
    try:
        return float(headers["x-codex-credits-balance"])
    except (KeyError, TypeError, ValueError):
        return None


def weekly_quota():
    """(weekly used percent, credit balance); without credits, first waits out a full 5-hour window."""
    while True:
        headers = read_quota()
        if credits(headers) is not None:
            break
        try:
            primary = float(headers["x-codex-primary-used-percent"])
            wait = int(headers["x-codex-primary-reset-after-seconds"])
        except (KeyError, TypeError, ValueError):
            primary, wait = 0, 0
        if primary < float(os.environ.get("OMR_MAX_WINDOW_PCT", "97")):
            break
        print(f"5-hour window at {primary}%, waiting {wait}s", flush=True)
        time.sleep(min(max(wait, 60) + 30, 6 * 3600))
    try:
        return float(headers["x-codex-secondary-used-percent"]), credits(headers)
    except (KeyError, TypeError, ValueError):
        print("quota check failed: no weekly percentage", flush=True)
        return None, credits(headers)


def export(state, arm, creds):
    path = state / "receipts.jsonl"
    if not path.exists():
        return None
    for size in (40, 1):
        try:
            return omr_langfuse.export(str(path), creds, environment=f"omr-tblong-{arm}", batch_size=size)
        except omr_langfuse.LangfuseError as error:
            failure = str(error)[:120]
            time.sleep(30)
    return {"langfuse_error": failure}


def remove_images(task_dir):
    image = tomllib.loads((task_dir / "task.toml").read_text()).get("environment", {}).get("docker_image")
    built = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}"], capture_output=True, text=True, check=False
    ).stdout.split()
    name = task_dir.name.lower()
    images = list(
        dict.fromkeys(
            i
            for i in [image, *built]
            if i and (i == image or i.startswith("hb__") or (i.startswith(name + "__") and i.endswith("__env-main")))
        )
    )
    if images:
        subprocess.run(["docker", "rmi", *images], capture_output=True, check=False)
    subprocess.run(["docker", "image", "prune", "-f"], capture_output=True, check=False)
    subprocess.run(["docker", "builder", "prune", "-f"], capture_output=True, check=False)


def parallel(runs):
    path = runs / "parallel"
    return max(1, min(6, int(path.read_text()))) if path.exists() else 3


def drive(args):
    args.runs.mkdir(parents=True, exist_ok=True)
    entries = swebench.read_list(args.tasks)
    groups = {r[0]: r[1] if len(r) > 1 else None for r in entries}
    (args.runs / "groups.json").write_text(json.dumps(groups, indent=1) + "\n")
    before = args.runs / "quota-before.json"
    cached_at, cached_value, cached_snapshot = 0, None, None
    balance, first_balance = None, None
    try:
        swebench.quota(before)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("quota check failed:", error, flush=True)
        cached_at = time.monotonic()
        cached_snapshot = {"at": datetime.now(UTC).isoformat(), "error": "quota unavailable"}
    running = []
    creds = None

    def guard():
        nonlocal cached_at, cached_value, cached_snapshot, balance, first_balance
        used = shutil.disk_usage(swebench.DOCKER_DISK).used / 2**30
        if used > swebench.MAX_USED_GB:
            (args.runs / "STOPPED-disk").write_text(f"{used:.2f} GB used\n")
            raise SystemExit(3)
        if not cached_at or time.monotonic() - cached_at >= 600:
            (cached_value, balance), cached_at = weekly_quota(), time.monotonic()
            if first_balance is None and balance is not None:
                first_balance = balance
            cached_snapshot = {
                "at": datetime.now(UTC).isoformat(),
                **(
                    {"x-codex-secondary-used-percent": cached_value}
                    if cached_value is not None
                    else {"error": "quota unavailable"}
                ),
                **({"x-codex-credits-balance": balance} if balance is not None else {}),
            }
            with (args.runs / "credits.jsonl").open("a") as log:
                log.write(json.dumps(cached_snapshot) + "\n")
        if cached_value is not None and cached_value >= float(os.environ.get("OMR_MAX_WEEKLY_PCT", "75")):
            if balance is None:
                (args.runs / "STOPPED-quota").write_text(f"{cached_value}\n")
                raise SystemExit(4)
            # Past the weekly limit Codex bills credits: cap the spend (default 10 % of the first balance, agent's choice).
            cap = float(os.environ.get("OMR_MAX_CREDITS_SPENT") or 0.1 * first_balance)
            if first_balance - balance >= cap:
                (args.runs / "STOPPED-credits").write_text(
                    f"{first_balance - balance:.1f} credits spent (cap {cap:.1f})\n"
                )
                raise SystemExit(5)

    def reap(wait=False):
        while running:
            for item in list(running):
                task, arm, state, process = item
                code = process.poll()
                if code is not None:
                    running.remove(item)
                    print(task, arm, "exit", code, "export", export(state, arm, creds), flush=True)
            if not wait or not running:
                break
            time.sleep(1)

    try:
        for entry in entries:
            task = entry[0]
            guard()
            listing = args.runs / "lists" / (task + ".txt")
            listing.parent.mkdir(parents=True, exist_ok=True)
            listing.write_text(task + "\n")
            for arm in args.arms.split(","):
                job = args.runs / "jobs" / arm / task
                if swebench.finished(job):
                    continue
                while True:
                    reap()
                    if len(running) < parallel(args.runs):
                        break
                    time.sleep(1)
                guard()
                if job.exists():
                    aborted = args.runs / "aborted" / arm
                    aborted.mkdir(parents=True, exist_ok=True)
                    job.rename(aborted / f"{task}-{time.time_ns()}")
                state = args.runs / "state" / arm / task
                shutil.rmtree(state, ignore_errors=True)
                if creds is None:
                    creds = omr_langfuse.load_credentials()
                command = [
                    sys.executable,
                    str(HERE / "tbench.py"),
                    "run",
                    arm,
                    str(state),
                    str(job.parent),
                    "--dataset",
                    str(args.dataset),
                    "--tasks",
                    str(listing),
                    "--name",
                    task,
                    "--attempts",
                    "2",
                    "-n",
                    "1",
                ]
                running.append((task, arm, state, subprocess.Popen(command)))
            reap(wait=True)
            remove_images(args.dataset / task)
    finally:
        reap(wait=True)
        try:
            after = args.runs / "quota-after.json"
            if not after.exists() and cached_at and time.monotonic() - cached_at < 600:
                after.write_text(json.dumps(cached_snapshot or {"error": "quota unavailable"}, indent=1) + "\n")
            swebench.quota(after)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print("quota check failed:", error, flush=True)


def jsonlines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def arm_rows(runs, arm, groups, creds):
    rows, receipts, models, fusion = [], [], {}, []
    for job in sorted((runs / "jobs" / arm).glob("*")):
        if not swebench.finished(job):
            continue
        state = runs / "state" / arm / job.name
        config = json.loads((state / "config.json").read_text())
        config = config.get("config", config)
        models.update({m["id"]: m for c in config["connections"] for m in c["models"]})
        receipts.extend(jsonlines(state / "receipts.jsonl"))
        fusion.extend(jsonlines(state / "fusion.jsonl"))
        for row in tbench_report.trials(job):
            row["group"] = groups.get(row["task"])
            rows.append(row)
    if not rows:
        return [], {}, fusion, []
    since = min(r["window"][0] for r in rows).replace("+00:00", "Z")
    until = max(r["window"][1] for r in rows).replace("+00:00", "Z")
    generations = (
        {g["id"]: g for g in omr_langfuse.fetch_generations(creds, since, until, f"omr-tblong-{arm}")}
        if creds is not None
        else {}
    )
    table = omr_langfuse.list_models(creds) if creds is not None else swebench_chat.offline_models()
    generations, priced = swebench_chat.fill_costs(generations, receipts, table)
    sessions = [r["session"] for r in rows]
    reviewer_costs = [
        sum(
            float(v.get("cost_usd") or 0)
            for f in fusion
            if session is not None and f.get("session") == session
            for v in f.get("reviewers", [])
        )
        for session in sessions
    ]
    missing, orphans = tbench_report.attach_costs(rows, receipts, models, generations)
    for row, cost in zip(rows, reviewer_costs):
        row["reviewer_usd"] = round(cost, 6)
        row["usd"] = round(row["usd"] + cost, 6)
    return (
        rows,
        {
            "window": [since, until],
            "priced_from_table": priced,
            "unpriced": missing,
            "receipts_not_in_langfuse": priced + missing,
            "receipts_without_trial": orphans,
        },
        fusion,
        sessions,
    )


def aggregate(rows, groups, tasks):
    def counts(subset):
        return {
            "trials": len(subset),
            "solved": sum(r["solved"] for r in subset),
            "usd": round(sum(r["usd"] for r in subset), 6),
        }

    total = counts(rows)
    total["mean_usd"] = round(total["usd"] / len(rows), 6) if rows else None
    total["requests"] = sum(r["requests"] for r in rows)
    total["requests_by_model"] = dict(sum((Counter(r["requests_by_model"]) for r in rows), Counter()))
    total["exceptions"] = dict(Counter(r["exception"] for r in rows if r["exception"]))
    total["tasks"] = {task: f"{sum(r['solved'] for r in rows if r['task'] == task)}/2" for task in tasks}
    total["groups"] = {
        group: counts([r for r in rows if r["group"] == group])
        for group in sorted({g for g in groups.values() if g is not None})
    }
    return total


def fusion_stats(fusion, sessions):
    return {
        "judged": len(fusion),
        "workflows": dict(Counter(r.get("workflow") for r in fusion)),
        "accepted": sum(r.get("accepted") is True for r in fusion),
        "not_accepted": sum(r.get("accepted") is False for r in fusion),
        "scores": dict(Counter(r["judge_score"] for r in fusion if r.get("judge_score") is not None)),
        "reviewer_usd": round(sum(float(v.get("cost_usd") or 0) for r in fusion for v in r.get("reviewers", [])), 6),
        "trials_with_workflow": sum(s is not None and any(r.get("session") == s for r in fusion) for s in sessions),
    }


def report(args):
    creds = None if args.offline else omr_langfuse.load_credentials()
    group_file = args.runs / "groups.json"
    groups = json.loads(group_file.read_text()) if group_file.exists() else {}
    arms = args.arms.split(",")
    tasks = list(groups)
    for arm in arms:
        for job in sorted((args.runs / "jobs" / arm).glob("*")):
            if job.is_dir() and job.name not in tasks:
                tasks.append(job.name)
    result = {
        "benchmark": "terminal-bench@2.0 long tasks (Harbor verifiers)",
        "tasks": tasks,
        # Percentages only: the credit balance stays in the local run files.
        "quota": {
            k: {
                n: v
                for n, v in json.loads((args.runs / f"quota-{k}.json").read_text()).items()
                if n == "at" or n.endswith("used-percent")
            }
            for k in ("before", "after")
            if (args.runs / f"quota-{k}.json").exists()
        },
        "arms": {},
    }
    print("| Bras | Résolus | Coût total $ | $/essai | Requêtes |")
    print("|---|---:|---:|---:|---:|")
    for arm in arms:
        rows, meta, fusion, sessions = arm_rows(args.runs, arm, groups, creds)
        summary = aggregate(rows, groups, tasks)
        if arm.startswith("fusion-"):
            summary["fusion"] = fusion_stats(fusion, sessions)
        result["arms"][arm] = {"summary": summary, "langfuse": meta, "trials": rows}
        mean = summary["mean_usd"]
        print(
            f"| {arm} | {summary['solved']}/{summary['trials']} | {summary['usd']:.4f} | {mean:.4f} | {summary['requests']} |"
            if mean is not None
            else f"| {arm} | 0/0 | 0.0000 | — | 0 |"
        )
    for task in tasks:
        print(task + ": " + ", ".join(f"{arm} {result['arms'][arm]['summary']['tasks'][task]}" for arm in arms))
    args.out.write_text(json.dumps(result, indent=1) + "\n")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("drive")
    d.add_argument("runs", type=Path)
    d.add_argument("--dataset", type=Path, required=True)
    d.add_argument("--tasks", type=Path, required=True)
    d.add_argument("--arms", required=True)
    r = sub.add_parser("report")
    r.add_argument("runs", type=Path)
    r.add_argument("out", type=Path)
    r.add_argument("--arms", required=True)
    r.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    {"drive": drive, "report": report}[args.command](args)


if __name__ == "__main__":
    main()
