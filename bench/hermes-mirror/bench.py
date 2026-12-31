#!/usr/bin/env python3
"""Launch, report and publish Hermes mirror benchmark runs."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parents[1]
sys.path.insert(0, str(ROOT))
from tools import results

PRICES = {
    "claude-opus-5-6": (4.0, 5.0, 8.0, 0.20, 20.0),
    "claude-sonnet-5-6": (2.0, 2.5, 4.0, 0.10, 10.0),
    "claude-haiku-5-5": (0.10, 0.125, 0.20, 0.01, 0.50),
}
TOKENS = ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")


def normalize_model(name):
    return re.sub(r"\[[^\[\]]+\]$", "", name) if name else name


def price_call(call):
    model = normalize_model(call.get("response_model") or call.get("model"))
    usage = call.get("usage")
    if model not in PRICES or not isinstance(usage, dict) or not usage:
        return None
    inp, read, write, out = (usage.get(k, 0) or 0 for k in TOKENS)
    rates = PRICES[model]
    if model == "claude-haiku-5-5" and (usage.get("prompt_tokens") or 0) > 100000:
        rates = (0.50, 0.625, 1.0, 0.05, 2.50)
    five = sum(n for ttl, n in (usage.get("cache_write_by_ttl") or []) if ttl == "5m")
    if five > write:
        raise ValueError("5m cache writes exceed total cache writes")
    return (inp * rates[0] + five * rates[1] + (write - five) * rates[2] + read * rates[3] + out * rates[4]) / 1000000


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize_run(run_dir, conv_spec=None):
    rows = read_rows(Path(run_dir) / "turns.jsonl")
    per_turn, grouped = [], {}
    main_session = next((r.get("session") for r in rows if r.get("session")), None)
    costs = []
    for row in rows:
        calls = row["calls"]
        totals = {k: sum((c.get("usage") or {}).get(k, 0) or 0 for c in calls) for k in TOKENS}
        prices = [price_call(c) for c in calls]
        costs.extend(prices)
        peak = max((sum((c.get("usage") or {}).get(k, 0) or 0 for k in TOKENS[:3]) for c in calls), default=0)
        event_file = Path(run_dir) / f"{row['turn']:02}-events.jsonl"
        events = read_rows(event_file) if event_file.exists() else None
        rereads = (
            sum(e.get("type") == "tool_use" and e.get("name") == "omr_buffer_query" for e in events)
            if events is not None
            else None
        )
        buffered = (
            sum(
                e.get("type") == "tool_result"
                and e.get("name") != "omr_buffer_query"
                and bool(
                    re.search(
                        r"Buffer b\d+ \((terminal|execute_code|read_file|search_files)\): \d+ chars",
                        e.get("output") or "",
                    )
                )
                for e in events
            )
            if events is not None
            else None
        )
        per_turn.append(
            {
                "turn": row["turn"],
                "kind": row["kind"],
                "passed": not row["failed"] and row["exit"] == 0,
                "failed": row["failed"],
                "requests": len(calls),
                "tools": row["tools"],
                "buffered": buffered,
                "rereads": rereads,
                **totals,
                "peak_context_tokens": peak,
                "usd": None if None in prices else round(sum(prices), 6),
                "duration_s": row["seconds"],
            }
        )
        for call, cost in zip(calls, prices):
            role = (
                "agent"
                if main_session and call.get("kind") == "main" and call.get("session_id") == main_session
                else "subagent"
            )
            key = (role, normalize_model(call.get("response_model") or call.get("model")), call.get("effort"))
            if key not in grouped:
                grouped[key] = results.usage(
                    role=role,
                    model=key[1],
                    effort=key[2],
                    requests=0,
                    **dict.fromkeys(TOKENS, 0),
                    usd=0.0,
                    requests_without_usage=0,
                )
            item = grouped[key]
            item["requests"] += 1
            for field in TOKENS:
                item[field] += (call.get("usage") or {}).get(field, 0) or 0
            item["requests_without_usage"] += not bool(call.get("usage"))
            item["usd"] = None if cost is None or item["usd"] is None else item["usd"] + cost
    totals = {k: sum(t[k] for t in per_turn) for k in TOKENS}
    total_in = sum(totals[k] for k in TOKENS[:3])
    return {
        "turns": len(rows),
        "turns_passed": sum(t["passed"] for t in per_turn),
        "fix_passed": all(t["passed"] for t in per_turn if t["kind"] == "fix"),
        "solved": bool(rows)
        and all(t["passed"] for t in per_turn)
        and (conv_spec is None or len(rows) == len(conv_spec["turns"])),
        "started_at": rows[0]["started_at"] if rows else None,
        "duration_s": round(sum(t["duration_s"] for t in per_turn), 1),
        "requests": sum(t["requests"] for t in per_turn),
        "tools": sum(t["tools"] for t in per_turn),
        **{
            k: None if any(t[k] is None for t in per_turn) else sum(t[k] for t in per_turn)
            for k in ("buffered", "rereads")
        },
        **totals,
        "peak_context_tokens": max((t["peak_context_tokens"] for t in per_turn), default=0),
        "cache_hit_ratio": round(totals["cache_read_tokens"] / total_in, 4) if total_in else 0.0,
        "usd": None if None in costs else round(sum(costs), 6),
        "models": list(grouped.values()),
        "per_turn": per_turn,
    }


def specs():
    return {c["name"]: c for c in json.loads((BENCH / "conversations.json").read_text(encoding="utf-8"))}


def runs(root, arm=None):
    conversations = specs()
    found = []
    for path in sorted(Path(root).glob("*/*/s*/turns.jsonl")):
        name, conv, series = path.parts[-4:-1]
        if arm and name != arm:
            continue
        if conv not in conversations or not re.fullmatch(r"s[1-9][0-9]*", series):
            raise ValueError("unknown conversation or invalid series in run directory")
        found.append((name, conv, int(series[1:]), summarize_run(path.parent, conversations[conv])))
    return found


def run(args):
    conversations = specs()
    selected = list(conversations) if args.conversations == "all" else args.conversations.split(",")
    if not selected or any(name not in conversations for name in selected):
        raise ValueError("unknown or empty conversation selection")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.arm) or args.series < 1:
        raise ValueError("invalid arm or series")
    env = {}
    for entry in args.env:
        key, sep, value = entry.partition("=")
        if (
            not sep
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
            or key == "CLAUDE_CODE_OAUTH_TOKEN"
            or any(c in value for c in "\n\r\x00")
        ):
            raise ValueError("invalid environment assignment")
        env[key] = value
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if not token:
        token = json.loads(args.credentials.expanduser().read_text(encoding="utf-8"))["claudeAiOauth"]["accessToken"]
    if not isinstance(token, str) or not token:
        raise ValueError("missing OAuth token")
    for name in selected:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("invalid conversation name")
        conversation = conversations[name]
        for field in ("repo", "checks"):
            if field in conversation:
                value = conversation[field]
                if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", value):
                    raise ValueError(f"invalid {field} name")
        checks = (BENCH / conversation.get("checks", "checks.py")).read_text(encoding="utf-8")
        dest = (args.out_dir / args.arm / name / f"s{args.series}").resolve()
        dest.mkdir(parents=True, exist_ok=True)
        existing = dest / "turns.jsonl"
        if existing.exists() and not args.force:
            if len(read_rows(existing)) == len(conversations[name]["turns"]):
                print(f"skip {args.arm}/{name}/s{args.series}")
                continue
            raise ValueError("incomplete run exists; use --force to restart")
        if not args.force and any((dest / name).exists() for name in ("calls.jsonl", "final.diff")):
            raise ValueError("incomplete run exists; use --force to restart")
        if args.force:
            for path in dest.iterdir():
                if path.is_file() and (
                    path.name in ("turns.jsonl", "calls.jsonl", "final.diff")
                    or re.fullmatch(r"\d+-(events\.jsonl|stderr\.txt)", path.name)
                ):
                    path.unlink()
        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-e",
            "HOME=/tmp/home",
            "-e",
            "HERMES_HOME=/tmp/hermes",
            "-e",
            "HERMES_WRITE_SAFE_ROOT=/tmp/hermes",
            "-v",
            f"{BENCH / 'drive.py'}:/bench/drive.py:ro",
            "-v",
            f"{BENCH / 'home'}:/bench/home:ro",
            "-v",
            f"{BENCH / 'repo'}:/bench/repo:ro",
        ]
        if args.overlay:
            command += ["-v", f"{args.overlay.resolve()}:/overlay:ro"]
        command += ["-v", f"{dest}:/out"]
        for host in args.extra_host:
            command += ["--add-host", host]
        command += ["--entrypoint", "/opt/hermes/.venv/bin/python", args.image, "/bench/drive.py"]
        job = {"token": token, "env": env, "conversation": conversations[name], "checks": checks}
        subprocess.run(command, input=json.dumps(job), text=True, check=True)


def publish(out_dir, results_dir, arm=None, effort="medium"):
    turn_keys = (
        "turn",
        "kind",
        "passed",
        "requests",
        "tools",
        "buffered",
        "rereads",
        *TOKENS,
        "peak_context_tokens",
        "usd",
        "duration_s",
    )
    rows = []
    for name, conv, series, summary in runs(out_dir, arm):
        models = [
            {**model, "effort": model["effort"] or (effort if model["role"] == "agent" else None)}
            for model in summary["models"]
        ]
        details = {
            k: summary[k]
            for k in (
                "turns",
                "turns_passed",
                "fix_passed",
                "tools",
                "buffered",
                "rereads",
                "peak_context_tokens",
                "cache_hit_ratio",
            )
        }
        details["per_turn"] = [{k: t[k] for k in turn_keys} for t in summary["per_turn"]]
        rows.append(
            results.trial(
                id=f"{name}/{conv}/{series}",
                task=conv,
                group=specs()[conv]["group"],
                client="hermes",
                arm=name,
                series=series,
                started_at=summary["started_at"],
                solved=summary["solved"],
                error=None,
                excluded=None,
                replays=None,
                duration_s=summary["duration_s"],
                requests=summary["requests"],
                usd=summary["usd"],
                models=models,
                details=details,
            )
        )
    target = Path(results_dir) / "trials.jsonl"
    if arm and target.exists():
        rows += [row for row in read_rows(target) if row["arm"] != arm]
    results.write_trials(results_dir, rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--image", default="omr-hermes-mirror:latest")
    runner = sub.add_parser("run")
    runner.add_argument("out_dir", type=Path)
    runner.add_argument("--arm", default="baseline")
    runner.add_argument("--conversations", default="all")
    runner.add_argument("--series", type=int, default=1)
    runner.add_argument("--overlay", type=Path)
    runner.add_argument("--image", default="omr-hermes-mirror:latest")
    runner.add_argument("--credentials", type=Path, default=Path("~/.claude/.credentials.json"))
    runner.add_argument("--env", action="append", default=[])
    runner.add_argument("--extra-host", action="append", default=[])
    runner.add_argument("--force", action="store_true")
    report = sub.add_parser("report")
    report.add_argument("out_dir", type=Path)
    report.add_argument("--arm")
    report.add_argument("--json", action="store_true")
    pub = sub.add_parser("publish")
    pub.add_argument("out_dir", type=Path)
    pub.add_argument("results_dir", type=Path)
    pub.add_argument("--arm")
    pub.add_argument("--effort", default="medium")
    args = parser.parse_args()
    try:
        if args.command == "build":
            subprocess.run(["docker", "build", "-t", args.image, str(BENCH)], check=True)
        elif args.command == "run":
            run(args)
        elif args.command == "publish":
            print(f"Published {len(publish(args.out_dir, args.results_dir, args.arm, args.effort))} trials")
        else:
            data = [
                {"arm": a, "conversation": c, "series": s, **summary}
                for a, c, s, summary in runs(args.out_dir, args.arm)
            ]
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                print(
                    "arm/conversation/series\tsolved\tturns\treqs\ttools\tbuffered\trereads\tin\tcache_r\tcache_w\tpeak_ctx\tseconds\tUSD"
                )
                for item in data:
                    print(
                        f"{item['arm']}/{item['conversation']}/{item['series']}\t{item['solved']}\t{item['turns_passed']}/{item['turns']}\t{item['requests']}\t{item['tools']}\t{item['buffered']}\t{item['rereads']}\t{item['input_tokens']}\t{item['cache_read_tokens']}\t{item['cache_write_tokens']}\t{item['peak_context_tokens']}\t{item['duration_s']}\t{item['usd']}"
                    )
                    for turn in item["per_turn"]:
                        print(
                            f"  {turn['turn']:02} {turn['kind']}\t{turn['passed']}\t\t{turn['requests']}\t{turn['tools']}\t{turn['buffered']}\t{turn['rereads']}\t{turn['input_tokens']}\t{turn['cache_read_tokens']}\t{turn['cache_write_tokens']}\t{turn['peak_context_tokens']}\t{turn['duration_s']}\t{turn['usd']}"
                        )
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
