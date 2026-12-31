#!/usr/bin/env python3
"""Select, run and report seven-turn SWE-bench conversations."""

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import swebench
import tbench_report
from swebench_chat_logic import STEPS, attribute, commit_coherent

ARMS = "sol,omr-harness,terra-harness"
ARM_MIN_FREE_GB = float(os.environ.get("OMR_ARM_MIN_FREE_GB", "12"))  # free space needed before starting another arm


def select_tasks(sol_only, luna_enough, seed):
    easy = random.Random(seed).sample(sorted(luna_enough), 8)
    hard = list(sol_only)
    rows = []
    for i in range(max(len(hard), len(easy))):
        if i < len(hard):
            rows.append((hard[i], "sol-only"))
        if i < len(easy):
            rows.append((easy[i], "easy"))
    return rows


def select(args):
    hard = [r[0] for r in swebench.read_list(HERE / "swebench-sol-only.txt")]
    easy = [r[0] for r in swebench.read_list(HERE / "swebench-luna-enough.txt")]
    rows = select_tasks(hard, easy, args.seed)
    missing = [name for name, _ in rows if not (args.dataset / name / "task.toml").exists()]
    if missing:
        raise ValueError("Missing tasks: " + ", ".join(missing))
    args.out.write_text("".join(f"{name}\t{group}\n" for name, group in rows))
    print(json.dumps({"selected": len(rows)}))


def export(state, arm, creds):
    import omr_langfuse

    path = state / "receipts.jsonl"
    if not path.exists():
        return None
    for size in (40, 1):
        try:
            return omr_langfuse.export(str(path), creds, environment=f"omr-swechat-{arm}", batch_size=size)
        except omr_langfuse.LangfuseError as error:
            failure = str(error)[:120]
            time.sleep(30)
    return {"langfuse_error": failure}


def settle_disk(limit=900):
    """When the disk is tight, wait until a just-started arm has built its image (free space stops falling)."""
    free = lambda: shutil.disk_usage(swebench.DOCKER_DISK).free / 2**30
    start, last = time.time(), free()
    if last >= 2 * ARM_MIN_FREE_GB:
        return
    time.sleep(60)
    while time.time() - start < limit:
        now = free()
        if last - now < 0.3:
            return
        last = now
        time.sleep(30)


def drive(args):
    import omr_langfuse

    creds = omr_langfuse.load_credentials()
    args.runs.mkdir(parents=True, exist_ok=True)
    swebench.quota(args.runs / "quota-before.json")
    for name, group in swebench.read_list(args.tasks):
        used = shutil.disk_usage(swebench.DOCKER_DISK).used / 2**30
        if used > swebench.MAX_USED_GB:
            note = f"stop before {name}: {used:.0f} GB used"
            (args.runs / "STOPPED-disk").write_text(note + "\n")
            raise SystemExit(note)
        listing = args.runs / "lists" / (name + ".txt")
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_text(name + "\n")
        running = []
        for arm in args.arms.split(","):
            job = args.runs / "jobs" / arm / name
            if swebench.finished(job):
                continue
            if job.exists():
                aborted = args.runs / "aborted" / arm
                aborted.mkdir(parents=True, exist_ok=True)
                job.rename(aborted / f"{name}-{time.time_ns()}")
            # Each arm builds its own task image (matplotlib: 7 GB); start the next one only when the disk has room.
            while (
                any(p.poll() is None for _, _, p in running)
                and shutil.disk_usage(swebench.DOCKER_DISK).free / 2**30 < ARM_MIN_FREE_GB
            ):
                time.sleep(30)
            state = args.runs / "state" / arm / name
            shutil.rmtree(state, ignore_errors=True)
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
                name,
                "--attempts",
                "2",
                "-n",
                str(swebench.concurrency(args.runs)),
                "--agent",
                "chat_agent:OmrConversationContextMode" if arm == "omr-ctxmode" else "chat_agent:OmrConversation",
                "--reasoning-effort",
                "high",
                "--agent-timeout-multiplier",
                "2",
            ]
            running.append((arm, state, subprocess.Popen(command)))
            settle_disk()
        for arm, state, process in running:
            print(name, arm, "exit", process.wait(), "export", export(state, arm, creds), flush=True)
        swebench.remove_images(args.dataset / name)
    swebench.quota(args.runs / "quota-after.json")


def rescore_commit(steps):
    """Apply the current commit_coherent rule to the recorded subject: the first runs used a stricter rule."""
    commit = next((s for s in steps if s["kind"] == "commit" and "subject" in s.get("control", {})), None)
    if commit and steps[0]["kind"] == "discuss":
        c = commit["control"]
        problem = steps[0]["message"].split("\n\nAvant de toucher au code")[0]
        c["coherent"] = commit_coherent(c["subject"], c["changed_paths"], problem)
        commit["ok"] = all(c[k] for k in ("committed", "clean", "coherent", "python_changed"))


