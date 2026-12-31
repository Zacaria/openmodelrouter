#!/usr/bin/env python3
"""Run and report the Codex Harbor reader experiment. Raw runs are private."""

import argparse
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socketserver
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import omr_langfuse
from tools import results
from tools.savings import claude_delegation, swebench, tbench, tbench_report

PORT = 38765
UPSTREAM = "https://chatgpt.com/backend-api/codex/responses"
AUTH = Path.home() / ".codex/auth.json"
READER = (
    "Investigate the repository and run tests. Use the shell freely, including temporary files outside the repository. "
    "Do not use apply_patch and do not modify repository sources. Report evidence and a suggested fix; the main agent implements it."
)


def config(arm, port=PORT, reader="/omr/reader.toml"):
    c = {
        "model_provider": "omr_desktop",
        "model_reasoning_effort": "medium",
        "model_providers": {
            "omr_desktop": {
                "name": "OMR Desktop",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "wire_api": "responses",
                "env_key": "OMR_DESKTOP_KEY",
                "request_max_retries": 2,
                "stream_max_retries": 2,
                "supports_websockets": False,
            }
        },
        "features": {"multi_agent": arm == "sol-luna"},
    }
    if arm == "sol-luna":
        c["agents"] = {
            "reader": {"description": "Read the repository and run tests for the main agent.", "config_file": reader}
        }
    return c


