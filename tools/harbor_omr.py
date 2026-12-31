#!/usr/bin/env python3
"""Each Harbor harness on `omr/economy`, `omr/balanced` and `omr/quality`, inside Harbor's task containers.

    python3 -B tools/harbor_omr.py [--harness hermes codex ...] [--modes economy balanced quality]
                                   [--tasks fix-git] [--dataset DIR] [--state DIR] [--jobs DIR] [--port 8767]

One headless OMR Desktop engine (`hermes_omr.py serve`: s1d1 decider over gpt-6-luna / gpt-6.1-terra / gpt-6.1-sol on
the ChatGPT subscription) runs on the host. A Unix socket in STATE/sock forwards to it and is mounted read-only at
/omr in every container, where tools/savings/tbench_agent.py bridges it back to 127.0.0.1:PORT. Only the engine's
local key enters the containers; the subscription login stays on the host.

For each harness, one Harbor job runs the tasks once per mode (modes in parallel). A cell passes when every task
scored 1 and the receipts of that mode written during the job are all `completed` (same rule as `hermes_omr.py
check`). The table also shows the models OMR served and the size of the candidate list, because the harness's own
reasoning effort does not narrow candidates (USE-WITH-HERMES.md section 3). Results: JOBS/summary.json.
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAVINGS = HERE / "savings"
MODES = ("economy", "balanced", "quality")
CODEX_DIR = (
    Path.home()
    / ".local/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor"
    / "x86_64-unknown-linux-musl"
)
NODE_DIR = Path(shutil.which("node") or "/usr/bin/node").resolve().parents[1]
HERMES_DIR = Path.home() / ".hermes" / "hermes-agent"
CLAUDE_BIN = Path(shutil.which("claude") or "/usr/local/bin/claude").resolve()
CACHE = Path.home() / ".cache" / "omr-harbor"
MIRROR = "http://172.17.0.1:47655"  # release_cache.py on the Docker bridge, as in tbench.py
VERIFIER_ENV = {
    "UV_INSTALLER_GITHUB_BASE_URL": MIRROR,
    "UV_PYTHON_INSTALL_MIRROR": f"{MIRROR}/astral-sh/python-build-standalone/releases/download",
}


def harnesses(port):
    v1 = f"http://127.0.0.1:{port}/v1"
    hermes_python = (HERMES_DIR / "venv/bin/python").resolve().parents[2]  # the venv's managed CPython
    return {
        "hermes": {
            "import_path": "tbench_agent:OmrHermes",
            "base_url": v1,
            "model_api_format": "openai_responses",
            "mounts": [(HERMES_DIR, str(HERMES_DIR)), (hermes_python, str(hermes_python))],
        },
        "codex": {
            "import_path": "tbench_agent:OmrCodex",
            "mounts": [(CODEX_DIR, "/omr-codex")],
            "kwargs": {
                "version": "0.167.0",
                "disable_web_search": True,
                "config": {
                    "model_provider": "omr_desktop",
                    "model_providers": {
                        "omr_desktop": {
                            "name": "OMR Desktop",
                            "base_url": v1,
                            "wire_api": "responses",
                            "env_key": "OMR_DESKTOP_KEY",
                            "request_max_retries": 0,
                            "stream_max_retries": 0,
                            "supports_websockets": False,
                        }
                    },
                },
            },
        },
        "claude-code": {
            "import_path": "tbench_agent:claude-code",
            "base_url": f"http://127.0.0.1:{port}",
            "model_api_format": "anthropic_messages",
            "bin": ("claude", lambda: CLAUDE_BIN),
            # Harbor sends a key read from ANTHROPIC_AUTH_TOKEN as a Bearer token; OMR accepts no x-api-key
            "key_env": "ANTHROPIC_AUTH_TOKEN",
        },
        # goose appends /v1/chat/completions to OPENAI_HOST itself
        "goose": {
            "import_path": "tbench_agent:goose",
            "base_url": f"http://127.0.0.1:{port}",
            "model_api_format": "openai_chat_completions",
        },
        "aider": {"import_path": "tbench_agent:aider", "base_url": v1, "model_api_format": "openai_chat_completions"},
        "gemini-cli": {
            "unsupported": "Harbor's gemini-cli only speaks Google generateContent; OMR serves Responses, "
            "Chat Completions and Anthropic Messages"
        },
        "opencode": {
            "import_path": "tbench_agent:OmrOpenCode",
            "base_url": v1,
            "model_api_format": "openai_chat_completions",
            "bin": ("opencode", opencode_bin),
        },
    }


def opencode_bin(version="1.19.6"):
    """OpenCode's own prebuilt binary from npm (opencode-linux-x64), fetched once."""
    folder = CACHE / f"opencode-{version}"
    if not (folder / "package/bin/opencode").exists():
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "pack", f"opencode-linux-x64@{version}", "--silent"], cwd=folder, check=True)
        subprocess.run(["tar", "xzf", f"opencode-linux-x64-{version}.tgz"], cwd=folder, check=True)
    return folder / "package/bin/opencode"


