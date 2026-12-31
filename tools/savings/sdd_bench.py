#!/usr/bin/env python3
"""havesome-sdd cases with Claude Code through the real OMR Desktop engine, on Claude models.

    HARNESS_PYTHON -B tools/savings/sdd_bench.py run DIR --sdd COPY --reps 3 -j 2 \\
        --quota-stop 90 --quota-budget 40 --engine-python ENGINE_PYTHON
    HARNESS_PYTHON -B tools/savings/sdd_bench.py report DIR -o results.json

COPY is a `git archive` of github.com/Zacaria/havesome-sdd with its commit in COPY/.source-commit. HARNESS_PYTHON is
the venv of COPY/harness; ENGINE_PYTHON holds requirements-s1d1.txt. Rerunning `run` resumes: finished trials are kept.
"""

import argparse
import datetime
import hashlib
import hmac
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import desktop_managed
import omr
from desktop_engine import Runtime, default_config
from tools.savings.claude_run import PRICES, read_rows


class BenchRuntime(Runtime):
    def authorized(self, headers, port):
        keys, hosts = headers.get_all("X-OMR-Bench-Key", []), headers.get_all("Host", [])
        return (
            not self.stopping
            and not headers.get("Origin")
            and len(keys) == 1
            and len(hosts) == 1
            and hosts[0] in (f"127.0.0.1:{port}", f"localhost:{port}")
            and hmac.compare_digest(keys[0].encode(), self.key.encode())
        )

    def select(self, *args, **kwargs):
        selected, route = super().select(*args, **kwargs)
        route["forward_auth"] = True
        return selected, route


