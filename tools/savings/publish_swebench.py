"""Convert Harbor SWE-bench and long Terminal-Bench reports to public trial rows."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from tools import results
from tools.savings import publish, tbench_report


def clean_steps(steps):
    clean = []
    for step in steps:
        decision = step.get("decision") or {}
        reason = decision.get("reason")
        if reason is not None and not re.fullmatch(r"[a-z_]{1,60}", str(reason)):
            reason = None
        clean.append(
            {
                "kind": step.get("kind"),
                "ok": step.get("ok"),
                "model": decision.get("model"),
                "requests": step.get("requests"),
                "usd": step.get("usd"),
                "decider_score": decision.get("decision_score"),
                "reason": reason,
            }
        )
    return clean


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def public_error(value):
    """Class name only: the rest of an error message may be private, but a failed trial must keep an error."""
    if not value:
        return None
    value = str(value)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        return value
    named = re.match(r"(?:[a-z_][a-z0-9_]*\.)*([A-Z][A-Za-z0-9]*(?:Error|Exception|Timeout))\b", value)
    return named.group(1) if named else "UnclassifiedError"


def timestamp(value):
    if not value:
        return None
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError("Harbor timestamp has no timezone")
    return date.astimezone(UTC).isoformat().replace("+00:00", "Z")


def entries(report, shape):
    if shape != "swebench":
        for arm, value in report["arms"].items():
            for row in value["trials"]:
                yield arm, row["task"], row.get("group"), row
    else:
        for task, value in report["tasks"].items():
            for arm, attempts in value.items():
                if isinstance(attempts, list) and (not report.get("arm") or arm == report["arm"]):
                    for row in attempts:
                        yield arm, task, value.get("tier"), row


def reviewer_usage(fusion):
    grouped = defaultdict(list)
    for record in fusion:
        for reviewer in record.get("reviewers", []):
            grouped[reviewer.get("model")].append(reviewer)
    return [
        results.usage(
            role="reviewer",
            model=model,
            requests=len(items),
            usd=sum(x["cost_usd"] for x in items) if all(x.get("cost_usd") is not None for x in items) else None,
        )
        for model, items in grouped.items()
    ]


def from_report(report, runs_dir, shape):
    runs = Path(runs_dir)
    grouped = defaultdict(list)
    for arm, task, group, row in entries(report, shape):
        grouped[arm, task].append((group, row))
    out = []
    prices = {}
    prefixes = {"tbench-long": "omr-tblong", "swebench": "omr-swev", "swebench-chat": "omr-swechat"}
    for arm in sorted({key[0] for key in grouped}):
        meta = report.get("arms", {}).get(arm, {}).get("langfuse") or report.get("langfuse", {}).get(arm, {}) or {}
        if report.get("arm") == arm:
            meta = report.get("langfuse", {})
        windows = [
            trial["window"]
            for a, task in grouped
            if a == arm
            for trial in tbench_report.trials(runs / "jobs" / arm / task)
        ]
        if windows and not meta.get("receipts_not_in_langfuse"):
            since = timestamp(min(w[0] for w in windows))
            until = timestamp(max(w[1] for w in windows))
            environment = prefixes[shape] + "-" + arm
            key = hashlib.sha256(f"{environment}|{since}|{until}".encode()).hexdigest()
            cache = Path.home() / ".local/share/omr-bench-raw/build/langfuse" / (key + ".json")
            prices[arm] = publish.generations(environment, since, until, cache)
    for (arm, task), rows in grouped.items():
        job = runs / "jobs" / arm / task
        state = runs / "state" / arm / task
        paths = sorted(job.glob("*/result.json"))
        raw = list(tbench_report.trials(job))
        has_raw = bool(paths)
        if has_raw and len(raw) != len(rows):
            raise ValueError(f"{arm}/{task}: report and raw attempt counts differ")
        config_path = state / "config.json"
        config = json.loads(config_path.read_text()) if config_path.exists() else {}
        config = config.get("config", config)
        models = {m["id"]: m for c in config.get("connections", []) for m in c.get("models", [])}
        receipts_path = state / "receipts.jsonl"
        receipts = lines(receipts_path)
        fusion = lines(state / "fusion.jsonl")
        for i, (group, old) in enumerate(rows, 1):
            match = raw[i - 1] if has_raw else None
            session_receipts = [
                r for r in receipts if match and match["session"] is not None and r.get("session") == match["session"]
            ]
            if match:
                for key in ("solved", "agent_seconds"):
                    if old.get(key) != match[key]:
                        raise ValueError(f"{arm}/{task}/{i}: {key} mismatch")
                if receipts_path.exists() and old.get("requests") != len(session_receipts):
                    raise ValueError(f"{arm}/{task}/{i}: requests mismatch")
            elif runs.exists():
                raise ValueError(f"{arm}/{task}/{i}: missing Harbor result")
            session_fusion = [
                f for f in fusion if match and match["session"] is not None and f.get("session") == match["session"]
            ]
            if receipts_path.exists() and match and match["session"] is not None:
                usages = publish.receipt_usage(session_receipts, models, prices.get(arm))
                usages += reviewer_usage(session_fusion)
            elif old.get("requests_by_model"):
                usages = []
                for name, count in old["requests_by_model"].items():
                    parts = name.rsplit(" ", 1) if isinstance(name, str) else []
                    model, effort = (
                        parts
                        if len(parts) == 2 and parts[1] in ("low", "medium", "high", "minimal", "xhigh")
                        else (name, None)
                    )
                    usages.append(results.usage(model=model, effort=effort, requests=count))
            else:
                usages = None
            fusion_path = state / "fusion.jsonl"
            # The bench starts the Fusion proxy for fusion-* arms only, so a long task of another arm ran in Single.
            known = bool(match and match["session"]) and (
                fusion_path.exists() or arm.startswith("fusion-") or (shape == "tbench-long" and receipts_path.exists())
            )
            turns = 1 if shape == "tbench-long" else len((old.get("conversation") or {}).get("steps", []))
            details = {
                "reviewer_usd": old.get("reviewer_usd"),
                "workflow_single": turns - len({f.get("turn") for f in session_fusion}) if known else None,
                "workflow_cascade": sum(f.get("workflow") == "cascade" for f in session_fusion) if known else None,
                "workflow_critique": sum(f.get("workflow") == "critique" for f in session_fusion) if known else None,
                "judge_scores": [f["judge_score"] for f in session_fusion if f.get("judge_score") is not None]
                if known
                else None,
            }
            if shape == "swebench-chat":
                details["steps"] = clean_steps((old.get("conversation") or {}).get("steps", []))
                usages_decision = [r["decision_usage"] for r in session_receipts if r.get("decision_usage")]
                details["jev"] = (
                    {
                        "decisions": len(usages_decision),
                        "input_tokens": sum(u.get("input_tokens", 0) for u in usages_decision),
                        "output_tokens": sum(u.get("output_tokens", 0) for u in usages_decision),
                    }
                    if usages_decision
                    else None
                )
            if shape == "swebench":
                details.update(cached_input=old.get("cached_input"), back_to_sol=old.get("back_to_sol"))
            out.append(
                results.trial(
                    id=f"{arm}/{task}/{i}",
                    task=task,
                    group=group,
                    client="codex",
                    arm=arm,
                    series=i,
                    started_at=timestamp(match["window"][0]) if match else None,
                    solved=old.get("solved"),
                    error=public_error(old.get("exception")),
                    duration_s=old.get("agent_seconds"),
                    requests=old.get("requests"),
                    usd=old.get("usd"),
                    models=usages,
                    details=details,
                )
            )
    return out


def tbench_long(report, runs_dir):
    return from_report(report, runs_dir, "tbench-long")


def swebench(report, runs_dir):
    return from_report(report, runs_dir, "swebench")


def swebench_chat(report, runs_dir):
    return from_report(report, runs_dir, "swebench-chat")


SHAPES = {"tbench-long": tbench_long, "swebench": swebench, "swebench-chat": swebench_chat}