JEV_INPUT_PRICE = 0.042e-06  # $ per input token, jev-1.13.0 standard rate; output tokens are free


def fill_costs(generations, receipts, models):
    """Price receipts Langfuse lacks (failed export) with Langfuse's own price table; returns (generations, count)."""
    import omr_langfuse

    filled, priced = dict(generations), 0
    for r in receipts:
        key = omr_langfuse._hex(r["request_id"], 16)
        model = omr_langfuse.find_model(models, r.get("model_observed") or r.get("model_requested") or "")
        if key in filled or not r.get("usage") or model is None:
            continue
        cost, missing = omr_langfuse.baseline_cost(omr_langfuse.usage_details(r["usage"]), model)
        if not missing:
            filled[key] = {"id": key, "totalCost": cost, "priced_from_table": True}
            priced += 1
    return filled, priced


def decision_cost(receipts):
    """Tokens and dollars of the remote decisions (Jev) behind these receipts."""
    usages = [r["decision_usage"] for r in receipts if r.get("decision_usage")]
    tokens_in = sum(u.get("input_tokens", 0) for u in usages)
    return {
        "decisions": len(usages),
        "input_tokens": tokens_in,
        "output_tokens": sum(u.get("output_tokens", 0) for u in usages),
        "usd": tokens_in * JEV_INPUT_PRICE,
    }


def offline_models():
    return json.loads((HERE / "codex-prices.json").read_text())["models"]


def arm_rows(runs, arm, groups, creds):
    """creds None = offline: no export, no Langfuse read, every receipt priced from codex-prices.json."""
    import omr_langfuse

    rows, receipts, models, fusion_rows = [], [], {}, []
    for job in sorted((runs / "jobs" / arm).glob("*")):
        if not swebench.finished(job):
            continue
        state = runs / "state" / arm / job.name
        if creds is not None:
            export(state, arm, creds)
        config = json.loads((state / "config.json").read_text())
        config = config.get("config", config)
        models.update({m["id"]: m for c in config["connections"] for m in c["models"]})
        path = state / "fusion.jsonl"
        if path.exists():
            fusion_rows += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        path = state / "receipts.jsonl"
        if path.exists():
            receipts += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        for row, path in zip(tbench_report.trials(job), sorted(job.glob("*/result.json"))):
            conversation = path.parent / "agent" / "conversation.json"
            row.update(
                group=groups.get(row["task"]),
                conversation=json.loads(conversation.read_text()) if conversation.exists() else {"steps": []},
            )
            rescore_commit(row["conversation"]["steps"])
            rows.append(row)
    if not rows:
        return [], {}
    since = min(r["window"][0] for r in rows).replace("+00:00", "Z")
    until = max(r["window"][1] for r in rows).replace("+00:00", "Z")
    generations = (
        {g["id"]: g for g in omr_langfuse.fetch_generations(creds, since, until, f"omr-swechat-{arm}")}
        if creds is not None
        else {}
    )
    table = omr_langfuse.list_models(creds) if creds is not None else offline_models()
    generations, priced_from_table = fill_costs(generations, receipts, table)
    for row in rows:
        session_receipts = [r for r in receipts if row["session"] is not None and r.get("session") == row["session"]]
        steps = row["conversation"]["steps"]
        for step, assigned in zip(steps, attribute(session_receipts, steps)):
            assigned.sort(
                key=lambda r: datetime.fromisoformat(r["ts"]) - timedelta(milliseconds=r.get("elapsed_ms") or 0)
            )
            first = assigned[0] if assigned else None
            step["requests"] = len(assigned)
            step["usd"] = sum(
                (generations.get(omr_langfuse._hex(r["request_id"], 16)) or {}).get("totalCost") or 0 for r in assigned
            )
            step["models"] = list(dict.fromkeys(tbench_report.label(r, models) for r in assigned))
            step["decision"] = (
                {
                    "model": tbench_report.label(first, models),
                    **{
                        k: first.get(k)
                        for k in ("reason", "decision_score", "required_quality", "conversation_level", "new_task")
                    },
                }
                if first
                else None
            )
    reviewer_costs = [
        sum(
            float(r.get("cost_usd") or 0)
            for f in fusion_rows
            if row["session"] is not None and f.get("session") == row["session"]
            for r in f.get("reviewers", [])
        )
        for row in rows
    ]
    missing, orphans = tbench_report.attach_costs(rows, receipts, models, generations)
    for row, cost in zip(rows, reviewer_costs):
        row["reviewer_usd"] = round(cost, 6)
        row["usd"] = round(row["usd"] + cost, 6)
    return rows, {
        "window": [since, until],
        "receipts_not_in_langfuse": priced_from_table + missing,
        "priced_from_table": priced_from_table,
        "unpriced": missing,
        "receipts_without_trial": orphans,
        **({"jev_decisions": decision_cost(receipts)} if "jev" in arm else {}),
    }


