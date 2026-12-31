#!/usr/bin/env python3
"""Run the savings tasks once through a headless OMR Desktop engine.

    python run.py default|routed|local|ladder STATE_DIR RESULT.json [--set tuning|validation] [--tasks 01,05]
                  [--model NAME] [--local-url URL --local-model NAME] [--task-dir DIR --keep DIR]

default: Codex CLI -> OMR Desktop -> one ChatGPT subscription model (--model), always.
routed:  Codex CLI -> OMR Desktop (`omr/economy`, managed s1d1 decider) -> local model or gpt-6-luna.
local:   Codex CLI -> OMR Desktop -> the local model, always (free; shows what the local model can solve).
ladder:  Codex CLI -> OMR Desktop (`omr/economy`, managed s1d1 decider) -> one of LADDER, all on the
         subscription: the decider's level picks the model and its effort.

tasks/tuning/ is the set the decider was tuned on; tasks/validation/ is never used for tuning.

Each task is copied to a scratch directory, Codex runs once on its prompt, then the pristine
check.sh decides pass/fail. --task-dir runs tasks kept outside the repository (real requests): each task holds
prompt.txt, src/ (the starting tree) and optionally check.sh; without check.sh, `passed` is null and the task is
judged afterwards from what --keep preserved (the work tree and Codex's last message).
Receipts land in STATE_DIR/receipts.jsonl; costs come from Langfuse afterwards (omr_langfuse.py export + report), not from this script.
Needs the repo's Python deps for the decider (requirements-s1d1.txt) and ~/.codex/auth.json.
"""

import argparse
import base64
import datetime
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TASKS = HERE / "tasks"
MODEL = "gpt-6-luna"
# (model, decider level, effort, API price in/out per million tokens), as in Langfuse. Level 3 is gpt-6.1-sol at its own
# default effort, exactly what `default --model gpt-6.1-sol` runs, so the ladder only ever steps down.
LADDER = [
    ("gpt-6-luna", 1, "low", 0.10, 0.50),
    ("gpt-6.1-terra", 2, "medium", 1.0, 5.0),
    ("gpt-6.1-sol", 3, None, 2.0, 10.0),
]
sys.path.insert(0, str(REPO))
os.chdir(REPO)  # desktop_pi.executable() resolves the pi-ai adapter next to the sources
import desktop_managed
import omr
from desktop_engine import Runtime, decider_identity, default_config

# Remote SystemOne deciders: (mode, name, url, model). Imajev is the tower GPU through the VM's SSH tunnel.
DECIDERS = {
    "jev": ("byok", "TypeSafe Jev", "https://api.typesafe.ai/v1", "jev-1.13.0"),
    "imajev": ("server", "Imajev tower", "http://127.0.0.1:38769/v1", "imajev-4b"),
}


def now():
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def subscription_credentials():
    with open(Path.home() / ".codex" / "auth.json") as auth_file:
        auth = json.load(auth_file)["tokens"]
    claims = json.loads(base64.urlsafe_b64decode(auth["access_token"].split(".")[1] + "=="))
    return {
        "access": auth["access_token"],
        "refresh": "not-used-in-this-run",  # never rotate the shared login
        "expires": int(claims["exp"]) * 1000,
        "accountId": auth["account_id"],
    }


def headless_codex(runtime, connection_id):
    """Copy the Codex login and re-read ~/.codex/auth.json whenever the copied JWT has expired."""
    load = lambda: json.dumps(subscription_credentials())
    runtime.secrets[connection_id] = load()
    runtime.subscription_reload[connection_id] = load


CODEX_URL = "https://chatgpt.com/backend-api/codex"


def stable_id(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "omr-headless:" + json.dumps(parts)))


def subscription_model(upstream, quality, effort, input_price, output_price):
    # The pi-ai adapter speaks Chat Completions and Anthropic Messages to the Codex backend as well.
    return {
        "id": stable_id(stable_id("codex", CODEX_URL, "pi-ai"), upstream, quality, effort),
        "upstream": upstream,
        "protocols": ["responses", "chat", "anthropic"],
        "enabled": True,
        "tools": True,
        "image": upstream in {"gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol"},
        "quality": quality,
        "input_price": input_price,
        "output_price": output_price,
        "effort": effort,
    }


