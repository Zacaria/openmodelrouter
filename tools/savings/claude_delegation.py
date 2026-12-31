#!/usr/bin/env python3
"""Direct Claude Code delegation benchmark; raw runs must remain private.

Run: python3 tools/savings/claude_delegation.py run PRIVATE_RUN_DIR --dataset DATASET --task PUBLISHED_TASK
Report: python3 tools/savings/claude_delegation.py report PRIVATE_RUN_DIR OUTPUT_JSON
"""

import argparse
import json
import math
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools import results
from tools.savings import claude_swebench as b

ARMS = ("opus", "sonnet", "sonnet-solo")
MODELS = {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6", "sonnet-solo": "claude-sonnet-5-6"}
HAIKU = "claude-haiku-5-5"


def tasks():
    _, rows = results.load(Path(__file__).resolve().parents[2] / "results/swebench/2026-12-22__claude-hard")
    published = {row["task"] for row in results.counted(rows)}
    lines = [
        line
        for line in (b.HERE / "swebench-chat-tasks.txt").read_text().splitlines()
        if line.split("\t")[0] in published
    ]
    names = [line.split("\t")[0] for line in lines]
    if len(names) != 15 or set(names) != set(published):
        raise ValueError("Published task set is inconsistent")
    return dict(line.split("\t") for line in lines)


def direct_env():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_"))
        and k
        not in (
            "CLAUDECODE",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        )
    }


def claude_command(arm, prompt):
    if arm == "sonnet-solo":
        return [
            "claude",
            "-p",
            prompt,
            "--model",
            MODELS[arm],
            "--effort",
            "medium",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "acceptEdits",
            "--tools",
            "Bash,Read,Edit,Write,Glob,Grep",
            "--allowedTools",
            "Bash",
        ]
    agents = {
        "reader": {
            "description": "Read the repository and run tests for the main agent.",
            "prompt": "Investigate using Read, Glob, Grep and Bash. Use Bash freely, including temporary files outside the repository. Do not use Edit or Write and do not modify repository sources. Report evidence and a suggested fix; the main agent implements it.",
            "model": "haiku",
            "tools": ["Read", "Glob", "Grep", "Bash"],
        }
    }
    instruction = (
        "The reader subagent uses a small, fast, inexpensive model. Invoke it by name with the Agent tool. "
        "Delegate investigation (find and explain relevant code and reproduce the bug) "
        "and verification (run relevant tests; report failures). Make all repository source changes yourself. "
        "Run subagents in the foreground, launching independent ones together. Ask for reports of at most 150 words "
        "with paths, line numbers and exact errors. Do not use task-list tools. Check facts yourself before relying on them.\n\n"
    )
    return [
        "claude",
        "-p",
        instruction + prompt,
        "--model",
        MODELS[arm],
        "--effort",
        "medium",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--output-format",
        "stream-json",
        "--verbose",
        "--forward-subagent-text",
        "--agents",
        json.dumps(agents),
        "--permission-mode",
        "acceptEdits",
        "--tools",
        "Bash,Read,Edit,Write,Glob,Grep,Agent",
        "--allowedTools",
        "Bash,Agent",
    ]


