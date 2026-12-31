#!/usr/bin/env python3
"""SWE-bench Verified by human-time tier: Luna, Terra and Sol through the headless OMR engine (tbench.py).

    python3 swebench.py select DATASET_DIR OUT.txt [--seed 20261123]
    python3 swebench.py drive RUNS --dataset DATASET_DIR --tasks swebench-tiers.txt [--arms luna,terra,sol]  # name<TAB>tier lines
    python3 swebench.py report RUNS OUT.json [--arms luna,terra,sol]
    python3 swebench.py delegation RUNS OUT.json [--arm sol-terra] [--baseline FILE] [--tasks FILE]

DATASET_DIR is `harbor download swebench-verified@1.0`; each task.toml carries SWE-bench's `difficulty`, the
annotators' estimate of the time a human needs for the fix. select draws 15 `<15 min fix` and 15 `15 min - 1 hour`
tasks with a fixed seed and keeps every `1-4 hours` and `>4 hours` task.

drive runs one task at a time, tiers interleaved, so a partial run still covers every tier: for each arm one
`tbench.py run` job with 2 attempts, as many containers at once as RUNS/concurrency says (default 1, read before
each job so it can be raised during a run; at most 2), receipts exported to Langfuse
environment `omr-swev-ARM`, then the task's SWE-bench and Harbor images are removed, dangling images and build cache pruned. It
resumes where it stopped (finished jobs are kept; an interrupted job, or one with a cancelled trial or a trial whose environment never built, is moved to RUNS/aborted/ and run again). Before each job it
checks Docker's disk (DOCKER_DISK): past MAX_USED_GB used (OMR_MAX_USED_GB, default 240) it writes RUNS/STOPPED-disk and exits 3. Run it under `sg docker -c`, with
release_cache.py up.
The subscription quota is read before the first job and after the last (quota-before.json, quota-after.json).
`drive --arms sol-terra` runs the tool-delegation arm (Langfuse environment `omr-swev-sol-terra`).

report scores every trial (Harbor verifier reward 1.0), prices it from Langfuse, and gives per tier and arm the
solve rate and the mean cost per trial, plus two lists: tasks Luna solved in both attempts, and tasks Sol solved
in both attempts while Terra solved neither.
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))
TIERS = ("<15 min fix", "15 min - 1 hour", "1-4 hours", ">4 hours")
SAMPLED = {"<15 min fix": 15, "15 min - 1 hour": 15}  # the other tiers are taken whole
ATTEMPTS = 2
DOCKER_DISK = os.environ.get("OMR_DOCKER_DISK", "/")  # filesystem that holds the Docker data-root
MAX_USED_GB = float(
    os.environ.get("OMR_MAX_USED_GB", "240")
)  # drive stops before a job past this much used on DOCKER_DISK


def tier(task_dir):
    return tomllib.loads((task_dir / "task.toml").read_text())["metadata"]["difficulty"]


def read_list(path):
    return [line.split("\t") for line in path.read_text().splitlines() if line.strip()]


def select(args):
    by_tier = {t: [] for t in TIERS}
    for task in sorted(args.dataset.iterdir()):
        if (task / "task.toml").exists():
            by_tier[tier(task)].append(task.name)
    rng = random.Random(args.seed)
    chosen = []
    for t in TIERS:
        names = sorted(rng.sample(by_tier[t], SAMPLED[t])) if t in SAMPLED else by_tier[t]
        chosen += [(name, t) for name in names]
    args.out.write_text("".join(f"{name}\t{t}\n" for name, t in chosen))
    print(
        json.dumps({t: f"{sum(1 for _, x in chosen if x == t)} of {len(by_tier[t])}" for t in TIERS}),
        f"seed {args.seed} -> {args.out}",
    )


def interleaved(rows):
    """Hardest tier first, then one task per tier in turn."""
    queues = [[name for name, t in rows if t == tier_] for tier_ in reversed(TIERS)]
    order = []
    while any(queues):
        order += [q.pop(0) for q in queues if q]
    return order


def finished(job):
    """Both attempts ran to a verdict. A trial whose environment never built (registry timeout) or that was
    cancelled (run stopped from outside) says nothing about the model."""
    trials = [json.loads(t.read_text()).get("exception_info") or {} for t in job.glob("*/result.json")]
    no_verdict = any(
        e.get("exception_type") == "CancelledError"
        or "Docker compose command failed" in (e.get("exception_message") or "")
        for e in trials
    )
    return (job / "result.json").exists() and len(trials) >= ATTEMPTS and not no_verdict


def quota(path):
    if not path.exists():
        out = subprocess.run(
            [sys.executable, "-I", str(HERE / "quota.py")], capture_output=True, text=True, check=False
        )
        headers = json.loads(out.stdout) if out.returncode == 0 else {"error": out.stderr[-300:]}
        keep = {k: v for k, v in headers.items() if k.endswith("used-percent") or "window" in k or k == "error"}
        path.write_text(json.dumps({"at": datetime.now(UTC).isoformat(), **keep}, indent=1) + "\n")


def concurrency(runs):
    path = runs / "concurrency"
    return max(1, min(ATTEMPTS, int(path.read_text()))) if path.exists() else 1


def base_image(task_dir):
    match = re.search(r"^FROM\s+(\S+)", (task_dir / "environment" / "Dockerfile").read_text(), re.MULTILINE)
    return match.group(1) if match else None


def remove_images(task_dir):
    """The task's SWE-bench base image and Harbor's compose build `<task>__<session>__env-main` (in case Harbor left
    it), then dangling layers."""
    built = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}"], capture_output=True, text=True, check=False
    ).stdout.split()
    task = task_dir.name.lower()
    images = [
        i
        for i in [base_image(task_dir)] + [b for b in built if b.startswith(task + "__") and b.endswith("__env-main")]
        if i
    ]
    if images:
        subprocess.run(["docker", "rmi", *images], capture_output=True, check=False)
    subprocess.run(["docker", "image", "prune", "-f"], capture_output=True, check=False)
    # Harbor builds each task with the legacy builder; its cache kept ~1 GB per task that `docker system df` hid
    subprocess.run(["docker", "builder", "prune", "-f"], capture_output=True, check=False)


def export(state, arm, creds):
    """Send the job's receipts to Langfuse. A Langfuse error does not stop the run: the offset file keeps what is
    still pending, and report sends it again."""
    import omr_langfuse

    receipts = state / "receipts.jsonl"
    if not receipts.exists():
        return None
    for batch_size in (40, 1):
        try:
            return omr_langfuse.export(str(receipts), creds, environment=f"omr-swev-{arm}", batch_size=batch_size)
        except omr_langfuse.LangfuseError as error:
            failure = str(error)[:120]
            time.sleep(30)
    return {"langfuse_error": failure}


def drive(args):
    import omr_langfuse

    creds = omr_langfuse.load_credentials()
    args.runs.mkdir(parents=True, exist_ok=True)
    quota(args.runs / "quota-before.json")
    rows = read_list(args.tasks)
    for name in interleaved(rows):
        for arm in args.arms.split(","):
            job = args.runs / "jobs" / arm / name
            if finished(job):
                continue
            used_gb = shutil.disk_usage(DOCKER_DISK).used / 2**30
            if used_gb > MAX_USED_GB:
                note = (
                    f"[{datetime.now():%H:%M}] stop before {arm} {name}: {DOCKER_DISK} has {used_gb:.0f} GB used"
                    f" (> {MAX_USED_GB})"
                )
                (args.runs / "STOPPED-disk").write_text(note + "\n")
                print(note, flush=True)
                sys.exit(3)
            if job.exists():
                aborted = args.runs / "aborted" / arm
                aborted.mkdir(parents=True, exist_ok=True)
                job.rename(aborted / f"{name}-{int(time.time())}")
            state = args.runs / "state" / arm / name
            shutil.rmtree(state, ignore_errors=True)  # a reused engine state refuses its new configuration
            listing = args.runs / "lists" / f"{name}.txt"
            listing.parent.mkdir(exist_ok=True)
            listing.write_text(name + "\n")
            print(f"[{datetime.now():%H:%M}] {arm} {name}", flush=True)
            subprocess.run(
                [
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
                    name,
                    "--attempts",
                    str(ATTEMPTS),
                    "-n",
                    str(concurrency(args.runs)),
                ],
                check=False,
            )
            print(" ", export(state, arm, creds), flush=True)
        remove_images(args.dataset / name)
    quota(args.runs / "quota-after.json")


def cached_share(codex):
    """Share of Codex input tokens read from the prompt cache over the trial (shows the engine kept the cache)."""
    total = cached = 0
    for line in codex.read_text().splitlines() if codex.exists() else []:
        if '"turn.completed"' in line:
            usage = json.loads(line)["usage"]
            total, cached = total + usage["input_tokens"], cached + usage["cached_input_tokens"]
    return round(cached / total, 2) if total else None


def back_to_sol(upstreams):
    return sum(bool(a) and "-sol" not in a and bool(b) and "-sol" in b for a, b in zip(upstreams, upstreams[1:]))  # noqa: RUF007 -- retain slicing semantics for the supplied sequence


def receipt_stats(receipts, models):
    receipts = sorted(receipts, key=lambda r: r.get("timestamp") or "")
    upstreams = [models.get(r["route"], {}).get("upstream", r.get("model_observed")) for r in receipts]
    reasons = Counter(str(r.get("reason") if r.get("reason") is not None else "none") for r in receipts)
    return back_to_sol(upstreams), dict(reasons)


def arm_rows(runs, arm, tiers, creds):
    import tbench_report

    import omr_langfuse

    rows, receipts, models = [], [], {}
    for job in sorted((runs / "jobs" / arm).iterdir()):
        if not finished(job):
            continue
        state = runs / "state" / arm / job.name
        export(state, arm, creds)
        config = json.loads((state / "config.json").read_text())
        config = config.get("config", config)
        models.update({m["id"]: m for c in config["connections"] for m in c["models"]})
        if (state / "receipts.jsonl").exists():
            receipts += [json.loads(line) for line in (state / "receipts.jsonl").read_text().splitlines()]
        for r, path in zip(tbench_report.trials(job), sorted(job.glob("*/result.json"))):
            rows.append(
                dict(
                    r,
                    tier=tiers[r["task"]],
                    started_at=r["window"][0][:16],
                    cached_input=cached_share(path.parent / "agent" / "codex.txt"),
                )
            )
    by_session = {}
    for receipt in receipts:
        by_session.setdefault(receipt.get("session"), []).append(receipt)
    for row in rows:
        row["back_to_sol"], row["reasons"] = receipt_stats(by_session.get(row["session"], []), models)
    since = min(r["window"][0] for r in rows).replace("+00:00", "Z")
    until = max(r["window"][1] for r in rows).replace("+00:00", "Z")
    generations = {g["id"]: g for g in omr_langfuse.fetch_generations(creds, since, until, f"omr-swev-{arm}")}
    missing, orphans = tbench_report.attach_costs(rows, receipts, models, generations)
    return rows, {
        "langfuse_environment": f"omr-swev-{arm}",
        "window": [since, until],
        "receipts_not_in_langfuse": missing,
        "receipts_without_trial": orphans,
    }


def summary(rows):
    trials = len(rows)
    return {
        "trials": trials,
        "solved": sum(r["solved"] for r in rows),
        "solve_rate": round(sum(r["solved"] for r in rows) / trials, 3) if trials else None,
        "mean_usd": round(sum(r["usd"] for r in rows) / trials, 4) if trials else None,
        "usd": round(sum(r["usd"] for r in rows), 4),
        "requests": sum(r["requests"] for r in rows),
        "exceptions": dict(Counter(r["exception"] for r in rows if r["exception"])),
    }


def report(args):
    import omr_langfuse

    creds = omr_langfuse.load_credentials()
    tiers = {name: t for name, t in read_list(HERE / "swebench-tiers.txt")}
    arms, meta = {}, {}
    for arm in args.arms.split(","):
        arms[arm], meta[arm] = arm_rows(args.runs, arm, tiers, creds)
    complete = set.intersection(
        *({r["task"] for r in rows if sum(x["task"] == r["task"] for x in rows) >= ATTEMPTS} for rows in arms.values())
    )
    per_task = {}
    for arm, rows in arms.items():
        for r in rows:
            if r["task"] in complete:
                per_task.setdefault(r["task"], {"tier": tiers[r["task"]]}).setdefault(arm, []).append(
                    {
                        k: r[k]
                        for k in (
                            "started_at",
                            "solved",
                            "usd",
                            "requests",
                            "cached_input",
                            "exception",
                            "agent_seconds",
                        )
                    }
                )
    table = {
        t: {arm: summary([r for r in rows if r["tier"] == t and r["task"] in complete]) for arm, rows in arms.items()}
        for t in TIERS
    }
    table["all"] = {arm: summary([r for r in rows if r["task"] in complete]) for arm, rows in arms.items()}
    wins = lambda task, arm: sum(x["solved"] for x in per_task[task].get(arm, []))
    luna_enough = sorted(t for t in per_task if wins(t, "luna") == ATTEMPTS)
    sol_only = sorted(t for t in per_task if wins(t, "sol") == ATTEMPTS and wins(t, "terra") == 0)
    quota_files = {
        k: json.loads((args.runs / f"quota-{k}.json").read_text())
        for k in ("before", "after")
        if (args.runs / f"quota-{k}.json").exists()
    }
    result = {
        "benchmark": "swebench-verified@1.0 (Harbor verifiers), human-time tiers from SWE-bench `difficulty`",
        "attempts_per_arm": ATTEMPTS,
        "tasks_complete": len(complete),
        "tasks_listed": len(tiers),
        "quota": quota_files,
        "langfuse": meta,
        "by_tier": table,
        "luna_enough": luna_enough,
        "sol_only": sol_only,
        "tasks": dict(sorted(per_task.items())),
    }
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    (HERE / "swebench-luna-enough.txt").write_text("".join(t + "\n" for t in luna_enough))
    (HERE / "swebench-sol-only.txt").write_text("".join(t + "\n" for t in sol_only))
    print(
        json.dumps(
            {
                "tasks_complete": len(complete),
                "by_tier": {
                    t: {a: (v["solved"], v["trials"], v["mean_usd"]) for a, v in arms_.items()}
                    for t, arms_ in table.items()
                },
                "luna_enough": len(luna_enough),
                "sol_only": len(sol_only),
            },
            indent=1,
        )
    )


def delegation_data(baseline, rows, tiers, selected, arm):
    fields = (
        "started_at",
        "solved",
        "usd",
        "requests",
        "requests_by_model",
        "back_to_sol",
        "reasons",
        "cached_input",
        "exception",
        "agent_seconds",
    )
    tasks = {}
    for row in rows:
        task = row["task"]
        if task not in selected or task not in baseline:
            continue
        entry = tasks.setdefault(task, {"tier": tiers[task], "sol": baseline[task]["sol"], arm: []})
        trial = {k: row[k] for k in fields}
        terra = sum(n for model, n in row["requests_by_model"].items() if model and "-terra" in model)
        trial["terra_share"] = round(terra / row["requests"], 2) if row["requests"] else None
        entry[arm].append(trial)
    tasks = dict(sorted(tasks.items()))
    totals = {}
    for side in ("sol", arm):
        trials = [trial for task in tasks.values() for trial in task[side]]
        usd = sum(t["usd"] for t in trials)
        total = {
            "trials": len(trials),
            "solved": sum(t["solved"] for t in trials),
            "usd": round(usd, 4),
            "mean_usd": round(usd / len(trials), 4) if trials else None,
        }
        if side == arm:
            requests = sum(t["requests"] for t in trials)
            terra = sum(n for t in trials for model, n in t["requests_by_model"].items() if model and "-terra" in model)
            total.update(requests=requests, terra_share=round(terra / requests, 2) if requests else None)
        totals[side] = total
    return tasks, totals


def delegation(args):
    import omr_langfuse
    from tools import results

    campaign, rows = results.load(args.baseline)
    baseline = {"quota": campaign["quota"], "tasks": {}}
    for row in results.counted(rows):
        if row["arm"] != "sol":
            continue
        task = baseline["tasks"].setdefault(row["task"], {"sol": []})
        task["sol"].append(
            {
                "started_at": row["started_at"][:16] if row["started_at"] else None,
                "solved": row["solved"],
                "usd": row["usd"],
                "requests": row["requests"],
                "cached_input": row["details"].get("cached_input"),
                "exception": row["error"],
                "agent_seconds": row["duration_s"],
            }
        )
    tiers = {name: t for name, t in read_list(HERE / "swebench-tiers.txt")}
    selected = {line.split("\t")[0] for line in args.tasks.read_text().splitlines() if line.strip()}
    rows, meta = arm_rows(args.runs, args.arm, tiers, omr_langfuse.load_credentials())
    tasks, totals = delegation_data(baseline["tasks"], rows, tiers, selected, args.arm)
    quota_files = {
        k: json.loads((args.runs / f"quota-{k}.json").read_text())
        for k in ("before", "after")
        if (args.runs / f"quota-{k}.json").exists()
    }
    result = {
        "benchmark": "swebench-verified@1.0 (Harbor verifiers), human-time tiers from SWE-bench `difficulty`",
        "arm": args.arm,
        "langfuse": meta,
        "quota": {"baseline": baseline["quota"], "run": quota_files},
        "tasks": tasks,
        "totals": totals,
    }
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    for name, task in tasks.items():
        print(
            name,
            " ".join(
                f"{side}: {sum(t['solved'] for t in task[side])}/{len(task[side])} "
                f"mean ${sum(t['usd'] for t in task[side]) / len(task[side]):.4f}"
                if task[side]
                else f"{side}: 0/0 mean n/a"
                for side in ("sol", args.arm)
            ),
        )


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("select")
    s.add_argument("dataset", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--seed", type=int, default=20261123)
    d = sub.add_parser("drive")
    d.add_argument("runs", type=Path)
    d.add_argument("--dataset", type=Path, required=True)
    d.add_argument("--tasks", type=Path, required=True)
    d.add_argument("--arms", default="luna,terra,sol")
    r = sub.add_parser("report")
    r.add_argument("runs", type=Path)
    r.add_argument("out", type=Path)
    r.add_argument("--arms", default="luna,terra,sol")
    g = sub.add_parser("delegation")
    g.add_argument("runs", type=Path)
    g.add_argument("out", type=Path)
    g.add_argument("--arm", default="sol-terra")
    g.add_argument("--baseline", type=Path, default=REPO / "results/swebench/2026-11-23__tiers")
    g.add_argument("--tasks", type=Path, default=HERE / "swebench-sol-only.txt")
    args = parser.parse_args()
    for name, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, name, value.resolve())
    {"select": select, "drive": drive, "report": report, "delegation": delegation}[args.command](args)


if __name__ == "__main__":
    main()