def aggregate(rows):
    def counts(subset):
        steps = [s for r in subset for s in r["conversation"]["steps"]]
        return {
            "trials": len(subset),
            "solved": sum(r["solved"] for r in subset),
            "go_solved": sum(bool(s.get("ok")) for s in steps if s["kind"] == "go"),
            "steps_ok": {kind: sum(bool(s.get("ok")) for s in steps if s["kind"] == kind) for kind in STEPS},
            "usd": round(sum(r["usd"] for r in subset), 6),
            "mean_usd": round(sum(r["usd"] for r in subset) / len(subset), 6) if subset else None,
            "requests": sum(r["requests"] for r in subset),
        }

    total = counts(rows)
    total["groups"] = {group: counts([r for r in rows if r["group"] == group]) for group in ("sol-only", "easy")}
    total["first_models"] = {
        kind: dict(
            Counter(
                s["decision"]["model"]
                for r in rows
                for s in r["conversation"]["steps"]
                if s["kind"] == kind and s.get("decision")
            )
        )
        for kind in STEPS
    }
    return total


def fusion_stats(runs, arm):
    """Privacy-safe workflow counts and reviewer costs from completed jobs."""
    rows = [
        json.loads(line)
        for job in sorted((runs / "jobs" / arm).glob("*"))
        if swebench.finished(job)
        for path in [runs / "state" / arm / job.name / "fusion.jsonl"]
        if path.exists()
        for line in path.read_text().splitlines()
        if line.strip()
    ]
    by_step = {}
    for row in rows:
        turn = row.get("turn", 0)
        kind = STEPS[turn - 1] if 0 < turn <= len(STEPS) else str(turn)
        entry = by_step.setdefault(kind, {"judged": 0, "not_accepted": 0})
        entry["judged"] += 1
        entry["not_accepted"] += row.get("accepted") is False
    return {
        "judged": len(rows),
        "workflows": dict(Counter(r.get("workflow") for r in rows)),
        "scores": dict(Counter(r["judge_score"] for r in rows if r.get("judge_score") is not None)),
        "reviewer_usd": sum(float(v.get("cost_usd") or 0) for r in rows for v in r.get("reviewers", [])),
        "by_step": by_step,
    }


def report(args):
    import omr_langfuse

    creds = None if args.offline else omr_langfuse.load_credentials()
    groups = {}
    # Preserve grouping independently of the per-task lists.
    group_file = args.runs / "groups.json"
    if group_file.exists():
        groups = json.loads(group_file.read_text())
    else:
        hard = {r[0] for r in swebench.read_list(HERE / "swebench-sol-only.txt")}
        groups = {
            job.name: ("sol-only" if job.name in hard else "easy")
            for job in (args.runs / "jobs" / args.arms.split(",")[0]).glob("*")
        }
    result = {
        "arms": {},
        "quota": {
            k: json.loads((args.runs / f"quota-{k}.json").read_text())
            for k in ("before", "after")
            if (args.runs / f"quota-{k}.json").exists()
        },
    }
    for arm in args.arms.split(","):
        rows, meta = arm_rows(args.runs, arm, groups, creds)
        result["arms"][arm] = {"summary": aggregate(rows), "langfuse": meta, "trials": rows}
        if arm.startswith("fusion-"):
            result["arms"][arm]["summary"]["fusion"] = fusion_stats(args.runs, arm)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({arm: value["summary"] for arm, value in result["arms"].items()}, indent=1))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("select")
    s.add_argument("dataset", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--seed", type=int, default=20261126)
    d = sub.add_parser("drive")
    d.add_argument("runs", type=Path)
    d.add_argument("--dataset", type=Path, required=True)
    d.add_argument("--tasks", type=Path, required=True)
    d.add_argument("--arms", default=ARMS)
    r = sub.add_parser("report")
    r.add_argument("runs", type=Path)
    r.add_argument("out", type=Path)
    r.add_argument("--arms", default=ARMS)
    r.add_argument("--offline", action="store_true", help="skip Langfuse; price receipts from codex-prices.json")
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.resolve())
    if args.command == "drive":
        args.runs.mkdir(parents=True, exist_ok=True)
        (args.runs / "groups.json").write_text(json.dumps(dict(swebench.read_list(args.tasks))))
    {"select": select, "drive": drive, "report": report}[args.command](args)


if __name__ == "__main__":
    main()