def reader_toml():
    return (
        'name = "reader"\nmodel = "gpt-6-luna"\nmodel_reasoning_effort = "low"\ndeveloper_instructions = '
        + json.dumps(READER)
        + "\n"
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Relay(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, state, key, upstream=UPSTREAM, auth=AUTH):
        self.state, self.key, self.upstream, self.auth = Path(state), key, upstream, Path(auth)
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.state.parent.stat().st_mode & 0o077:
            raise ValueError("State parent directory must be private")
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.state.stat().st_mode & 0o077:
            raise ValueError("State directory must be private")
        self.sockdir = self.state / "sock"
        self.sockdir.mkdir(exist_ok=True)
        (self.sockdir / "omr.sock").unlink(missing_ok=True)
        # /proc/self/fd avoids process-wide chdir while binding long paths.
        fd = os.open(self.sockdir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            super().__init__(f"/proc/self/fd/{fd}/omr.sock", Handler)
        finally:
            os.close(fd)
        (self.sockdir / "omr.sock").chmod(0o777)
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reject(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self.do_GET
        raise AttributeError(name)

    def do_GET(self):
        self.reject(404)

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_GET

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.reject(404)
        if not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + self.server.key):
            return self.reject(401)
        self.close_connection = True
        status, usage, model, quota, completed = 502, None, None, {}, False
        thread = self.headers.get("thread-id") or self.headers.get("session-id")
        thread = hashlib.sha256(thread.encode()).hexdigest()[:16] if thread else None
        requested, effort = None, None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0:
                raise ValueError("invalid length")
            body = self.rfile.read(length)
            try:
                obj = json.loads(body)
                if isinstance(obj, dict):
                    requested = obj.get("model") if isinstance(obj.get("model"), str) else None
                    reasoning = obj.get("reasoning")
                    effort = (
                        reasoning.get("effort")
                        if isinstance(reasoning, dict) and isinstance(reasoning.get("effort"), str)
                        else None
                    )
            except (ValueError, UnicodeDecodeError):
                pass
            tokens = json.loads(self.server.auth.read_text())["tokens"]
            excluded = {
                "host",
                "authorization",
                "content-length",
                "connection",
                "accept-encoding",
                "cookie",
                "chatgpt-account-id",
            }
            headers = {k: v for k, v in self.headers.items() if k.lower() not in excluded}
            headers.update(
                {"Authorization": "Bearer " + tokens["access_token"], "chatgpt-account-id": tokens["account_id"]}
            )
            req = urllib.request.Request(self.server.upstream, data=body, headers=headers, method="POST")
            try:
                response = urllib.request.build_opener(NoRedirect).open(req, timeout=300)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status = response.status
                quota = {
                    k.lower(): v
                    for k, v in response.headers.items()
                    if k.lower().startswith("x-codex-") and k.lower().endswith("-used-percent")
                }
                self.send_response(status)
                self.send_header("Content-Type", response.headers.get("Content-Type", "text/event-stream"))
                self.send_header("Connection", "close")
                self.end_headers()
                for line in response:
                    if line.startswith(b"data:"):
                        try:
                            event = json.loads(line[5:])
                            if event.get("type") == "response.completed":
                                result = event.get("response") or {}
                                model, usage = result.get("model"), result.get("usage")
                                completed = True
                        except (ValueError, AttributeError):
                            pass
                    self.wfile.write(line)
                    self.wfile.flush()
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            if status == 502:
                try:
                    self.reject(502)
                except OSError:
                    pass
        finally:
            row = {
                "ts": datetime.datetime.now(datetime.UTC).isoformat(),
                "status": status,
                "thread": thread,
                "effort": effort,
                "requested_model": requested,
                "model": model,
                "usage": usage,
                "quota": quota,
                "completed": completed,
            }
            with self.server.lock, (self.server.state / "responses.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def result(job):
    paths = sorted(job.glob("*/result.json"))
    return json.loads(paths[0].read_text()) if len(paths) == 1 else {}


def finished(job, state):
    r = result(job)
    reward = ((r.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    exc = (r.get("exception_info") or {}).get("exception_type")
    return (
        reward is not None
        and exc in (None, "AgentTimeoutError")
        and any(x.get("completed", x.get("usage") is not None) for x in read_jsonl(state / "responses.jsonl"))
    )


def remove_images(task_dir):
    built = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}"], capture_output=True, text=True, check=True
    ).stdout.split()
    name = task_dir.name.lower()
    images = [
        i
        for i in [swebench.base_image(task_dir)]
        + [x for x in built if x.startswith(name + "__") and x.endswith("__env-main")]
        if i
    ]
    if images:
        subprocess.run(["docker", "rmi", *images], capture_output=True, check=False)


def run(args):
    root = args.runs.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise ValueError("RUNS must be private")
    harbor = shutil.which("harbor")
    if not harbor:
        raise RuntimeError("harbor not found")
    arms = args.arms.split(",")
    if not arms or len(set(arms)) != len(arms) or any(a not in ("sol", "sol-luna") for a in arms):
        raise ValueError("Invalid arms")
    tasks = claude_delegation.tasks()
    if args.task and args.task not in tasks:
        raise ValueError("Unknown task")
    failures = 0
    for index, task in enumerate(tasks):
        if args.task and args.task != task:
            continue
        for arm in arms[:: 1 if index % 2 == 0 else -1]:
            job = root / "jobs" / arm / task
            state = root / "state" / arm / task
            if finished(job, state):
                failures = 0
                continue
            if job.exists() or state.exists():
                stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
                dest = root / "aborted" / stamp / arm / task
                dest.mkdir(parents=True)
                if job.exists():
                    shutil.move(str(job), dest / "job")
                if state.exists():
                    shutil.move(str(state), dest / "state")
            data_root = subprocess.run(
                ["docker", "info", "--format", "{{.DockerRootDir}}"], check=True, capture_output=True, text=True
            ).stdout.strip()
            if shutil.disk_usage(data_root).free < 20_000_000_000:
                return 3
            state.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            if state.parent.stat().st_mode & 0o077:
                raise ValueError("State parent directory must be private")
            state.mkdir(mode=0o700)
            key = secrets.token_urlsafe(32)
            relay = Relay(state, key)
            (relay.sockdir / "reader.toml").write_text(reader_toml())
            threading.Thread(target=relay.serve_forever, daemon=True).start()
            compose = state / "compose.json"
            compose.write_text(json.dumps({"services": {"main": {"environment": tbench.VERIFIER_ENV}}}))
            job.parent.mkdir(parents=True, exist_ok=True)
            spec = {
                "job_name": task,
                "jobs_dir": str(job.parent),
                "n_attempts": 1,
                "n_concurrent_trials": 1,
                "environment": {
                    "type": "docker",
                    "delete": True,
                    "extra_docker_compose": [str(compose)],
                    "mounts": [
                        {"type": "bind", "source": str(src), "target": dst, "read_only": True}
                        for src, dst in (
                            (relay.sockdir, "/omr"),
                            (tbench.CODEX_DIR, "/omr-codex"),
                            (tbench.NODE_DIR, "/omr-node"),
                        )
                    ],
                },
                "agents": [
                    {
                        "import_path": "codex_harbor_agent:DirectCodex",
                        "model_name": "gpt-6.1-sol",
                        "skip_model_parsing": True,
                        "override_timeout_sec": args.timeout,
                        "kwargs": {"version": tbench.CODEX, "disable_web_search": True, "config": config(arm)},
                    }
                ],
                "datasets": [{"path": str(args.dataset.resolve()), "task_names": [task]}],
            }
            jobconfig = state / "harbor-job.json"
            jobconfig.write_text(json.dumps(spec))
            env = {
                k: v
                for k, v in os.environ.items()
                if k
                not in (
                    "CODEX_AUTH_JSON_PATH",
                    "CODEX_FORCE_AUTH_JSON",
                    "OPENAI_API_KEY",
                    "CODEX_API_KEY",
                    "OPENAI_BASE_URL",
                )
            }
            env.update(
                OMR_DESKTOP_KEY=key,
                OMR_TBENCH_PORT=str(PORT),
                PYTHONPATH=str(Path(__file__).resolve().parent),
                BENCH_ARM=arm,
            )
            try:
                subprocess.run([harbor, "run", "-c", str(jobconfig), "-y"], env=env, check=False)
            finally:
                relay.shutdown()
                relay.server_close()
                remove_images(args.dataset / task)
            failures = 0 if finished(job, state) else failures + 1
            if failures >= 3:
                return 3
    return 0


def rollout_stats(job, responses):
    children, deviations, network = set(), 0, 0
    pattern = re.compile(r"pip install|git fetch|git clone|git pull|curl |wget ")
    for path in job.glob("*/agent/sessions/**/*.jsonl"):
        events = read_jsonl(path)
        meta = next((e.get("payload", {}) for e in events if e.get("type") == "session_meta"), {})
        source = meta.get("source") or {}
        child = (
            isinstance(source, dict)
            and isinstance(source.get("subagent"), dict)
            and isinstance(source["subagent"].get("thread_spawn"), dict)
        )
        if child and meta.get("id"):
            children.add(hashlib.sha256(meta["id"].encode()).hexdigest()[:16])
        start = meta.get("subagent_history_start_ordinal") if child else None
        for e in events:
            if start is not None and (not isinstance(e.get("ordinal"), int) or e["ordinal"] < start):
                continue
            p = e.get("payload") or {}
            if e.get("type") != "response_item" or p.get("type") not in ("function_call", "custom_tool_call"):
                continue
            # Codex 0.167 runs tools from a JavaScript `exec` call, so the tool name can sit inside its input.
            call = str(p.get("arguments") or p.get("input") or "")
            if child and (p.get("name") == "apply_patch" or "apply_patch" in call):
                deviations += 1
            if p.get("name") in ("exec", "shell", "shell_command", "exec_command", "container.exec") and pattern.search(
                call
            ):
                network += 1
    return {
        "delegations": len(children),
        "child_requests": sum(r.get("thread") in children for r in responses if r.get("thread")),
        "reader_deviations": deviations,
        "network_commands": network,
    }


def make_row(job, state, arm, task, ident, excluded=None):
    r = result(job)
    responses = read_jsonl(state / "responses.jsonl")
    prices = json.loads((Path(__file__).parent / "codex-prices.json").read_text())["models"]
    groups = defaultdict(list)
    for x in responses:
        model = x.get("model")
        groups[("subagent" if model == "gpt-6-luna" else "agent", model, x.get("effort"))].append(x)
    models = []
    for (role, model, effort), entries in groups.items():
        usages = [omr_langfuse.usage_details(e.get("usage")) for e in entries if isinstance(e.get("usage"), dict)]

        def total(field, usages=usages):
            return sum(u[field] for u in usages) if usages and all(field in u for u in usages) else None

        fields = {k: total(k) for k in ("input", "input_cache_read", "input_cache_creation", "output")}
        price = omr_langfuse.find_model(prices, model) if model else None
        costs = [omr_langfuse.baseline_cost(u, price) for u in usages] if price else []
        cost = (
            sum(c for c, missing in costs)
            if costs and all(not missing and "input" in u and "output" in u for (c, missing), u in zip(costs, usages))
            else None
        )
        models.append(
            results.usage(
                role=role,
                model=model,
                effort=effort,
                requests=len(entries),
                input_tokens=fields["input"],
                cache_read_tokens=fields["input_cache_read"],
                cache_write_tokens=fields["input_cache_creation"],
                output_tokens=fields["output"],
                usd=cost,
                requests_without_usage=len(entries) - len(usages),
            )
        )
    reward = ((r.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    return results.trial(
        id=ident,
        task=task,
        client="codex",
        arm=arm,
        series=1,
        started_at=r.get("started_at") or (responses[0].get("ts") if responses else None),
        solved=reward == 1.0 if reward is not None else None,
        error=(r.get("exception_info") or {}).get("exception_type"),
        excluded=excluded,
        duration_s=tbench_report.seconds(r.get("agent_execution")),
        requests=len(responses),
        usd=sum(m["usd"] for m in models) if models and all(m["usd"] is not None for m in models) else None,
        models=models,
        details=rollout_stats(job, responses),
    )


def report(runs, folder):
    runs = Path(runs)
    rows = []
    counts = defaultdict(int)
    for state in sorted((runs / "aborted").glob("*/*/*/state")):
        task, arm = state.parent.name, state.parent.parent.name
        if not read_jsonl(state / "responses.jsonl"):
            continue
        counts[arm, task] += 1
        rows.append(
            make_row(
                state.parent / "job",
                state,
                arm,
                task,
                f"{arm}/{task}/1/{counts[arm, task]}",
                "Essai interrompu ou erreur d’infrastructure",
            )
        )
    for state in sorted((runs / "state").glob("*/*")):
        arm, task = state.parent.name, state.name
        if not read_jsonl(state / "responses.jsonl"):
            continue
        job = runs / "jobs" / arm / task
        rows.append(
            make_row(
                job,
                state,
                arm,
                task,
                f"{arm}/{task}/1",
                None if finished(job, state) else "Essai interrompu ou erreur d’infrastructure",
            )
        )
    results.write_trials(folder, rows)
    for arm in ("sol", "sol-luna"):
        selected = [r for r in rows if r["arm"] == arm and not r["excluded"]]
        costs = defaultdict(float)
        for row in selected:
            for m in row["models"]:
                if m["usd"] is not None:
                    costs[m["model"]] += m["usd"]
        durations = [r["duration_s"] for r in selected if r["duration_s"] is not None]
        print(
            json.dumps(
                {
                    "arm": arm,
                    "trials": len(selected),
                    "solved": sum(r["solved"] is True for r in selected),
                    "usd": sum(r["usd"] for r in selected) if all(r["usd"] is not None for r in selected) else None,
                    "usd_by_model": dict(costs),
                    "delegations": sum(r["details"]["delegations"] for r in selected),
                    "mean_seconds": sum(durations) / len(durations) if durations else None,
                }
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("runs", type=Path)
    r.add_argument("--dataset", type=Path, required=True)
    r.add_argument("--task")
    r.add_argument("--arms", default="sol,sol-luna")
    r.add_argument("--timeout", type=int, default=3000)
    p = sub.add_parser("report")
    p.add_argument("runs", type=Path)
    p.add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        return run(args)
    report(args.runs, args.folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