def start(
    arm,
    state,
    local_url,
    local_model,
    model_name=MODEL,
    effort=None,
    port=0,
    key=None,
    reasoning_effort="harness",
    decider="s1d1",
    profile="economy",
    tool_delegation=None,
    conversation=False,
    effort_tier=None,
    ladder=None,
    score_cuts=None,
):
    runtime = Runtime(state, key or secrets.token_urlsafe(36))
    if score_cuts is not None:
        runtime.managed.score_cuts = tuple(score_cuts)
    codex = {
        "id": stable_id("codex", CODEX_URL, "pi-ai"),
        "name": "Codex · abonnement ChatGPT",
        "url": CODEX_URL,
        "transport": "pi-ai",
        "subscription": "codex",
        "models": [subscription_model(*row) for row in (LADDER if ladder is None else ladder)]
        if arm == "ladder"
        else [subscription_model(model_name, 3, effort, 1.25, 10)],
    }
    config = default_config()
    if effort_tier is not None:
        config["effort_tier"] = effort_tier
        config["cascade_accept"] = int(os.environ.get("OMR_FUSION_ACCEPT", "3"))
    config["reasoning_effort"] = reasoning_effort
    config["tool_delegation"] = tool_delegation
    config["conversation_messages"] = 3 if conversation else 0  # -conv arms of the 20/12 bench
    config["connections"] = [codex]
    consent = None
    if arm in ("routed", "local"):
        local = {
            "id": stable_id("local", local_url, None),
            "name": "Tour (Ollama)",
            "url": local_url,
            "models": [
                {
                    "id": stable_id(stable_id("local", local_url, None), local_model, 1, None),
                    "upstream": local_model,
                    "protocols": ["responses"],
                    "enabled": True,
                    "tools": True,
                    "quality": 1,
                    "input_price": 0,
                    "output_price": 0,
                    "effort": None,
                }
            ],
        }
        config["connections"] = [local] if arm == "local" else [local, codex]
    if arm in ("routed", "ladder") and decider in DECIDERS:
        # Jev: public benchmark prompts only; earlier turns go to TypeSafe only when conversation is enabled.
        mode, name, url, model = DECIDERS[decider]
        server = {"id": stable_id(decider, url, None), "name": name, "url": url, "models": []}
        config["connections"].append(server)
        config["decider"] = {
            "mode": mode,
            "protocol": decider,
            "connection": server["id"],
            "model": model,
            "consent": True,
        }
        if conversation:
            config["decider"]["conversation"] = True
        consent = decider_identity(config)
    elif arm in ("routed", "ladder"):
        config["decider"] = {"mode": "managed", "model": desktop_managed.CHECKPOINT, "consent": True}
        consent = {"mode": "managed", "model": desktop_managed.CHECKPOINT}
    runtime.save_config(config, runtime.revision, consent_for=consent)
    headless_codex(runtime, codex["id"])
    if decider == "jev":
        runtime.secrets[config["decider"]["connection"]] = os.environ["TYPESAFE_API_KEY"]
    if arm in ("routed", "ladder") and decider not in DECIDERS:
        # Hugging Face downloads fail now and then under load: reuse a verified copy, retry before giving up
        seed = Path.home() / ".cache" / "omr-s1d1" / runtime.managed.directory.name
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
        snapshot = runtime.managed.snapshot()
        print("decider", snapshot["status"], flush=True)
        if snapshot["status"] != "ready":
            # without a decider every request fails managed_not_running and the trial scores 0 for nothing
            raise SystemExit(f"decider {snapshot['status']}: {snapshot.get('error')}")
    server = ThreadingHTTPServer(
        ("127.0.0.1", port),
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
    threading.Thread(target=server.serve_forever, daemon=True).start()
    direct = local if arm == "local" else codex
    model = f"omr/{profile}" if arm in ("routed", "ladder") else f"direct/{direct['id']}/{direct['models'][0]['id']}"
    return runtime, server, model


def run_task(task, port, key, model, scratch, codex_timeout):
    work = scratch / "work" / task.name
    # Only tasks kept outside the repository nest their tree in src/; 38-rust-dedup is a crate whose own src/ is part of it.
    nested = TASKS not in task.parents and (task / "src").is_dir()
    shutil.copytree(task / "src" if nested else task, work, symlinks=True)
    home = scratch / "codex-home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(
        f'model = "{model}"\nmodel_provider = "omr_desktop"\n[model_providers.omr_desktop]\n'
        f'name = "OMR Desktop"\nbase_url = "http://127.0.0.1:{port}/v1"\nwire_api = "responses"\n'
        'env_key = "OMR_DESKTOP_KEY"\nrequest_max_retries = 0\nstream_max_retries = 0\nsupports_websockets = false\n'
    )
    env = dict(os.environ, CODEX_HOME=str(home), OMR_DESKTOP_KEY=key)
    prompt = (task / "prompt.txt").read_text().strip()
    started = now()
    t0 = time.monotonic()
    try:
        agent = subprocess.run(
            [
                "codex",
                "exec",
                "--skip-git-repo-check",
                "--sandbox",
                "workspace-write",
                "--output-last-message",
                str(scratch / "work" / f"{task.name}.last.txt"),
                prompt,
            ],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=codex_timeout,
            check=False,
        )
        agent_status = f"exit {agent.returncode}"
    except subprocess.TimeoutExpired:
        agent_status = "timeout"
    seconds = round(time.monotonic() - t0, 1)
    ended = now()
    for name in ("check.sh", ".tests.sha256"):  # the agent never gets to change what judges it
        if (task / name).exists():
            shutil.copy2(task / name, work / name)
    if not (task / "check.sh").exists():
        return {
            "task": task.name,
            "passed": None,
            "agent": agent_status,
            "seconds": seconds,
            "started": started,
            "ended": ended,
        }
    try:
        check = subprocess.run(["bash", "check.sh"], cwd=work, capture_output=True, text=True, timeout=90, check=False)
        passed = check.returncode == 0
    except subprocess.TimeoutExpired:
        passed = False
    return {
        "task": task.name,
        "passed": passed,
        "agent": agent_status,
        "seconds": seconds,
        "started": started,
        "ended": ended,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("arm", choices=("default", "routed", "local", "ladder"))
    parser.add_argument("state", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--set", default="validation", choices=("tuning", "validation"))
    parser.add_argument("--tasks")
    parser.add_argument("--model", default=MODEL, help="subscription model of the default arm")
    parser.add_argument("--codex-timeout", type=int, default=900)
    parser.add_argument("--task-dir", type=Path, help="tasks kept outside the repository, instead of tasks/SET")
    parser.add_argument("--keep", type=Path, help="keep work trees and last messages here instead of a temporary dir")
    parser.add_argument("--local-url", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--local-model", default="omr-hermes-qwen3-4b:ctx8192")
    args = parser.parse_args()
    wanted = set(args.tasks.split(",")) if args.tasks else None
    source = args.task_dir or TASKS / args.set
    tasks = [t for t in sorted(source.iterdir()) if t.is_dir() and (wanted is None or t.name[:2] in wanted)]
    args.state.mkdir(parents=True, exist_ok=True)
    runtime, server, model = start(args.arm, args.state, args.local_url, args.local_model, args.model)
    results = []
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="omr-savings-", dir=os.environ.get("TMPDIR")) as temporary:
        scratch = str(args.keep or temporary)
        for task in tasks:
            row = run_task(task, server.server_port, runtime.key, model, Path(scratch), args.codex_timeout)
            results.append(row)
            print(json.dumps(row), flush=True)
            args.result.write_text(
                json.dumps(
                    {
                        "arm": args.arm,
                        "model": args.model
                        if args.arm == "default"
                        else "omr/economy"
                        if args.arm in ("routed", "ladder")
                        else model,
                        "set": "external" if args.task_dir else args.set,
                        "tasks": results,
                    },
                    indent=1,
                )
            )
    print(f"passed {sum(bool(r['passed']) for r in results)}/{len(results)}", flush=True)
    server.shutdown()


if __name__ == "__main__":
    main()