def telemetry(events, arm):
    counts, child, inputs = Counter(), 0, defaultdict(Counter)
    seen, haiku_tiers, delegations = {}, set(), {}
    child_parents, deviations = set(), set()
    for event in events:
        if event.get("type") != "assistant":
            continue
        msg = event["message"]
        if event.get("parent_tool_use_id"):
            child_parents.add(event["parent_tool_use_id"])
            if not isinstance(msg.get("content"), list):
                raise ValueError("Missing reader tool evidence")
            for block in msg["content"]:
                if block.get("type") != "tool_use":
                    continue
                name = block.get("name")
                if name not in ("Read", "Glob", "Grep", "Bash"):
                    deviations.add((event.get("parent_tool_use_id"), block.get("id", id(block))))
        if not event.get("parent_tool_use_id"):
            for block in msg.get("content", []):
                if block.get("type") == "tool_use" and block.get("name") == "Agent":
                    delegations[block["id"]] = block.get("input", {}).get("subagent_type")
        ident, model, usage = msg["id"], msg["model"], msg["usage"]
        parent = bool(event.get("parent_tool_use_id"))
        if not ident or model != (HAIKU if parent else MODELS[arm]) or not isinstance(usage, dict):
            raise ValueError("Unexpected model telemetry")
        values = tuple(
            usage.get(k, 0) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in values):
            raise ValueError("Invalid token count")
        signature = (model, parent, values)
        if ident in seen:
            if seen[ident] != signature:
                raise ValueError("Conflicting message telemetry")
            continue
        seen[ident] = signature
        counts[model] += 1
        child += parent
        for field, value in zip(("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"), values):
            inputs[model][field] += value
        if model == HAIKU:
            haiku_tiers.add(sum(values) > 100000)
    results = [e for e in events if e.get("type") == "result"]
    if arm == "sonnet-solo" and child_parents:
        raise ValueError("Unexpected solo delegation")
    if arm != "sonnet-solo" and (not child_parents or any(delegations.get(p) != "reader" for p in child_parents)):
        raise ValueError("Unverified reader delegation")
    if (
        (arm != "sonnet-solo" and not child)
        or not counts[MODELS[arm]]
        or len(results) != 1
        or results[0].get("is_error") is not False
        or results[0].get("subtype") != "success"
    ):
        raise ValueError("Missing successful result or main/child telemetry")
    if len(haiku_tiers) > 1:
        raise ValueError("Mixed Haiku pricing tiers cannot be attributed from aggregate output")
    reported = results[0]["modelUsage"]
    if set(reported) != set(counts):
        raise ValueError("Result model usage does not match observed models")
    tokens, costs = {}, {}
    fields = {
        "input_tokens": "inputTokens",
        "cache_creation_input_tokens": "cacheCreationInputTokens",
        "cache_read_input_tokens": "cacheReadInputTokens",
        "output_tokens": "outputTokens",
    }
    for model, total in reported.items():
        if total.get("provider") != "firstParty":
            raise ValueError("Provider is not first-party Claude")
        values = {k: total[v] for k, v in fields.items()}
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in values.values()):
            raise ValueError("Invalid result usage")
        if any(values[k] != inputs[model][k] for k in inputs[model]):
            raise ValueError("Stream and result usage disagree")
        five = total["cacheCreationEphemeral5mInputTokens"]
        one = total["cacheCreationEphemeral1hInputTokens"]
        if (
            any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in (five, one))
            or five + one != values["cache_creation_input_tokens"]
        ):
            raise ValueError("Missing cache price breakdown")
        rates = (0.50, 0.625, 1.0, 0.05, 2.50) if model == HAIKU and haiku_tiers == {True} else b.c.PRICES[model]
        inp, write5, write1, read, out = rates
        costs[model] = (
            values["input_tokens"] * inp
            + five * write5
            + one * write1
            + values["cache_read_input_tokens"] * read
            + values["output_tokens"] * out
        ) / 1000000
        tokens[model] = values
    return {
        "reader_check": "restricted-tools-v1",
        "reader_deviations": len(deviations),
        "requests_by_model": dict(counts),
        "child_requests": child,
        "delegations": len(delegations),
        "reader_delegations": len(child_parents),
        "tokens_by_model": tokens,
        "usd_by_model": costs,
        "usd": sum(costs.values()),
    }


