#!/usr/bin/env python3
"""Compare Claude Code arms on SWE-bench Verified. Run under sg docker -c."""

import argparse
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.savings import claude_run as c

HERE = Path(__file__).resolve().parent
ARMS = ("haiku", "opus", "omr")
WRAPPER = """#!/bin/bash
[ -n "${OMR_BENCH_CONTAINER:-}" ] || exit 1
exec docker exec -i -w "$PWD" -e HOME=/tmp/home -e PATH=/opt/miniconda3/envs/testbed/bin:/opt/miniconda3/bin:/usr/local/bin:/usr/bin:/bin "$OMR_BENCH_CONTAINER" bash -c "$1"
"""
PROMPT = (
    "Fix the issue below in this repository (the current directory). Its Python environment is active in Bash; "
    "there is no network. Change the source code so the issue is solved; hidden tests will check the result.\n\n"
)
LOCK = threading.Lock()


def command(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, **kw)


def docker(*args, **kw):
    return command(["docker", *map(str, args)], **kw)


def append(path, row):
    with LOCK, path.open("a") as f:
        f.write(json.dumps(row) + "\n")


def completed(rows):
    return {(r["series"], r["arm"], r["task"]) for r in rows if isinstance(r.get("passed"), bool)}


def parse_quota(text):
    try:
        for line in text.splitlines():
            obj = json.loads(line)
            if obj.get("type") == "control_response":
                limits = obj["response"]["response"]["rate_limits"]["limits"]
                values = [x["percent"] for x in limits if "scope" in x and x["scope"] is None]
                if values and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 for v in values
                ):
                    return max(values)
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    raise ValueError("Unreadable subscription quota")


def quota():
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("ANTHROPIC_") and k not in ("CLAUDECODE", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
    }
    req = {"type": "control_request", "request_id": "u", "request": {"subtype": "get_usage", "skip_behaviors": True}}
    out = command(
        [
            "claude",
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--tools",
            "",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ],
        input=json.dumps(req) + "\n",
        text=True,
        env=env,
        timeout=60,
    )
    return parse_quota(out.stdout)


def extract(image, work):
    container = docker("create", image).stdout.decode().strip()
    try:
        docker("cp", f"{container}:/testbed", work)
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
        )
    return command(["git", "-c", "safe.directory=*", "rev-parse", "HEAD"], cwd=work, text=True).stdout.strip()


def collect(work, base, patch):
    git = ["git", "-c", "safe.directory=*", "-c", "core.fileMode=false"]
    command(git + ["add", "-A", "--", ".", ":(exclude)**/__pycache__/**", ":(exclude)**/*.pyc"], cwd=work)
    patch.write_bytes(command(git + ["diff", "--cached", "--binary", base], cwd=work).stdout)


