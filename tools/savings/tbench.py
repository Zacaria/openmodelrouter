#!/usr/bin/env python3
"""Terminal-Bench 2.0 through a headless OMR Desktop engine, scored by Harbor's own verifiers.

    python3 tbench.py select DATASET_DIR OUT.txt [--seed 20261118] [--count 30] [--difficulty easy,medium]
    python3 tbench.py run ARM STATE_DIR JOBS_DIR --dataset DATASET_DIR --tasks LIST.txt [-n 1] [--attempts 1] [--name JOB]
                          [--verifier-timeout-multiplier X] [--agent IMPORT_PATH]
                          [--reasoning-effort VALUE] [--agent-timeout-multiplier X]

DATASET_DIR is `harbor download terminal-bench@2.0`. Arms, all on the ChatGPT subscription through OMR:
  sol    gpt-6.1-sol at its default effort, always.
  terra  gpt-6.1-terra at effort medium, always (the fixed control).
  terra-harness  gpt-6.1-terra, forwarding the Codex effort.
  luna   gpt-6-luna at effort low, always (the cheapest rung of the ladder).
  omr    omr/economy with the managed s1d1 decider over run.LADDER (gpt-6-luna low, gpt-6.1-terra medium,
         gpt-6.1-sol). Since 19/11 the engine no longer applies the ladder's per-model efforts in a profile, so this
         arm now runs the same as omr-harness; it is kept to name the 18/11 results.
  omr-harness  omr/economy, reasoning_effort "harness": OMR forwards the effort Codex asks for.
  omr-decider  omr/economy, reasoning_effort "decider": the s1d1 decider picks the effort of each request.
  omr-conv: omr-harness after the conversation routing (earlier messages + session floor), s1d1.
  omr-jev-conv: the same with Jev, earlier messages sent (decider.conversation true) and the new-task question.
  omr-jev  omr-harness with TypeSafe jev-1.13.0 instead of s1d1 (TYPESAFE_API_KEY). Public benchmark prompts only.
  omr-imajev  omr-harness with imajev-4b on the tower GPU (tunnel 127.0.0.1:38769) instead of s1d1.
         Both get the SystemOne question of desktop_deciders.systemone_payload: one brief per candidate model.
  fusion-standard, fusion-high, fusion-max  s1d1 routing with that effort tier and the bench-only Fusion proxy.
  omr-trim  omr-harness with OMR_TRIM_TOOL_OUTPUTS (default 4096 here): the gateway trims old large tool outputs.
  omr-ctxmode  omr-harness with the context-mode MCP server and hooks set up in each container's Codex
         (OMR_CONTEXT_MODE_DIR = a host dir holding node_modules/context-mode, installed by the user; mounted read-only).
  sol-terra  omr/quality over the ladder: Sol on each new message, routine tool turns delegated to gpt-6.1-terra
         medium and back to Sol after a failed tool call (tool_delegation 2, docs/codex-desktop.md).
  sol-luna   the same with the tool turns delegated to gpt-6-luna low (tool_delegation 1).

OMR listens on 127.0.0.1 only. A socket in STATE_DIR/sock forwards to it and is mounted read-only at /omr
in each task container, where tbench_agent.OmrCodex bridges it back to a container-local port. The
subscription login stays in the engine on the host; Codex in the container only gets the engine's run key.
GitHub release downloads of the verifiers go through release_cache.py (same files, fetched once); start it
first, once for all arms: `python3 release_cache.py ~/.cache/omr-tbench-releases 172.17.0.1 47655`.
Receipts land in STATE_DIR/receipts.jsonl; costs come from Langfuse (tbench_report.py).
"""

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = {
    "sol": ("default", "gpt-6.1-sol", None, "harness"),
    "terra": ("default", "gpt-6.1-terra", "medium", "harness"),
    "terra-harness": ("default", "gpt-6.1-terra", None, "harness"),
    "luna": ("default", "gpt-6-luna", "low", "harness"),
    "omr": ("ladder", None, None, "harness"),
    "omr-harness": ("ladder", None, None, "harness"),
    "omr-conv": ("ladder", None, None, "harness"),
    "omr-jev-conv": ("ladder", None, None, "harness", "jev"),
    "fusion-standard": ("ladder", None, None, "harness"),
    "fusion-high": ("ladder", None, None, "harness"),
    "fusion-max": ("ladder", None, None, "harness"),
    "omr-decider": ("ladder", None, None, "decider"),
    "omr-jev": ("ladder", None, None, "harness", "jev"),
    "omr-imajev": ("ladder", None, None, "harness", "imajev"),
    "omr-trim": ("ladder", None, None, "harness"),
    "omr-ctxmode": ("ladder", None, None, "harness"),
    "sol-terra": ("ladder", None, None, "harness"),
    "sol-luna": ("ladder", None, None, "harness"),
}
DELEGATION = {"sol-terra": 2, "sol-luna": 1}  # omr/quality (Sol on every new message), tool turns delegated
CODEX = "0.167.0"  # same Codex CLI as the host and the earlier savings runs
CODEX_DIR = (
    Path.home()
    / ".local/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor"
    / "x86_64-unknown-linux-musl"
)
NODE_DIR = Path(shutil.which("node") or "/usr/bin/node").resolve().parents[1]
CACHE = ("172.17.0.1", 47655)  # release_cache.py on the Docker bridge
MIRROR = f"http://{CACHE[0]}:{CACHE[1]}"
VERIFIER_ENV = {
    "UV_INSTALLER_GITHUB_BASE_URL": MIRROR,
    "UV_PYTHON_INSTALL_MIRROR": f"{MIRROR}/astral-sh/python-build-standalone/releases/download",
}


