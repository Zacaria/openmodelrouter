"""Runs inside the container: one conversation, one `hermes chat` per turn on the same session.

stdin: {"token", "conversation": {"name", "turns"}, "checks": source of the hidden tests}. They stay in memory,
so the agent cannot read the expected answers. /bench is read-only, /out receives the raw run.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path(os.environ["HERMES_HOME"])
OUT = Path("/out")


def redact(text, secrets):
    for value in sorted((v for v in secrets if v), key=len, reverse=True):
        text = text.replace(value, "***")
    return text


def env_lines(values):
    lines = []
    for key, value in values.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError("invalid environment key")
        if not isinstance(value, str) or "\n" in value or "\r" in value or "\x00" in value:
            raise ValueError("invalid environment value")
        lines.append(f"{key}={json.dumps(value)}\n")
    return "".join(lines)


def run(argv, cwd, timeout, env=None):
    try:
        p = subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode(errors="replace"), "timeout"


def usage_lines(calls, seen, wait=30, quiet=3):
    """Lines of the usage record. The hook runs in the gateway service and can write after `hermes chat` returns."""
    lines = calls.read_text().splitlines()
    end, changed = time.monotonic() + wait, time.monotonic()
    while time.monotonic() < end and (len(lines) <= seen or time.monotonic() - changed < quiet):
        time.sleep(min(0.2, quiet))
        fresh = calls.read_text().splitlines()
        if len(fresh) != len(lines):
            lines, changed = fresh, time.monotonic()
    return lines


def judge(turn, answer, repo, checks):
    """Missing expected strings and failed hidden tests. Empty list: the turn passes."""
    missing = [
        f"answer: {pattern}" for pattern in turn.get("expect", []) if not re.search(pattern, answer, re.IGNORECASE)
    ]
    if turn.get("check"):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "checks.py").write_text(checks)
            env = {**os.environ, "PYTHONPATH": f"{repo}:{tmp}", "PYTHONDONTWRITEBYTECODE": "1"}
            code, _, err = run([sys.executable, "-m", "unittest", f"checks.{turn['check']}"], repo, 120, env)
        if code:
            missing.append(f"check: {turn['check']}: {err[-600:]}")
    return missing


def main():
    job = json.load(sys.stdin)
    extra_env = job.get("env", {})
    if "CLAUDE_CODE_OAUTH_TOKEN" in extra_env:
        raise ValueError("token must not be overridden")
    values = {"CLAUDE_CODE_OAUTH_TOKEN": job["token"], **extra_env}
    env_text = env_lines(values)
    secrets = list(values.values())
    Path(os.environ["HOME"]).mkdir(parents=True, exist_ok=True)
    HOME.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for source in ("/opt/mirror", "/bench/home", "/overlay"):
        if Path(source).is_dir():
            shutil.copytree(source, HOME, dirs_exist_ok=True)
    repo_name = job["conversation"].get("repo")
    if repo_name is not None and (
        not isinstance(repo_name, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo_name)
    ):
        raise ValueError("invalid repo name")
    repo = HOME / "workspace" / (repo_name if repo_name is not None else "colis")
    shutil.copytree(f"/opt/repos/{repo_name}" if repo_name is not None else "/bench/repo", repo)
    for argv in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=bench", "-c", "user.email=bench@localhost", "commit", "-qm", "Initial"],
    ):
        subprocess.run(["git", *argv], cwd=repo, check=True)
    calls = OUT / "calls.jsonl"
    calls.touch()
    # `hermes chat` talks to the container's gateway service, which reads the login from this file.
    with (HOME / ".env").open("a", encoding="utf-8") as f:
        f.write("\n" + env_text)
    (HOME / ".env").chmod(0o600)
    session, seen = None, 0
    for n, turn in enumerate(job["conversation"]["turns"], 1):
        if n > 1 and not session:
            sys.exit("cannot resume without a session")
        argv = [
            "hermes",
            "chat",
            "--format",
            "stream-json",
            "--yolo",
            "-q",
            turn["ask"],
            *(["--resume", session] if session else []),
        ]
        started = datetime.datetime.now(datetime.UTC).isoformat()
        clock = time.monotonic()
        code, out, err = run(argv, repo, 600)
        seconds = round(time.monotonic() - clock, 1)
        for name, text in (("events.jsonl", out), ("stderr.txt", err)):
            (OUT / f"{n:02}-{name}").write_text(redact(text, secrets), encoding="utf-8")
        events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        result = next((e for e in reversed(events) if e.get("type") == "result"), {})
        session = result.get("session_id") or session
        lines = usage_lines(calls, seen)
        failed = [redact(item, secrets) for item in judge(turn, result.get("text", ""), repo, job["checks"])]
        if code:
            failed.append(f"exit: {code}")
        row = {
            "turn": n,
            "kind": turn["kind"],
            "started_at": started,
            "seconds": seconds,
            "exit": code,
            "session": session,
            "failed": failed,
            "tools": sum(e.get("type") == "tool_use" for e in events),
            "calls": [json.loads(c) for c in lines[seen:]],
        }
        seen = len(lines)
        with (OUT / "turns.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(n, turn["kind"], "ok" if not failed else failed, f"{seconds}s", len(row["calls"]), "calls", flush=True)
        if not row["calls"]:
            sys.exit(f"turn {n}: no model call\n{redact(err[-1500:], secrets)}")
    diff = subprocess.run(
        "git add -A && git diff --cached", shell=True, cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    (OUT / "final.diff").write_text(redact(diff, secrets), encoding="utf-8")


if __name__ == "__main__":
    main()