def listening(port, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def start_engine(args):
    if listening(args.port):
        sys.exit(f"port {args.port} is busy: stop the other engine or pass --port")
    with open(args.state / "engine.log", "a") as log:
        engine = subprocess.Popen(
            [
                args.python,
                "-B",
                str(HERE / "hermes_omr.py"),
                "serve",
                "--state",
                str(args.state),
                "--port",
                str(args.port),
                "--reasoning-effort",
                args.reasoning_effort,
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    for _ in range(600):
        if engine.poll() is not None:
            sys.exit(f"engine exited, see {args.state / 'engine.log'}")
        if listening(args.port) and "ready" in (args.state / "engine.log").read_text():
            return engine
        time.sleep(0.5)
    engine.terminate()
    sys.exit("engine did not start in 5 minutes")


def receipts(state):
    path = state / "receipts.jsonl"
    return path.read_text().splitlines() if path.exists() else []


def job_config(name, spec, args):
    mounts = [(args.state / "sock", "/omr"), (NODE_DIR, "/omr-node")] + spec.get("mounts", [])
    if "bin" in spec:
        mounts.append((spec["bin"][1](), f"/omr-bin/{spec['bin'][0]}"))
    agents = []
    for mode in args.modes:
        agent = {
            "import_path": spec["import_path"],
            "model_name": f"omr/{mode}",
            "skip_model_parsing": True,
            "kwargs": spec.get("kwargs", {}),
        }
        if "base_url" in spec:
            agent.update(
                base_url=spec["base_url"],
                model_api_format=spec["model_api_format"],
                model_api_key_name=spec.get("key_env", "OMR_DESKTOP_KEY"),
            )
        agents.append(agent)
    return {
        "job_name": f"{name}-{time.strftime('%Y%m%d-%H%M%S')}",
        "jobs_dir": str(args.jobs),
        "n_attempts": 1,
        "n_concurrent_trials": len(args.modes) * len(args.tasks),
        "environment": {
            "type": "docker",
            "delete": True,
            "mounts": [{"type": "bind", "source": str(s), "target": t, "read_only": True} for s, t in mounts],
            "extra_docker_compose": [str(args.state / "compose-mirror.json")],
        },
        "agents": agents,
        "datasets": [{"path": str(args.dataset), "task_names": args.tasks}],
    }


def trials(job_dir):
    for result in sorted(job_dir.glob("*/result.json")):
        r = json.loads(result.read_text())
        model = r.get("config", {}).get("agent", {}).get("model_name") or ""
        reward = ((r.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        error = (r.get("exception_info") or {}).get("exception_type")
        yield model.removeprefix("omr/"), r.get("task_name"), reward, error


def judge(name, mode, tasks, rows):
    """Same rule as hermes_omr.py check: right answer and only completed receipts of the requested profile."""
    done = [t for t in tasks if t[0] == mode]
    rewards = [t[2] for t in done]
    served = Counter(r.get("model_observed") or r.get("model_requested") or "-" for r in rows)
    bad = Counter(r.get("error") or r["status"] for r in rows if r["status"] != "completed")
    candidates = sorted({len(r.get("candidates") or []) for r in rows})
    reasons = [
        msg
        for ok, msg in (
            (done, "no trial result"),
            (all(t[3] is None for t in done), "trial error: " + ", ".join(sorted({t[3] or "" for t in done} - {""}))),
            (rows, "no OMR receipt for this mode"),
            (not bad, "receipts: " + ", ".join(f"{k} x{v}" for k, v in bad.items())),
            (
                rewards and all(x == 1 for x in rewards),
                "task not solved" + (" (OMR served every request)" if rows and not bad else ""),
            ),
        )
        if not ok
    ]
    return {
        "harness": name,
        "mode": mode,
        "verdict": "fail" if reasons else "pass",
        "rewards": rewards,
        "requests": len(rows),
        "completed": sum(r["status"] == "completed" for r in rows),
        "served": dict(served),
        "candidates": candidates,
        "efforts": [
            {"effort_requested": r.get("effort_requested"), "effort_transmitted": r.get("effort_transmitted")}
            for r in rows
        ],
        "reason": "; ".join(reasons),
    }


def run_harness(name, spec, args, env):
    if "unsupported" in spec:
        return [
            {"harness": name, "mode": m, "verdict": "unsupported", "reason": spec["unsupported"]} for m in args.modes
        ]
    config = job_config(name, spec, args)
    path = args.state / f"harbor-{name}.json"
    path.write_text(json.dumps(config, indent=1))
    before = len(receipts(args.state))
    print(f"== {name}: {config['job_name']}", flush=True)
    with open(args.jobs / f"{config['job_name']}.log", "w") as log:
        subprocess.run(
            ["sg", "docker", "-c", f"{shutil.which('harbor')} run -c {path} -y"],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    time.sleep(1)
    new = [json.loads(line) for line in receipts(args.state)[before:]]
    done = list(trials(args.jobs / config["job_name"]))
    return [judge(name, mode, done, [r for r in new if r.get("profile") == mode]) for mode in args.modes]


def table(rows):
    head = ("harness", "mode", "verdict", "reward", "requests", "served", "cand.", "reason")
    lines = [head] + [
        (
            r["harness"],
            r["mode"],
            r["verdict"],
            ",".join(map(str, r.get("rewards", []))) or "-",
            f"{r['completed']}/{r['requests']}" if "requests" in r else "-",
            " ".join(f"{k}x{v}" for k, v in r.get("served", {}).items()) or "-",
            ",".join(map(str, r.get("candidates", []))) or "-",
            r["reason"],
        )
        for r in rows
    ]
    widths = [max(len(str(line[i])) for line in lines) for i in range(len(head) - 1)]
    return "\n".join("  ".join(str(c).ljust(w) for c, w in zip(line, widths)) + "  " + line[-1] for line in lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--harness", nargs="+", default=list(harnesses(0)))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--tasks", nargs="+", default=["fix-git"])
    parser.add_argument("--dataset", type=Path, default=CACHE / "terminal-bench")
    parser.add_argument("--state", type=Path, default=Path.home() / ".local/share/omr/harbor-engine")
    parser.add_argument("--jobs", type=Path, default=CACHE / "jobs")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--reasoning-effort", choices=("harness", "decider"), default="harness")
    parser.add_argument("--trace", type=Path)
    parser.add_argument(
        "--python", default=os.environ.get("OMR_PYTHON", str(Path.home() / ".local/share/omr/hermes-venv/bin/python"))
    )
    args = parser.parse_args()
    specs = harnesses(args.port)
    unknown = set(args.harness) - set(specs)
    if unknown:
        parser.error(f"unknown harness {', '.join(sorted(unknown))}; known: {', '.join(specs)}")
    for path in (args.state, args.jobs, args.state / "sock"):
        path.mkdir(parents=True, exist_ok=True)
    args.state, args.jobs, args.dataset = args.state.resolve(), args.jobs.resolve(), args.dataset.resolve()
    if not args.dataset.is_dir():
        subprocess.run(["harbor", "download", "terminal-bench@2.0", "-o", str(args.dataset.parent)], check=True)
    (args.state / "compose-mirror.json").write_text(json.dumps({"services": {"main": {"environment": VERIFIER_ENV}}}))
    helpers = (
        []
        if listening(47655, "172.17.0.1")
        else [
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(SAVINGS / "release_cache.py"),
                    str(Path.home() / ".cache/omr-tbench-releases"),
                    "172.17.0.1",
                    "47655",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        ]
    )
    engine = start_engine(args)
    sock = args.state / "sock" / "omr.sock"
    sock.unlink(missing_ok=True)
    # --trace FILE: raw requests to FILE, raw responses to FILE.out (headers carry the local key: debug only)
    helpers.append(
        subprocess.Popen(
            ["socat"]
            + (["-r", str(args.trace), "-R", f"{args.trace}.out"] if args.trace else [])
            + [f"UNIX-LISTEN:{sock},fork,mode=777", f"TCP:127.0.0.1:{args.port}"]
        )
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "OPENAI_API_KEY",
            "CODEX_API_KEY",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CODEX_AUTH_JSON_PATH",
            "CODEX_FORCE_AUTH_JSON",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
        )
    }
    key = (args.state / "key").read_text().strip()
    env.update(
        OMR_DESKTOP_KEY=key,
        ANTHROPIC_AUTH_TOKEN=key,
        OMR_TBENCH_PORT=str(args.port),
        PYTHONPATH=str(SAVINGS),
        OMR_HERMES_DIR=str(HERMES_DIR),
    )
    results = []
    try:
        for name in args.harness:
            rows = run_harness(name, specs[name], args, env)
            print(table(rows), flush=True)
            results += rows
            (args.jobs / "summary.json").write_text(json.dumps(results, indent=1))
    finally:
        for process in helpers + [engine]:
            process.terminate()
    print("\n" + table(results))
    sys.exit(0 if all(r["verdict"] != "fail" for r in results) else 1)


if __name__ == "__main__":
    main()