def report(root):
    rows = b.c.read_rows(root / "runs.jsonl")
    cells = defaultdict(dict)
    for row in rows:
        if not isinstance(row.get("passed"), bool):
            continue
        if row.get("reader_check") != "restricted-tools-v1":
            raise ValueError("Unverified reader trial; use a new run directory")
        key = (row["task"], row["series"])
        if row["task"] not in tasks() or row["arm"] not in ARMS or row["arm"] in cells[key]:
            raise ValueError("Unexpected or duplicate trial")
        cells[key][row["arm"]] = row
    complete = {k: v for k, v in cells.items() if set(v) == set(ARMS)}
    arms = {}
    for arm in ARMS:
        selected = [v[arm] for v in complete.values()]
        counts, costs, tokens = Counter(), Counter(), defaultdict(Counter)
        for row in selected:
            counts.update(row["requests_by_model"])
            costs.update(row["usd_by_model"])
            for model, usage in row["tokens_by_model"].items():
                tokens[model].update(usage)
        arms[arm] = {
            "trials": len(selected),
            "solved": sum(r["passed"] for r in selected),
            "usd": sum(r["usd"] for r in selected),
            "requests_by_model": dict(counts),
            "usd_by_model": dict(costs),
            "tokens_by_model": {k: dict(v) for k, v in tokens.items()},
            "child_requests": sum(r["child_requests"] for r in selected),
            "reader_deviations": sum(r["reader_deviations"] for r in selected if "reader_deviations" in r),
            "reader_deviations_unknown_trials": sum("reader_deviations" not in r for r in selected),
            "delegations": sum(r["delegations"] for r in selected),
            "reader_delegations": sum(r["reader_delegations"] for r in selected),
        }
    trials = [
        {
            "task": task,
            "series": series,
            "arms": {
                arm: {
                    k: row[k]
                    for k in (
                        "passed",
                        "seconds",
                        "usd",
                        "usd_by_model",
                        "requests_by_model",
                        "child_requests",
                        "delegations",
                        "reader_delegations",
                    )
                }
                for arm, row in cell.items()
            },
        }
        for (task, series), cell in sorted(complete.items())
    ]
    for trial in trials:
        for arm, row in trial["arms"].items():
            row["reader_deviations"] = cells[trial["task"], trial["series"]][arm].get("reader_deviations")
    # shortcut: Bash writes cannot be attributed from tool calls; upgrade to OS-level tracing for write evidence.
    return {
        "reader_read_only": "Bash writes and test side effects not verified",
        "prices_usd_per_million": b.c.PRICES,
        "haiku_over_100000_prices": (0.50, 0.625, 1.0, 0.05, 2.50),
        "expected_tasks": sorted(tasks()),
        "trials": trials,
        "paired_cells": len(complete),
        "excluded_cells": [{"task": k[0], "series": k[1]} for k in sorted(cells.keys() - complete.keys())],
        "arms": arms,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("runs", type=Path)
    run.add_argument("--dataset", type=Path, required=True)
    run.add_argument("--task", choices=sorted(tasks()), help="optional single published task")
    run.add_argument("--series", type=int, choices=(1,), default=1)
    run.add_argument("--timeout", type=int, default=3000)
    run.add_argument("--parallel", type=int, default=1)
    run.add_argument("--stop-at", type=float, default=92)
    run.add_argument("--min-free-gb", type=float, default=20)
    out = sub.add_parser("report")
    out.add_argument("runs", type=Path)
    out.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "report":
        args.out.write_text(json.dumps(report(args.runs), indent=2) + "\n")
        return 0
    if (
        min(args.series, args.timeout, args.parallel) < 1
        or not 0 < args.stop_at <= 92
        or not math.isfinite(args.min_free_gb)
        or args.min_free_gb < 20
    ):
        parser.error("Invalid limits: stop-at must be at most 92 and min-free-gb at least 20")
    root = args.runs.resolve()
    marker = root / "direct-delegation-tasks.txt"
    expected = "".join(
        f"{name}\t{group}\n" for name, group in tasks().items() if args.task is None or name == args.task
    )
    if root.exists() and any(root.iterdir()) and (not marker.exists() or marker.read_text() != expected):
        raise ValueError("Run directory belongs to another benchmark or task set")
    if any(
        isinstance(r.get("passed"), bool) and r.get("reader_check") != "restricted-tools-v1"
        for r in b.c.read_rows(root / "runs.jsonl")
    ):
        raise ValueError("Unverified reader trial; use a new run directory")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.stat().st_mode & 0o077:
        raise ValueError("Run directory must not be accessible to group or others")
    marker.write_text(expected)
    args.tasks, args.arms = marker, ",".join(ARMS)
    return b.run(args, direct=sys.modules[__name__])


if __name__ == "__main__":
    sys.exit(main())
