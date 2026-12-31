#!/usr/bin/env python3
"""Compare Claude Code on the validation tasks through the loopback gateway."""

import argparse
import datetime
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TASKS = HERE / "tasks" / "validation"
PRICES = {
    "claude-opus-5-6": (4, 5, 8, 0.20, 20),
    "claude-sonnet-5-6": (2, 2.5, 4, 0.10, 10),
    "claude-haiku-5-5": (0.10, 0.125, 0.20, 0.01, 0.50),
}
ARMS = ("opus", "omr")
TOKEN_FIELDS = {
    "input": "input_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
    "output": "output_tokens",
}


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def child_env(port, session):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_")) and k != "CLAUDECODE"
    }
    env.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{port}", ANTHROPIC_CUSTOM_HEADERS=f"X-OMR-Session: {session}")
    return env


def price(model, usage, share, target=None):
    if model not in PRICES:
        raise ValueError(f"No price for observed model: {model}")
    tokens = {k: usage.get(v, 0) or 0 for k, v in TOKEN_FIELDS.items()}
    priced = target or model
    rates = PRICES[priced]
    if priced == "claude-haiku-5-5" and sum(tokens[k] for k in ("input", "cache_write", "cache_read")) > 100000:
        rates = (0.50, 0.625, 1.0, 0.05, 2.50)
    inp, write5, write1, read, out = rates
    share = 0 if share is None else share
    return (
        tokens["input"] * inp
        + tokens["cache_write"] * (share * write5 + (1 - share) * write1)
        + tokens["cache_read"] * read
        + tokens["output"] * out
    ) / 1000000


def config(arm, root, weights, effort=None):
    # Medium is Claude Code's own effort for claude-opus-5-6; its unknown open-model-router name sends high.
    routes = {
        name: {
            "url": "https://api.anthropic.com/v1",
            "protocol": "anthropic",
            "model": model,
            "effort": effort,
            "forward_auth": True,
        }
        for name, model, effort in (
            ("haiku", "claude-haiku-5-5", "low"),
            ("sonnet", "claude-sonnet-5-6", "medium"),
            ("opus", "claude-opus-5-6", "medium"),
        )
    }
    fixed = arm != "omr"
    if fixed:
        routes = {arm: routes[arm]}
        if effort is not None:
            routes[arm]["effort"] = effort
    return {
        "routes": routes,
        "default_route": arm if fixed else "haiku",
        "decision": {"type": "fixed"}
        if fixed
        else {
            "type": "s1d1",
            "weights": str(weights),
            "bands": [[0.2, "haiku"], [0.625, "sonnet"]],
            "high_route": "opus",
        },
        "receipts": str(root / f"receipts-{arm}.jsonl"),
        "timeout_seconds": 300,
    }