def verdict(image, tests, patch, timeout=3000):
    """Fresh root container, network enabled; missing reward is infrastructure failure."""
    error = "missing reward"
    start = time.monotonic()
    for _ in range(3):
        name = "omr-claude-verify-" + uuid.uuid4().hex
        try:
            docker(
                "run",
                "-d",
                "--rm",
                "--name",
                name,
                "--memory",
                "4g",
                "-v",
                f"{tests.resolve()}:/tests:ro",
                image,
                "sleep",
                "infinity",
                timeout=120,
            )
            docker("exec", name, "mkdir", "-p", "/logs/verifier", timeout=60)
            if patch.stat().st_size:
                docker("cp", patch, f"{name}:/tmp/agent.diff", timeout=120)
                docker("exec", "-w", "/testbed", name, "git", "apply", "/tmp/agent.diff", timeout=120)
            try:
                subprocess.run(
                    ["docker", "exec", name, "bash", "/tests/test.sh"],
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                # A patch that hangs the tests is a failure, not a trial to drop.
                return False, "tests timed out", round(time.monotonic() - start, 1)
            reward = docker("exec", name, "cat", "/logs/verifier/reward.txt", timeout=60).stdout.decode().strip()
            report = docker("exec", name, "cat", "/logs/verifier/report.json", timeout=60).stdout
            if not isinstance(json.loads(report), dict):
                raise ValueError("invalid verifier report")  # noqa: TRY004 -- malformed verifier output is a value error
            if reward not in ("0", "0.0", "1", "1.0"):
                raise ValueError("invalid reward")
            return float(reward) == 1, None, round(time.monotonic() - start, 1)
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            error = type(exc).__name__
        finally:
            subprocess.run(
                ["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
            )
    return None, error, round(time.monotonic() - start, 1)


def trial(root, task, group, image, arm, series, port, timeout, wrapper, direct=None):
    session = str(uuid.uuid4())
    workroot = root / "work" / session
    work, tmp = workroot / "testbed", workroot / "tmp"
    workroot.mkdir(parents=True)
    tmp.mkdir()
    name = "omr-claude-" + session
    patch = root / "patches" / (session + ".diff")
    try:
        prompt = PROMPT + (task / "instruction.md").read_text().strip()
        if len(prompt.encode()) > 14000:
            raise ValueError("Prompt exceeds 14000 bytes")
        base = extract(image, work)
        docker(
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "--network",
            "none",
            "-u",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            "4g",
            "--cpus",
            "2",
            "-v",
            f"{work}:/testbed",
            "-v",
            f"{work}:{work}",
            "-v",
            f"{tmp}:{tmp}",
            "--tmpfs",
            "/tmp:exec",
            image,
            "sleep",
            "infinity",
            timeout=120,
        )
        env = direct.direct_env() if direct else c.child_env(port, session)
        env.update(
            OMR_BENCH_CONTAINER=name,
            CLAUDE_CODE_SHELL_PREFIX=str(wrapper),
            CLAUDE_CODE_DISABLE_IN_PROCESS_SHELL_READS="1",
            TMPDIR=str(tmp),
            CLAUDE_CODE_TMPDIR=str(tmp),
        )
        started = datetime.datetime.now(datetime.UTC).isoformat()
        t0 = time.monotonic()
        cmd = (
            direct.claude_command(arm, prompt)
            if direct
            else [
                "claude",
                "-p",
                prompt,
                "--model",
                "open-model-router",
                "--safe-mode",
                "--strict-mcp-config",
                "--no-session-persistence",
                "--output-format",
                "json",
                "--permission-mode",
                "acceptEdits",
                "--tools",
                "Bash,Read,Edit,Write,Glob,Grep",
                "--allowedTools",
                "Bash",
            ]
        )
        proc = subprocess.Popen(
            cmd,
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout, _ = proc.communicate(timeout=timeout)
            agent = f"exit {proc.returncode}"
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, _ = proc.communicate()
            agent = "timeout"
        seconds = round(time.monotonic() - t0, 1)
        if direct:
            (root / "streams").mkdir(exist_ok=True, mode=0o700)
            (root / "streams" / (session + ".jsonl")).write_bytes(stdout)
        try:
            data = (
                direct.telemetry([json.loads(line) for line in stdout.splitlines() if line.strip()], arm)
                if direct
                else json.loads(stdout)
            )
            if not isinstance(data, dict):
                data = {}
        except (ValueError, KeyError, TypeError):
            data = {}
        usage = data.get("modelUsage") or {}
        row = {
            "task": task.name,
            "group": group,
            "arm": arm,
            "series": series,
            "session": session,
            "agent": agent,
            "seconds": seconds,
            "started": started,
            "turns": data.get("num_turns"),
            "cost_reported": data.get("total_cost_usd"),
            "cache_write_1h": sum(v.get("cacheCreationEphemeral1hInputTokens", 0) or 0 for v in usage.values()),
            "cache_write_5m": sum(v.get("cacheCreationEphemeral5mInputTokens", 0) or 0 for v in usage.values()),
        }
        collect(work, base, patch)
        row["patch_bytes"] = patch.stat().st_size
        receipts = (
            [r for r in c.read_rows(root / f"receipts-{arm}.jsonl") if r.get("session") == session]
            if not direct
            else []
        )
        if direct and data:
            row.update(
                {
                    k: data[k]
                    for k in (
                        "reader_check",
                        "usd",
                        "usd_by_model",
                        "requests_by_model",
                        "child_requests",
                        "delegations",
                        "reader_delegations",
                        "tokens_by_model",
                    )
                }
            )
            row["reader_deviations"] = data.get("reader_deviations", 0)
        if (direct and (not data or agent != "exit 0")) or (
            not direct and (not receipts or (data.get("is_error") and data.get("api_error_status") is not None))
        ):
            row.update(passed=None, verdict_error="api error or missing receipt")
        else:
            row["passed"], row["verdict_error"], row["verify_seconds"] = verdict(image, task / "tests", patch)
        return row
    finally:
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        shutil.rmtree(workroot, ignore_errors=True)


def run(args, direct=None):
    root = args.runs.resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / "patches").mkdir(exist_ok=True)
    wrapper = root / "shell-wrapper.sh"
    wrapper.write_text(WRAPPER)
    wrapper.chmod(0o700)
    tasks = []
    for line in args.tasks.read_text().splitlines():
        if line.strip():
            name, group = line.split("\t")
            if group not in ("easy", "sol-only") or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
                raise ValueError("Invalid task list")
            tasks.append((name, group))
    arms = tuple(args.arms.split(","))
    if not tasks or len(set(arms)) != len(arms) or any(a not in (direct.ARMS if direct else ARMS) for a in arms):
        raise ValueError("Invalid tasks or arms")
    done = completed(c.read_rows(root / "runs.jsonl"))
    gateways = {}
    stop = None
    last_quota = 0
    cached = None
    aborted = 0
    docker_root = docker("info", "-f", "{{.DockerRootDir}}", text=True, timeout=60).stdout.strip()

    def guard():
        nonlocal cached, last_quota
        if shutil.disk_usage(docker_root).free / 2**30 < args.min_free_gb:
            return "Docker filesystem below minimum free space"
        if time.monotonic() - last_quota >= 300 or cached is None:
            try:
                cached = quota()
                last_quota = time.monotonic()
                append(root / "quota.jsonl", {"at": datetime.datetime.now(datetime.UTC).isoformat(), "percent": cached})
            except (subprocess.SubprocessError, OSError, ValueError):
                return "Subscription quota unreadable"
        if cached >= args.stop_at:
            return "Subscription quota threshold reached"
        return None

    try:
        if not direct:
            for arm in arms:
                gateways[arm] = c.start_gateway(
                    arm, root, args.weights.resolve(), effort="medium" if arm == "haiku" else None
                )
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            for i, (name, group) in enumerate(tasks):
                jobs = []
                for series in range(1, args.series + 1):
                    shift = (i + series) % len(arms)
                    jobs.extend((series, a) for a in arms[shift:] + arms[:shift] if (series, a, name) not in done)
                if not jobs:
                    continue
                if stop := guard():
                    break
                task = args.dataset.resolve() / name
                image = "omr-claude-bench:" + name.lower()
                base = re.search(
                    r"^FROM\s+(\S+)", (task / "environment" / "Dockerfile").read_text(), re.MULTILINE | re.IGNORECASE
                )
                exists = lambda ref: (
                    subprocess.run(
                        ["docker", "image", "inspect", ref],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    ).returncode
                    == 0
                )
                if exists(image):
                    raise RuntimeError("Refusing to overwrite an existing task image")
                base_existed = bool(base and exists(base.group(1)))
                try:
                    for attempt in range(3):
                        try:
                            docker("build", "-t", image, task / "environment", timeout=3600)
                            break
                        except subprocess.SubprocessError:
                            if attempt == 2:
                                raise
                    pending, submitted = set(), {}
                    while jobs or pending:
                        while jobs and len(pending) < args.parallel and not stop:
                            stop = guard()
                            if stop:
                                break
                            series, arm = jobs.pop(0)
                            proc, port = gateways[arm] if not direct else (None, None)
                            if proc and proc.poll() is not None:
                                stop = f"{arm} gateway exited"
                                break
                            future = pool.submit(
                                trial, root, task, group, image, arm, series, port, args.timeout, wrapper, direct
                            )
                            pending.add(future)
                            submitted[future] = {"task": name, "group": group, "arm": arm, "series": series}
                        if not pending:
                            break
                        finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                        for future in finished:
                            try:
                                row = future.result()
                            except Exception as exc:  # noqa: BLE001 -- record failed workers without losing other trials
                                row = {**submitted[future], "passed": None, "verdict_error": type(exc).__name__}
                            append(
                                root / ("runs.jsonl" if isinstance(row.get("passed"), bool) else "aborted.jsonl"), row
                            )
                            aborted = aborted + 1 if row.get("passed") is None else 0
                            if aborted >= 3:
                                stop = "Three consecutive aborted trials"
                    if stop:
                        break
                finally:
                    # No global prune: it could delete other workloads' images or build cache.
                    subprocess.run(
                        ["docker", "rmi", image], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
                    )
                    if base and not base_existed:
                        subprocess.run(
                            ["docker", "rmi", base.group(1)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
    finally:
        for proc, _ in gateways.values():
            c.stop_gateway(proc)
    if stop:
        (root / "STOPPED").write_text(stop + "\n")
        print(stop, file=sys.stderr)
        return 3
    return 0


def summary(rows):
    n, solved = len(rows), sum(r["passed"] for r in rows)
    cost, seconds = sum(r["usd"] for r in rows), sum(r["seconds"] for r in rows)
    counts, tokens = Counter(), Counter({k: 0 for k in c.TOKEN_FIELDS})
    tasks = defaultdict(list)
    for r in rows:
        counts.update(r["requests_by_model"])
        tokens.update(r["tokens"])
        tasks[r["task"]].append(r["passed"])
    return {
        "trials": n,
        "solved": solved,
        "tasks_solved_every_series": sum(all(x) for x in tasks.values()),
        "usd": cost,
        "mean_usd": cost / n if n else None,
        "usd_per_solved": cost / solved if solved else None,
        "seconds": seconds,
        "mean_seconds": seconds / n if n else None,
        "requests": sum(counts.values()),
        "failed_requests": sum(r["failed_requests"] for r in rows),
        "tokens": dict(tokens),
        "requests_by_model": dict(counts),
    }


def report(root):
    rows = c.read_rows(root / "runs.jsonl")
    cells = defaultdict(dict)
    for r in rows:
        key = (r["task"], r["series"])
        if r["arm"] in cells[key]:
            raise ValueError("Duplicate trial")
        cells[key][r["arm"]] = r
    complete = {
        k: v
        for k, v in cells.items()
        if set(v) == set(ARMS) and all(isinstance(r.get("passed"), bool) for r in v.values())
    }
    excluded = [{"task": k[0], "series": k[1]} for k in sorted(cells.keys() - complete.keys())]
    receipts = {a: defaultdict(list) for a in ARMS}
    for arm in ARMS:
        for r in c.read_rows(root / f"receipts-{arm}.jsonl"):
            receipts[arm][r.get("session")].append(r)
    processed = []
    for (task, series), cell in sorted(complete.items()):
        for arm, row in cell.items():
            rs = receipts[arm][row["session"]]
            if not rs:
                raise ValueError(f"No receipt for {arm} {task} series {series}")
            five, one = row.get("cache_write_5m"), row.get("cache_write_1h")
            share = five / (five + one) if five is not None and one is not None and five + one else None
            counts, tokens, cost = Counter(), Counter({k: 0 for k in c.TOKEN_FIELDS}), 0
            for receipt in rs:
                model, usage = receipt.get("model_observed"), receipt.get("usage") or {}
                if model is not None or usage:
                    cost += c.price(model, usage, share)
                for k, field in c.TOKEN_FIELDS.items():
                    tokens[k] += usage.get(field, 0) or 0
                counts[f"{model or 'unknown'} {receipt.get('effort_transmitted') or 'unknown'}"] += 1
            processed.append(
                {
                    "task": task,
                    "series": series,
                    "arm": arm,
                    "group": row["group"],
                    "passed": row["passed"],
                    "usd": cost,
                    "seconds": row["seconds"],
                    "turns": row.get("turns"),
                    "agent": row["agent"],
                    "score": (rs[0].get("classification") or {}).get("complexity_score"),
                    "requests_by_model": dict(counts),
                    "tokens": dict(tokens),
                    "failed_requests": sum(r.get("status") != "completed" for r in rs),
                }
            )
    groups = ("all", "easy", "sol-only")

    def grouped(rs):
        return {
            g: {a: summary([r for r in rs if r["arm"] == a and (g == "all" or r["group"] == g)]) for a in ARMS}
            for g in groups
        }

    failed = sorted({r["task"] for r in processed if r["arm"] == "haiku" and not r["passed"]})
    tasks = {}
    for r in processed:
        task = tasks.setdefault(r["task"], {"group": r["group"], **{a: [] for a in ARMS}})
        task[r["arm"]].append(
            {k: r[k] for k in ("series", "passed", "usd", "seconds", "turns", "score", "requests_by_model", "agent")}
        )
    indexed = {(r["task"], r["series"], r["arm"]): r for r in processed}
    escalated = []
    for task, series in complete:
        h, o = (indexed[task, series, a] for a in ("haiku", "opus"))
        selected = [h] if h["passed"] else [h, o]
        counts, tokens = Counter(), Counter()
        for r in selected:
            counts.update(r["requests_by_model"])
            tokens.update(r["tokens"])
        escalated.append(
            {
                "task": task,
                "group": h["group"],
                "passed": h["passed"] or o["passed"],
                "usd": sum(r["usd"] for r in selected),
                "seconds": sum(r["seconds"] for r in selected),
                "requests_by_model": dict(counts),
                "tokens": dict(tokens),
                "failed_requests": sum(r["failed_requests"] for r in selected),
            }
        )
    quota_rows = c.read_rows(root / "quota.jsonl")
    return {
        "date": datetime.date.today().isoformat(),
        "claude_version": c.claude_version(),
        "prices_usd_per_million": c.PRICES,
        "haiku_over_100000_prices": (0.50, 0.625, 1.0, 0.05, 2.50),
        "quota_percent": {
            "first": quota_rows[0]["percent"] if quota_rows else None,
            "last": quota_rows[-1]["percent"] if quota_rows else None,
        },
        "aborted_trials": [
            {k: r.get(k) for k in ("task", "arm", "series", "verdict_error")}
            for r in c.read_rows(root / "aborted.jsonl")
        ],
        "excluded_cells": excluded,
        "by_group": grouped(processed),
        "tasks": tasks,
        "tasks_haiku_failed": failed,
        "haiku_failed_subset_selected_after_observation": True,
        "haiku_failed_subset": grouped([r for r in processed if r["task"] in failed]),
        "haiku_then_opus": {
            **{g: summary([r for r in escalated if g == "all" or r["group"] == g]) for g in groups},
            "method": "computed, not run; requires a check that knows failure",
        },
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("runs", type=Path)
    r.add_argument("--dataset", type=Path, required=True)
    r.add_argument("--weights", type=Path, required=True)
    r.add_argument("--tasks", type=Path, default=HERE / "swebench-chat-tasks.txt")
    r.add_argument("--arms", default=",".join(ARMS))
    r.add_argument("--series", type=int, default=2)
    r.add_argument("--timeout", type=int, default=3000)
    r.add_argument("--parallel", type=int, default=3)
    r.add_argument("--stop-at", type=float, default=92)
    r.add_argument("--min-free-gb", type=float, default=20)
    p = sub.add_parser("report")
    p.add_argument("runs", type=Path)
    p.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        if min(args.series, args.timeout, args.parallel) < 1:
            parser.error("series, timeout and parallel must be positive")
        return run(args)
    result = report(args.runs)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print("| Arm | Trials | Solved | USD | Mean seconds |\n| --- | ---: | ---: | ---: | ---: |")
    for arm, row in result["by_group"]["all"].items():
        mean = f"{row['mean_seconds']:.1f}" if row["mean_seconds"] is not None else "n/a"
        print(f"| {arm} | {row['trials']} | {row['solved']} | {row['usd']:.4f} | {mean} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