def start_engine(state):
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    runtime = BenchRuntime(state, secrets.token_urlsafe(36))
    if runtime.config["connections"]:
        connection_config = runtime.config["connections"][0]
        connection = connection_config["id"]
        models = connection_config["models"]
    else:
        connection = str(uuid.uuid4())
        models = []
        for name, quality in (("claude-haiku-5-5", 1), ("claude-sonnet-5-6", 2), ("claude-opus-5-6", 3)):
            models.append(
                {
                    "id": str(uuid.uuid4()),
                    "upstream": name,
                    "protocols": ["anthropic"],
                    "enabled": True,
                    "tools": True,
                    "quality": quality,
                    "input_price": PRICES[name][0],
                    "output_price": PRICES[name][4],
                    "effort": None,
                }
            )
        config = default_config()
        config["connections"] = [
            {"id": connection, "name": "Anthropic", "url": "https://api.anthropic.com/v1", "models": models}
        ]
        config["reasoning_effort"] = "harness"
        consent = {"mode": "managed", "model": desktop_managed.CHECKPOINT}
        config["decider"] = {**consent, "consent": True}
        runtime.save_config(config, runtime.revision, consent_for=consent)
    seed = Path.home() / ".cache/omr-s1d1" / runtime.managed.directory.name
    if seed.is_dir() and not runtime.managed.directory.exists():
        runtime.managed.directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copytree(seed, runtime.managed.directory)
    for _ in range(3):
        if (runtime.managed.directory / "model_int8.onnx").exists():
            break
        runtime.managed.command({"action": "download", "consent": True})
        while runtime.managed.snapshot()["status"] == "downloading":
            time.sleep(1)
    runtime.managed.command({"action": "start"})
    while runtime.managed.snapshot()["status"] == "starting":
        time.sleep(0.5)
    status = runtime.managed.snapshot()["status"]
    print("decider", status, flush=True)
    if status != "ready":
        raise RuntimeError("managed decider not ready")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        omr.handler(
            {
                "routes": {"unused": {"url": "http://127.0.0.1:1/v1", "model": "unused", "protocol": "chat"}},
                "default_route": "unused",
                "decision": {"type": "fixed"},
            },
            desktop=runtime,
        ),
    )
    runtime.port = server.server_port
    arms = {name: f"direct/{connection}/{model['id']}" for name, model in zip(("haiku", "sonnet", "opus"), models)}
    arms.update({mode: f"omr/{mode}" for mode in ("economy", "balanced", "quality")})
    info = {"port": server.server_port, "key": runtime.key, "arms": arms}
    fd = os.open(state / "engine.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(info, stream)
    return runtime, server


def pending(cases, arms, reps, rows):
    done = {(r["rep"], r["case"], r["arm"]) for r in rows}
    for rep in range(1, reps + 1):
        for index, case in enumerate(cases):
            shift = (rep - 1 + index) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                if (rep, case, arm) not in done:
                    yield rep, case, arm


def quota_allows(used, first, stop, budget):
    return (
        type(used) in (int, float)
        and type(first) in (int, float)
        and 0 <= used <= 100
        and used < stop
        and used - first < budget
    )


def build_item(cli, root, sdd, rep, case, arm, model):
    import shlex

    from tools.harbor_omr import NODE_DIR

    original = cli.docker_shell
    cli.docker_shell = lambda command: command
    try:
        item = next(cli.matrix(case, reps=1, configs=["claude-code__plan"], force=True, po="simulated"))
    finally:
        cli.docker_shell = original
    if item["protocol"] != "one-shot":
        raise ValueError("chain cases are not supported")
    parts = shlex.split(item["command"])
    parts = parts[parts.index("harbor") :]

    def replace(option, value):
        if parts.count(option) != 1:
            raise ValueError(f"expected exactly one {option}")
        parts[parts.index(option) + 1] = str(value)

    slug = f"sdd-{case}-{arm}-{rep}"
    replace("-a", "sdd_agent:OmrSddClaudeCode")
    replace("-m", model)
    replace("-o", root / "jobs")
    replace("--job-name", slug)
    mounts = [
        {"type": "bind", "source": str(source), "target": target, "read_only": True}
        for source, target in ((root / "sock", "/omr"), (NODE_DIR, "/omr-node"))
    ]
    parts.extend(["--mounts", json.dumps(mounts), "--skip-model-parsing-and-provider-mapping"])
    env = f"PYTHONPATH={shlex.quote(str(sdd / 'harness') + os.pathsep + str(ROOT / 'tools/savings'))} "
    command = env + "CODEX_FORCE_AUTH_JSON=1 " + shlex.join(parts)
    item.update(
        rep=rep, arm=arm, slug=slug, result=root / "results" / f"{slug}.json", command=cli.docker_shell(command)
    )
    return item


def trajectory(cli, slug):
    trial = cli.trial_dir(slug)
    path = trial / "agent/trajectory.raw.jsonl" if trial else None
    sessions, messages = set(), {}
    if path and path.exists():
        for row in read_rows(path):
            event = row.get("event") or {}
            if event.get("session_id"):
                # Desktop receipts keep only this digest of the session id.
                sessions.add(hashlib.sha256(event["session_id"].encode()).hexdigest()[:16])
            message = event.get("message") or {}
            if event.get("type") == "assistant" and message.get("id"):
                messages[message["id"]] = (message.get("usage") or {}).get("cache_creation") or {}
    return (
        sorted(sessions),
        sum(x.get("ephemeral_5m_input_tokens", 0) or 0 for x in messages.values()),
        sum(x.get("ephemeral_1h_input_tokens", 0) or 0 for x in messages.values()),
    )


def append(path, row):
    with path.open("a") as stream:
        stream.write(json.dumps(row) + "\n")


def run_trials(args, cli, root, sdd, cases, arms, models, reps):
    cells = list(pending(cases, arms, reps, read_rows(root / "runs.jsonl")))
    items = {(rep, case, arm): build_item(cli, root, sdd, rep, case, arm, models[arm]) for rep, case, arm in cells}
    # The harness writes shared mockup artifacts under ROOT/results; keep those in our run directory.
    if hasattr(cli, "ROOT"):
        cli.ROOT = root
    jobs = iter(cells)
    quota_path = root / "quota.json"
    first = json.loads(quota_path.read_text())["first"] if quota_path.exists() else None
    stopped, consecutive = None, 0
    known_infra = {session for row in read_rows(root / "infra.jsonl") for session in row.get("sessions", [])}
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        running = {}
        exhausted = False
        while running or not exhausted:
            while not exhausted and not stopped and len(running) < args.j:
                try:
                    rep, case, arm = next(jobs)
                except StopIteration:
                    exhausted = True
                    break
                with lock:
                    used = cli.claude_week_used()
                    if first is None:
                        first = used
                        quota_path.write_text(json.dumps({"first": first}) + "\n")
                    if not quota_allows(used, first, args.quota_stop, args.quota_budget):
                        stopped = "quota limit or unreadable quota"
                        break
                    if not cli.wait_claude_token():
                        stopped = "Claude token unavailable"
                        break
                    item = items[rep, case, arm]
                    # Preserve attribution before the harness renames an unfinished old job.
                    for suffix in ("", ".attempt1", ".attempt-old"):
                        old, _, _ = trajectory(cli, item["slug"] + suffix)
                        old = sorted(set(old) - known_infra)
                        if old:
                            append(
                                root / "infra.jsonl",
                                {
                                    "rep": rep,
                                    "case": case,
                                    "arm": arm,
                                    "error": "infra: prior unfinished attempt",
                                    "sessions": old,
                                },
                            )
                            known_infra.update(old)
                    running[pool.submit(cli._run_trial, item)] = (item, used)
            if not running:
                break
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                item, used = running.pop(future)
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001 -- record worker failure without losing other trials
                    result = {"error": "infra: " + type(exc).__name__}
                sessions, five, one = trajectory(cli, item["slug"])
                prior, _, _ = trajectory(cli, item["slug"] + ".attempt1")
                identity = {k: item[k] for k in ("rep", "case", "arm")}
                error = result.get("error") or ""
                infra = error.startswith(("infra:", "refused:")) or any(
                    term in error.lower() for term in ("usage limit", "rate limit", "quota exceeded", "quota:")
                )
                with lock:
                    prior = sorted(set(prior) - known_infra)
                    if prior:
                        append(root / "infra.jsonl", {**identity, "error": "infra: retried attempt", "sessions": prior})
                        known_infra.update(prior)
                    if infra:
                        append(root / "infra.jsonl", {**identity, "error": error, "sessions": sessions})
                        known_infra.update(sessions)
                        consecutive += 1
                        if consecutive >= 3:
                            stopped = "three consecutive infrastructure failures"
                    else:
                        append(
                            root / "runs.jsonl",
                            {
                                **identity,
                                "tests": result["tests"],
                                "seconds": result.get("cost", {}).get("duration_s", 0),
                                "po_questions": result.get("po_questions", 0),
                                "error": result.get("error"),
                                "sessions": sessions,
                                "cache_write_5m": five,
                                "cache_write_1h": one,
                                "versions": result.get("versions", {}),
                                "quota_before": used,
                            },
                        )
                        consecutive = 0
    if stopped:
        print(stopped, file=sys.stderr)
        return 3
    return 0


def run(args, cli, cases, arms):
    root, sdd = args.directory.resolve(), args.sdd.resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    for name in ("jobs", "sock", "results", "state"):
        (root / name).mkdir(exist_ok=True, mode=0o700)
    cli.JOBS = root / "jobs"
    manifest_path = root / "manifest.json"
    manifest = {
        "cases": cases,
        "arms": arms,
        "reps": args.reps,
        "commit": (sdd / ".source-commit").read_text().strip(),
        "date": datetime.date.today().isoformat(),
    }
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text())
        if any(previous[k] != manifest[k] for k in ("cases", "arms", "commit")) or args.reps < previous["reps"]:
            raise ValueError("incompatible resume manifest")
        manifest = {**previous, "reps": args.reps}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    state_file = root / "state/engine.json"
    state_file.unlink(missing_ok=True)
    sock = root / "sock/omr.sock"
    sock.unlink(missing_ok=True)
    engine = bridge = None
    old_handler = signal.getsignal(signal.SIGTERM)

    def terminate(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    try:
        with (root / "engine.log").open("a") as log:
            engine = subprocess.Popen(
                [args.engine_python, "-B", __file__, "engine", "--state", str(root / "state")],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 900
        info = None
        while time.monotonic() < deadline:
            if engine.poll() is not None:
                raise RuntimeError("engine exited during startup; see engine.log")
            try:
                info = json.loads(state_file.read_text())
                with socket.create_connection(("127.0.0.1", info["port"]), timeout=1):
                    break
            except (OSError, ValueError, KeyError):
                info = None
                time.sleep(0.5)
        if info is None:
            raise RuntimeError("engine startup timed out")
        os.environ["OMR_TBENCH_PORT"] = str(info["port"])
        os.environ["OMR_SDD_BENCH_KEY"] = info["key"]
        bridge = subprocess.Popen(
            ["socat", "UNIX-LISTEN:omr.sock,fork,mode=777", f"TCP:127.0.0.1:{info['port']}"], cwd=root / "sock"
        )
        deadline = time.monotonic() + 15
        while not sock.exists():
            if bridge.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("bridge failed to start")
            time.sleep(0.05)
        return run_trials(args, cli, root, sdd, cases, arms, info["arms"], args.reps)
    finally:
        for proc in (bridge, engine):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        os.environ.pop("OMR_TBENCH_PORT", None)
        os.environ.pop("OMR_SDD_BENCH_KEY", None)
        signal.signal(signal.SIGTERM, old_handler)


def report(root):
    import datetime
    from collections import Counter, defaultdict

    from tools.savings.claude_run import price, read_rows

    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text())
    rows = read_rows(root / "runs.jsonl")
    receipt_rows = read_rows(root / "state/receipts.jsonl")
    infra = read_rows(root / "infra.jsonl")
    ignored = {session for row in infra for session in row.get("sessions", [])}
    owners, cells = {}, {}
    for row in rows:
        cell = (row["rep"], row["case"], row["arm"])
        if cell in cells:
            raise ValueError("duplicate trial")
        cells[cell] = row
        for session in row["sessions"]:
            if session in owners:
                raise ValueError("session attributed to multiple trials")
            owners[session] = cell
    receipts = defaultdict(list)
    for receipt in receipt_rows:
        session = receipt.get("session")
        if session in ignored:
            if session in owners:
                raise ValueError("session attributed to both trial and infra")
            continue
        if session not in owners:
            raise ValueError("unattributed receipt")
        receipts[owners[session]].append(receipt)
    expected = {(case, arm) for case in manifest["cases"] for arm in manifest["arms"]}
    complete = [
        rep for rep in range(1, manifest["reps"] + 1) if {(case, arm) for r, case, arm in cells if r == rep} == expected
    ]
    result_rows = []
    for cell, row in sorted(cells.items()):
        rs = receipts[cell]
        five, one = row.get("cache_write_5m"), row.get("cache_write_1h")
        share = five / (five + one) if five is not None and one is not None and five + one else None
        counts = Counter(r.get("model_observed") or r.get("model_requested") or "unknown" for r in rs)
        usd = sum(
            price(r.get("model_observed") or r.get("model_requested"), r.get("usage") or {}, share)
            for r in rs
            if r.get("usage")
        )
        result_rows.append(
            {
                "rep": cell[0],
                "case": cell[1],
                "arm": cell[2],
                "tests": row["tests"],
                "seconds": row["seconds"],
                "usd": usd,
                "requests_by_model": dict(counts),
                "failed_requests": sum(r.get("status") != "completed" for r in rs),
                "po_questions": row["po_questions"],
                "error": "agent error" if row.get("error") else None,
            }
        )
    totals = {}
    for arm in manifest["arms"]:
        subset = [row for row in result_rows if row["arm"] == arm and row["rep"] in complete]
        totals[arm] = {
            "trials": len(subset),
            "passed": sum(r["tests"]["passed"] for r in subset),
            "total": sum(r["tests"]["total"] for r in subset),
            "seconds": sum(r["seconds"] for r in subset),
            "usd": sum(r["usd"] for r in subset),
        }
    return {
        "date": datetime.date.today().isoformat(),
        "havesome_sdd_commit": manifest["commit"],
        "claude_code_versions": sorted({(r.get("versions") or {}).get("harness") or "unknown" for r in rows}),
        "effort": "medium",
        "approach": "plan",
        "cost_note": "Simulated product owner cost excluded; cache writes use trajectory split when available, otherwise one-hour price.",
        "complete_reps": complete,
        "trials": result_rows,
        "totals": totals,
        "infra_attempts": len(infra),
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    engine = sub.add_parser("engine")
    engine.add_argument("--state", type=Path, required=True)
    bench = sub.add_parser("run")
    bench.add_argument("directory", type=Path)
    bench.add_argument("--sdd", type=Path, required=True)
    bench.add_argument("--cases", default="greenfield,brownfield,security,pokemon-battle")
    bench.add_argument("--arms", default="haiku,economy,balanced,quality")
    bench.add_argument("--reps", type=int, default=1)
    bench.add_argument("--quota-stop", type=float, required=True)
    bench.add_argument("--quota-budget", type=float, required=True)
    bench.add_argument("-j", type=int, choices=(1, 2, 3), default=1)
    bench.add_argument("--engine-python", default=sys.executable)
    bench.add_argument("--dry-run", action="store_true")
    output = sub.add_parser("report")
    output.add_argument("directory", type=Path)
    output.add_argument("-o", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "run":
        sys.path.insert(0, str(args.sdd.resolve() / "harness"))
        from sdd import cli

        cases, arms = args.cases.split(","), args.arms.split(",")
        if args.reps < 1 or len(set(cases)) != len(cases) or len(set(arms)) != len(arms):
            parser.error("invalid cases, arms, or repetitions")
        models = {
            "haiku": "direct/CONNECTION/HAIKU",
            "sonnet": "direct/CONNECTION/SONNET",
            "opus": "direct/CONNECTION/OPUS",
            **{m: f"omr/{m}" for m in ("economy", "balanced", "quality")},
        }
        if any(arm not in models for arm in arms):
            parser.error("invalid arm")
        if not args.dry_run:
            return run(args, cli, cases, arms)
        for rep, case, arm in pending(cases, arms, args.reps, []):
            item = build_item(cli, args.directory.resolve(), args.sdd.resolve(), rep, case, arm, models[arm])
            print("OMR_TBENCH_PORT=<PORT> OMR_SDD_BENCH_KEY=<REDACTED> " + item["command"])
    elif args.command == "report":
        args.o.write_text(json.dumps(report(args.directory), indent=2) + "\n")
    elif args.command == "engine":

        def stop_engine(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop_engine)
        runtime, server = start_engine(args.state)
        try:
            server.serve_forever()
        finally:
            server.server_close()
            runtime.managed.command({"action": "stop"})


if __name__ == "__main__":
    sys.exit(main())