def eligible(task):
    """The VM has ~6 GB free and one card's worth of time: no 8 GB tasks, no agent timeout above 30 min."""
    meta = tomllib.loads((task / "task.toml").read_text())
    memory = int(meta["environment"].get("memory", "2G").rstrip("G"))
    return memory <= 4 and meta["agent"]["timeout_sec"] <= 1800


def difficulty(task):
    return tomllib.loads((task / "task.toml").read_text())["metadata"]["difficulty"]


def select(args):
    pool = sorted(
        t.name
        for t in args.dataset.iterdir()
        if (t / "task.toml").exists()
        and eligible(t)
        and (not args.difficulty or difficulty(t) in args.difficulty.split(","))
    )
    chosen = sorted(random.Random(args.seed).sample(pool, min(args.count, len(pool))))
    args.out.write_text("".join(f"{name}\n" for name in chosen))
    print(f"{len(chosen)} of {len(pool)} eligible tasks (seed {args.seed}) -> {args.out}")


def run(args):
    sys.path.insert(0, str(HERE))
    import run as savings  # chdir to the repo, imports the engine

    mode, model_name, effort, reasoning_effort, *decider = ARMS[args.arm]
    args.state.mkdir(parents=True, exist_ok=True)
    if args.arm == "omr-trim":
        os.environ.setdefault("OMR_TRIM_TOOL_OUTPUTS", "4096")
    runtime, server, model = savings.start(
        mode,
        args.state,
        None,
        None,
        model_name,
        effort,
        reasoning_effort=reasoning_effort,
        decider=(decider or ["s1d1"])[0],
        conversation=args.arm.endswith("-conv"),
        effort_tier=args.arm.removeprefix("fusion-") if args.arm.startswith("fusion-") else None,
        **({"profile": "quality", "tool_delegation": DELEGATION[args.arm]} if args.arm in DELEGATION else {}),
    )
    sock_dir = args.state / "sock"
    sock_dir.mkdir(exist_ok=True)
    sock = sock_dir / "omr.sock"
    sock.unlink(missing_ok=True)
    front = server
    if args.arm.startswith("fusion-"):
        import fusion

        front = fusion.serve(
            server.server_port, runtime.key, args.state / "fusion.jsonl", args.arm.removeprefix("fusion-")
        )
    port = front.server_port  # the engine only accepts Host 127.0.0.1:<its port>, so reuse it in the container
    tasks = [line.strip() for line in args.tasks.read_text().splitlines() if line.strip()]
    job = {
        "job_name": args.name or f"{args.arm}-{args.series}",
        "jobs_dir": str(args.jobs.resolve()),
        "n_attempts": args.attempts,
        "n_concurrent_trials": args.concurrency,
        "verifier_timeout_multiplier": args.verifier_timeout_multiplier,
        "environment": {
            "type": "docker",
            "delete": True,
            "mounts": [
                {"type": "bind", "source": str(source), "target": target, "read_only": True}
                for source, target in ((sock_dir, "/omr"), (CODEX_DIR, "/omr-codex"), (NODE_DIR, "/omr-node"))
                + (((Path(os.environ["OMR_CONTEXT_MODE_DIR"]), "/omr-cm"),) if args.arm == "omr-ctxmode" else ())
            ],
        },
        "agents": [
            {
                "import_path": args.agent,
                "model_name": model,
                "skip_model_parsing": True,
                "kwargs": {
                    "version": CODEX,
                    "disable_web_search": True,
                    "config": {
                        "model_provider": "omr_desktop",
                        "model_providers": {
                            "omr_desktop": {
                                "name": "OMR Desktop",
                                "base_url": f"http://127.0.0.1:{port}/v1",
                                "wire_api": "responses",
                                "env_key": "OMR_DESKTOP_KEY",
                                "request_max_retries": 0,
                                "stream_max_retries": 0,
                                "supports_websockets": False,
                            }
                        },
                    },
                },
            }
        ],
        "datasets": [{"path": str(args.dataset.resolve()), "task_names": tasks}],
    }
    if args.reasoning_effort is not None:
        job["agents"][0]["kwargs"]["reasoning_effort"] = args.reasoning_effort
    if args.agent_timeout_multiplier is not None:
        job["agent_timeout_multiplier"] = args.agent_timeout_multiplier
    compose = args.state / "compose-mirror.json"
    compose.write_text(json.dumps({"services": {"main": {"environment": VERIFIER_ENV}}}))
    job["environment"]["extra_docker_compose"] = [str(compose)]
    config = args.state / "harbor-job.json"
    config.write_text(json.dumps(job, indent=1))
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CODEX_AUTH_JSON_PATH", "CODEX_FORCE_AUTH_JSON", "OPENAI_API_KEY", "CODEX_API_KEY")
    }
    env.update(OMR_DESKTOP_KEY=runtime.key, OMR_TBENCH_PORT=str(port), PYTHONPATH=str(HERE))
    # relative socket path: a long STATE_DIR would pass the 108-byte limit of a unix socket address
    bridge = subprocess.Popen(
        ["socat", f"UNIX-LISTEN:{sock.name},fork,mode=777", f"TCP:127.0.0.1:{port}"], cwd=sock_dir
    )
    try:
        code = subprocess.run([shutil.which("harbor"), "run", "-c", str(config), "-y"], env=env, check=False).returncode
    finally:
        bridge.terminate()
        if front is not server:
            front.shutdown()
        server.shutdown()
    sys.exit(code)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("select")
    s.add_argument("dataset", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--seed", type=int, default=20261118)
    s.add_argument("--count", type=int, default=30)
    s.add_argument("--difficulty", help="comma-separated, e.g. easy,medium; default: all")
    r = sub.add_parser("run")
    r.add_argument("arm", choices=ARMS)
    r.add_argument("state", type=Path)
    r.add_argument("jobs", type=Path)
    r.add_argument("--dataset", type=Path, required=True)
    r.add_argument("--tasks", type=Path, required=True)
    r.add_argument("--series", type=int, default=1)
    r.add_argument("-n", "--concurrency", type=int, default=1)
    r.add_argument("--attempts", type=int, default=1, help="trials per task in this job (series of one engine)")
    r.add_argument("--name", help="job name, default ARM-SERIES")
    r.add_argument("--agent", default="tbench_agent:OmrCodex")
    r.add_argument("--reasoning-effort")
    r.add_argument("--agent-timeout-multiplier", type=float)
    r.add_argument(
        "--verifier-timeout-multiplier",
        type=float,
        default=None,
        help="for replays of verifiers that timed out installing torch (900 s on this VM)",
    )
    args = parser.parse_args()
    for name, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, name, value.resolve())  # run.py changes directory on import
    select(args) if args.command == "select" else run(args)


if __name__ == "__main__":
    main()