def start_gateway(arm, root, weights, effort=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    cfg = root / f"config-{arm}.json"
    cfg.write_text(json.dumps(config(arm, root, weights, effort), indent=2) + "\n")
    proc = subprocess.Popen(
        [sys.executable, "-B", str(REPO / "omr.py"), "serve", "--config", str(cfg), "--port", str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"{arm} gateway exited with {proc.returncode}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    if proc.poll() is not None:
                        raise RuntimeError(f"{arm} gateway exited with {proc.returncode}")
                    return proc, port
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(f"{arm} gateway did not become ready")
    except BaseException:
        stop_gateway(proc)
        raise


def stop_gateway(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def run_task(task, port, timeout):
    session = str(uuid.uuid4())
    with tempfile.TemporaryDirectory(prefix="omr-claude-") as temp:
        work = Path(temp) / "work"
        shutil.copytree(task, work, symlinks=True)
        prompt = (task / "prompt.txt").read_text().strip()
        started = datetime.datetime.now(datetime.UTC).isoformat()
        t0 = time.monotonic()
        data = None
        try:
            result = subprocess.run(
                [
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
                    "--settings",
                    '{"sandbox":{"enabled":true,"autoAllowBashIfSandboxed":true}}',
                ],
                cwd=work,
                env=child_env(port, session),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            agent = f"exit {result.returncode}"
            try:
                data = json.loads(result.stdout)
                if not isinstance(data, dict):
                    data = None
            except ValueError:
                pass
        except subprocess.TimeoutExpired:
            agent = "timeout"
        seconds = round(time.monotonic() - t0, 1)
        for name in ("check.sh", ".tests.sha256"):
            if (task / name).exists():
                shutil.copy2(task / name, work / name)
        try:
            passed = (
                subprocess.run(["bash", "check.sh"], cwd=work, capture_output=True, timeout=90, check=False).returncode
                == 0
            )
        except subprocess.TimeoutExpired:
            passed = False
        usage = data.get("modelUsage", {}) if data else {}
        return {
            "task": task.name,
            "session": session,
            "passed": passed,
            "agent": agent,
            "seconds": seconds,
            "started": started,
            "turns": data.get("num_turns") if data else None,
            "cache_write_1h": sum(v.get("cacheCreationEphemeral1hInputTokens", 0) or 0 for v in usage.values())
            if data
            else None,
            "cache_write_5m": sum(v.get("cacheCreationEphemeral5mInputTokens", 0) or 0 for v in usage.values())
            if data
            else None,
        }


def run(root, weights, series, selection, timeout, arms=ARMS):
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    weights = weights.resolve()
    tasks = [p for p in sorted(TASKS.iterdir()) if p.is_dir() and (selection is None or p.name[:2] in selection)]
    if not tasks or (selection and {t.name[:2] for t in tasks} != selection):
        raise ValueError("Unknown or empty task selection")
    done = {(r["series"], r["arm"], r["task"]) for r in read_rows(root / "runs.jsonl")}
    gateways = {}
    try:
        for arm in arms:
            gateways[arm] = start_gateway(arm, root, weights)
        for s in range(1, series + 1):
            for i, task in enumerate(tasks):
                for arm in arms if (s + i) % 2 else arms[::-1]:
                    if (s, arm, task.name) in done:
                        continue
                    proc, port = gateways[arm]
                    if proc.poll() is not None:
                        raise RuntimeError(f"{arm} gateway exited with {proc.returncode}")
                    row = {"series": s, "arm": arm, **run_task(task, port, timeout)}
                    if proc.poll() is not None:
                        raise RuntimeError(f"{arm} gateway exited with {proc.returncode} during task")
                    with (root / "runs.jsonl").open("a") as f:
                        f.write(json.dumps(row) + "\n")
                    print(json.dumps(row), flush=True)
    finally:
        for proc, _ in gateways.values():
            stop_gateway(proc)


def claude_version():
    return subprocess.check_output(["claude", "--version"], text=True, stdin=subprocess.DEVNULL, timeout=30).strip()


def report(root, compared="omr"):
    pair = ("opus", compared)
    rows = read_rows(root / "runs.jsonl")
    rows = [r for r in rows if r["arm"] in pair]
    keys = {arm: [(r["series"], r["task"]) for r in rows if r["arm"] == arm] for arm in pair}
    if any(len(v) != len(set(v)) for v in keys.values()) or set(keys["opus"]) != set(keys[compared]) or not rows:
        raise ValueError("Arm series/task sets do not match or contain duplicates")
    receipts = {arm: defaultdict(list) for arm in pair}
    for arm in pair:
        for receipt in read_rows(root / f"receipts-{arm}.jsonl"):
            receipts[arm][receipt.get("session")].append(receipt)
    arms = {}
    for arm in pair:
        series = []
        for number in sorted({r["series"] for r in rows}):
            tasks = []
            total_opus = 0
            failed = 0
            for row in sorted((r for r in rows if r["arm"] == arm and r["series"] == number), key=lambda r: r["task"]):
                rs = receipts[arm][row["session"]]
                if not rs:  # never let a run that bypassed the gateway count as free
                    raise ValueError(f"No receipt for {arm} series {number} {row['task']}")
                counts, tokens = Counter(), Counter({k: 0 for k in TOKEN_FIELDS})
                cost = 0
                five, one = row.get("cache_write_5m"), row.get("cache_write_1h")
                share = five / (five + one) if five is not None and one is not None and five + one else None
                for receipt in rs:
                    model = receipt.get("model_observed")
                    usage = receipt.get("usage") or {}
                    if model is not None or usage:
                        cost += price(model, usage, share)
                        total_opus += price(model, usage, share, "claude-opus-5-6")
                    for key, field in TOKEN_FIELDS.items():
                        tokens[key] += usage.get(field, 0) or 0
                    counts[f"{model or 'unknown'} {receipt.get('effort_transmitted') or 'unknown'}"] += 1
                    failed += receipt.get("status") != "completed"
                tasks.append(
                    {
                        "task": row["task"],
                        "passed": row["passed"],
                        "agent": row["agent"],
                        "seconds": row["seconds"],
                        "turns": row.get("turns"),
                        "score": (rs[0].get("classification") or {}).get("complexity_score") if rs else None,
                        "requests_by_model": dict(counts),
                        "tokens": dict(tokens),
                        "usd": cost,
                    }
                )
            counts, tokens = Counter(), Counter({k: 0 for k in TOKEN_FIELDS})
            for task in tasks:
                counts.update(task["requests_by_model"])
                tokens.update(task["tokens"])
            series.append(
                {
                    "series": number,
                    "solved": sum(bool(t["passed"]) for t in tasks),
                    "requests": sum(counts.values()),
                    "failed_requests": failed,
                    "tokens": dict(tokens),
                    "usd": sum(t["usd"] for t in tasks),
                    "usd_at_opus_price": total_opus,
                    "seconds": sum(t["seconds"] for t in tasks),
                    "requests_by_model": dict(counts),
                    "tasks": tasks,
                }
            )
        arms[arm] = {
            "series": series,
            "mean_usd": sum(s["usd"] for s in series) / len(series),
            "mean_seconds": sum(s["seconds"] for s in series) / len(series),
        }
    names = sorted({r["task"] for r in rows})

    def mean_task(arm, name, field):
        values = [t[field] for s in arms[arm]["series"] for t in s["tasks"] if t["task"] == name]
        return sum(values) / len(values)

    reference = arms["opus"]["mean_usd"]
    return {
        "date": datetime.date.today().isoformat(),
        "task_set": "validation",
        "task_count": len(names),
        "series_per_arm": len(arms["opus"]["series"]),
        "reference_arm": "opus",
        "compared_arm": compared,
        "prices_usd_per_million": PRICES,
        "setup": {
            "client": "Claude Code " + claude_version().split()[0],
            "gateway": "omr.py serve, Linux VM",
            "login": "claude.ai subscription",
        },
        "arms": arms,
        "saving_percent": (1 - arms[compared]["mean_usd"] / reference) * 100 if reference else None,
        f"tasks_where_{compared}_not_cheaper": [
            n for n in names if mean_task(compared, n, "usd") >= mean_task("opus", n, "usd")
        ],
        f"tasks_where_{compared}_slower": [
            n for n in names if mean_task(compared, n, "seconds") > mean_task("opus", n, "seconds")
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("runs_dir", type=Path)
    runner.add_argument("--weights", type=Path, required=True)
    runner.add_argument("--series", type=int, default=2)
    runner.add_argument("--tasks")
    runner.add_argument("--arms", default="opus,omr", help="opus, sonnet, haiku (that model everywhere) or omr")
    runner.add_argument("--timeout", type=int, default=900)
    reporter = sub.add_parser("report")
    reporter.add_argument("runs_dir", type=Path)
    reporter.add_argument("out", type=Path)
    reporter.add_argument("--compared", default="omr")
    args = parser.parse_args()
    if args.command == "run":
        if args.series < 1 or args.timeout < 1:
            parser.error("series and timeout must be positive")
        run(
            args.runs_dir,
            args.weights,
            args.series,
            set(args.tasks.split(",")) if args.tasks else None,
            args.timeout,
            tuple(args.arms.split(",")),
        )
    else:
        result = report(args.runs_dir, args.compared)
        args.out.write_text(json.dumps(result, indent=2) + "\n")
        print("| Arm | Mean USD | Mean seconds |\n| --- | ---: | ---: |")
        for arm in result["arms"]:
            a = result["arms"][arm]
            print(f"| {arm} | {a['mean_usd']:.4f} | {a['mean_seconds']:.1f} |")


if __name__ == "__main__":
    main()
