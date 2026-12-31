#!/usr/bin/env python3
"""OMR as a model in the Hermes picker, and a replayable check that Hermes really goes through it.

    python hermes_omr.py serve [--state DIR] [--port 8766]
    python hermes_omr.py check [--state DIR] [--provider omr] [--model omr/economy omr/balanced omr/quality]

serve: headless OMR Desktop engine on 127.0.0.1:PORT exposing `omr/economy`, `omr/balanced` and `omr/quality` over
       Responses. The s1d1 decider picks gpt-6-luna, gpt-6.1-terra or gpt-6.1-sol (never below the profile's floor) on the ChatGPT subscription (~/.codex/auth.json) for each message.
       The local key is kept in STATE/key so the Hermes provider entry stays valid across restarts.
check: for each profile, two real Hermes turns on that provider (a file-tool turn, then a recall turn in the same session), then
       reads the engine receipts written meanwhile. Exit 0 only if both answers are right and every receipt of the
       run is a completed request of that profile. Wiring: USE-WITH-HERMES.md section 3.
"""

import argparse
import json
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".local" / "share" / "omr" / "hermes-engine"


def load_settings(path):
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or set(data) != {"levels", "score_cuts", "reasoning_effort"}:
            raise ValueError()
        levels, cuts = data["levels"], data["score_cuts"]
        if not isinstance(levels, list) or len(levels) != 3 or not isinstance(cuts, list) or len(cuts) != 2:
            raise ValueError()
        for row in levels:
            if not isinstance(row, dict) or set(row) != {"model", "input_price", "output_price"}:
                raise ValueError()
            if not isinstance(row["model"], str) or not re.fullmatch(r"[A-Za-z0-9_.:/@+~-]{1,256}", row["model"]):
                raise ValueError()
            if any(
                type(row[k]) not in (int, float) or not math.isfinite(row[k]) or row[k] < 0
                for k in ("input_price", "output_price")
            ):
                raise ValueError()
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in cuts) or not 0 < cuts[0] < cuts[1] <= 1:
            raise ValueError()
        if data["reasoning_effort"] not in ("harness", "decider"):
            raise ValueError()
        return data
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("Invalid OMR engine settings") from None


def serve(args):
    args.state.mkdir(parents=True, exist_ok=True)
    settings = load_settings(args.state / "settings.json")
    key_file = args.state / "key"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(36))
        key_file.chmod(0o600)
    sys.path.insert(0, str(HERE / "savings"))
    import run as savings  # chdirs to the repo; the engine needs that

    ladder = (
        [
            (row["model"], default[1], default[2], row["input_price"], row["output_price"])
            for row, default in zip(settings["levels"], savings.LADDER)
        ]
        if settings
        else None
    )
    _, server, model = savings.start(
        "ladder",
        args.state,
        None,
        None,
        port=args.port,
        key=key_file.read_text().strip(),
        reasoning_effort=args.reasoning_effort or (settings or {}).get("reasoning_effort", "harness"),
        ladder=ladder,
        score_cuts=settings["score_cuts"] if settings else None,
    )
    print(f"ready http://127.0.0.1:{server.server_port}/v1 {model}", flush=True)
    server.serve_forever()  # ponytail: subscription token read once at start; restart the service after `codex login`


def receipts(state):
    path = state / "receipts.jsonl"
    return path.read_text().splitlines() if path.exists() else []


def hermes(query, args, model, cwd, resume=None):
    cmd = [
        "hermes",
        "chat",
        "-Q",
        "--provider",
        args.provider,
        "-m",
        model,
        "-t",
        "file",
        "--max-turns",
        "6",
        "-q",
        query,
    ] + (["--resume", resume] if resume else [])
    out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=args.timeout, check=False)
    session = re.search(r"session_id:\s*(\S+)", out.stdout + out.stderr)
    return out.stdout, session.group(1) if session else None


def check(args):
    results = [check_one(args, model) for model in args.model]
    return 1 if any(results) else 0


def check_one(args, model):
    print(f"== {model}", flush=True)
    word = f"heron-{secrets.randbelow(10000):04d}"
    before = len(receipts(args.state))
    with tempfile.TemporaryDirectory(prefix="omr-hermes-check-") as work:
        Path(work, "note.txt").write_text(f"secret-word: {word}\n")
        first, session = hermes(
            "Read the file note.txt in the current directory with your file tool, "
            "then reply with the secret-word only.",
            args,
            model,
            work,
        )
        second, _ = (
            hermes(
                "Which secret-word did you read just before? Answer from memory, do not read the file again.",
                args,
                model,
                work,
                resume=session,
            )
            if session
            else ("", None)
        )
    time.sleep(1)
    new = [json.loads(line) for line in receipts(args.state)[before:]]
    for r in new:
        print(
            r["status"],
            r.get("profile"),
            r.get("model_observed") or r.get("model_requested"),
            r.get("effort_requested"),
            r.get("effort_transmitted"),
            r.get("reason"),
            r["usage"].get("input_tokens"),
        )
    failures = [
        msg
        for ok, msg in (
            (session, "no Hermes session id"),
            (word in first, f"turn 1 did not return {word}"),
            (word in second, f"turn 2 did not recall {word}"),
            (new, "no OMR receipt: Hermes did not go through OMR"),
            (
                all(r["status"] == "completed" and r.get("profile") == model.split("/")[-1] for r in new),
                "a receipt is not a completed omr request",
            ),
        )
        if not ok
    ]
    print("FAIL: " + "; ".join(failures) if failures else f"PASS: {len(new)} requests through OMR, session {session}")
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("serve", "check"))
    parser.add_argument("--state", type=Path, default=Path(os.environ.get("OMR_HERMES_STATE", STATE)))
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--reasoning-effort", choices=("harness", "decider"), default=None)
    parser.add_argument("--provider", default="omr")
    parser.add_argument("--model", nargs="+", default=["omr/economy", "omr/balanced", "omr/quality"])
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    sys.exit(serve(args) if args.command == "serve" else check(args))


if __name__ == "__main__":
    main()
