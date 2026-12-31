"""Convert Claude benchmark telemetry to public trial rows without copying traces."""

import datetime
import json
from collections import defaultdict
from pathlib import Path

from tools import results
from tools.savings.claude_run import TOKEN_FIELDS, price, read_rows


def receipt_usage(receipts, row):
    groups = {}
    five, one = row.get("cache_write_5m"), row.get("cache_write_1h")
    share = five / (five + one) if five is not None and one is not None and five + one else None
    for receipt in receipts:
        model = receipt.get("model_observed") or receipt.get("model_requested")
        key = (model, receipt.get("effort_transmitted"))
        if key not in groups:
            groups[key] = results.usage(
                model=model,
                effort=key[1],
                requests=0,
                input_tokens=0,
                cache_read_tokens=0,
                cache_write_tokens=0,
                output_tokens=0,
                usd=0,
                requests_without_usage=0,
            )
        entry = groups[key]
        entry["requests"] += 1
        usage = receipt.get("usage")
        if not usage:
            entry["requests_without_usage"] += 1
            continue
        for source, dest in (
            ("input", "input_tokens"),
            ("cache_read", "cache_read_tokens"),
            ("cache_write", "cache_write_tokens"),
            ("output", "output_tokens"),
        ):
            entry[dest] += usage.get(TOKEN_FIELDS[source], 0) or 0
        entry["usd"] += price(model, usage, share)
    for entry in groups.values():
        if entry["requests"] == entry["requests_without_usage"]:  # nothing measured: unknown, not zero
            entry.update(
                dict.fromkeys(("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "usd"))
            )
    return list(groups.values())


def receipt_trials(runs_dir, published, complete=None):
    root = Path(runs_dir)
    rows = read_rows(root / "runs.jsonl")
    receipts = defaultdict(list)
    for arm in {r["arm"] for r in rows}:
        for receipt in read_rows(root / f"receipts-{arm}.jsonl"):
            receipts[arm, receipt.get("session")].append(receipt)
    out = []
    for row in rows:
        arm, task, series = row["arm"], row["task"], row["series"]
        rs = receipts[arm, row.get("session")]
        models = receipt_usage(rs, row) if rs else None
        old = published.get((arm, task, series), {})
        excluded = None if complete is None or (task, series) in complete else "Comparaison incomplète entre les bras."
        out.append(
            results.trial(
                id=f"{arm}/{task}/{series}",
                task=task,
                group=row.get("group"),
                client="claude-code",
                arm=arm,
                series=series,
                started_at=row.get("started"),
                solved=row.get("passed"),
                error=None if row.get("agent") in (None, "exit 0") else "Échec de l’agent.",
                excluded=excluded,
                duration_s=row.get("seconds"),
                requests=len(rs) if rs else None,
                usd=old.get("usd", sum(m["usd"] for m in models) if models else None),
                models=models,
                details={
                    "decider_score": (rs[0].get("classification") or {}).get("complexity_score") if rs else None,
                    "turns": row.get("turns"),
                },
            )
        )
    return out


def claude_run(report, runs_dir):
    published = {
        (arm, t["task"], series["series"]): t
        for arm, block in report.get("arms", {}).items()
        for series in block["series"]
        for t in series["tasks"]
    }
    return receipt_trials(runs_dir, published)


def claude_swebench(report, runs_dir):
    published = {
        (arm, task, t["series"]): t
        for task, block in report.get("tasks", {}).items()
        for arm in ("haiku", "opus", "omr")
        for t in block[arm]
    }
    complete = {(task, series) for _, task, series in published}
    return receipt_trials(runs_dir, published, complete)


def claude_delegation(report, runs_dir):
    rows = read_rows(Path(runs_dir) / "runs.jsonl")
    published = {(arm, t["task"], t["series"]): r for t in report.get("trials", []) for arm, r in t["arms"].items()}
    out = []
    for row in rows:
        arm, task, series = row["arm"], row["task"], row["series"]
        models = []
        for model, n in row.get("requests_by_model", {}).items():
            tokens = (row.get("tokens_by_model") or {}).get(model, {})
            child = model == "claude-haiku-5-5"
            models.append(
                results.usage(
                    role="subagent" if child else "agent",
                    model=model,
                    effort=None if child else "medium",
                    requests=n,
                    input_tokens=tokens.get("input_tokens"),
                    cache_read_tokens=tokens.get("cache_read_input_tokens"),
                    cache_write_tokens=tokens.get("cache_creation_input_tokens"),
                    output_tokens=tokens.get("output_tokens"),
                    usd=(row.get("usd_by_model") or {}).get(model),
                    requests_without_usage=None,
                )
            )
        out.append(
            results.trial(
                id=f"{arm}/{task}/{series}",
                task=task,
                group=row.get("group"),
                client="claude-code",
                arm=arm,
                series=series,
                started_at=row.get("started"),
                solved=row.get("passed"),
                error=None if row.get("agent") in (None, "exit 0") else "Échec de l’agent.",
                excluded=None
                if not report or (arm, task, series) in published
                else "Comparaison incomplète entre les bras.",
                duration_s=row.get("seconds"),
                requests=sum(m["requests"] for m in models) if models else None,
                usd=published.get((arm, task, series), {}).get("usd", row.get("usd")),
                models=models or None,
                details={k: row.get(k) for k in ("delegations", "child_requests", "reader_deviations")},
            )
        )
    return out


def hermes_cards(report, runs_dir):
    """Rows from a `hermes_cards.py` run directory; its report only holds totals, so it is not read."""
    out, ids = [], defaultdict(int)
    for folder, excluded in (("results", None), ("discarded", "Essai écarté de la comparaison.")):
        for path in sorted((Path(runs_dir) / folder).glob("*.json")):
            row = json.loads(path.read_text())
            arm, task, series, used = row["arm"], row["name"], row["trial"], row["usage"]
            claude = {m for m in used["calls"] if m.startswith("claude")}
            models = []
            for model, n in used["calls"].items():
                is_claude = model in claude
                # One cost per provider is recorded: it belongs to a model only if that provider served a single one.
                alone = len(claude if is_claude else used["calls"].keys() - claude) == 1
                models.append(
                    results.usage(
                        role="subagent" if arm == "direct" and not is_claude else "agent",
                        model=model.removesuffix("[1m]"),
                        requests=n,
                        usd=used["claude_usd" if is_claude else "codex_usd"] if alone else None,
                    )
                )
            key = f"{arm}/{task}/{series}"
            ids[key] += 1
            out.append(
                results.trial(
                    id=key if ids[key] == 1 else f"{key}/{ids[key]}",
                    task=task,
                    group={"haiku": "facile", "sonnet": "moyenne"}.get(row["cls"]),
                    client="hermes",
                    arm=arm,
                    series=series,
                    started_at=datetime.datetime.fromtimestamp(row["started"], datetime.UTC).isoformat(),
                    solved=row["success"],
                    excluded=excluded,
                    duration_s=row["seconds"],
                    error="Échec de l’agent." if any(a["exit"] for a in row["attempts"]) else None,
                    requests=sum(used["calls"].values()),
                    usd=used["claude_usd"] + used["codex_usd"],
                    models=models,
                    details={
                        "claude_usd": used["claude_usd"],
                        "codex_usd": used["codex_usd"],
                        "output_tokens": used["output_tokens"],
                        "first_pass": row["first_pass"],
                        "reprises": row["reprises"],
                        "attempt_seconds": [a["seconds"] for a in row["attempts"]],
                        "omr_calls": used.get("omr_calls", 0),
                        "rejudged": bool(row.get("rejudged")),
                    },
                )
            )
    return out


def sdd(report, runs_dir):
    """Rows from a `sdd_bench.py` run directory and its report."""
    root = Path(runs_dir)
    receipts = defaultdict(list)
    for receipt in read_rows(root / "state/receipts.jsonl"):
        receipts[receipt.get("session")].append(receipt)
    published = {(t["arm"], t["case"], t["rep"]): t for t in report.get("trials", [])}
    out, passes = [], defaultdict(int)
    for infra, name in ((False, "runs.jsonl"), (True, "infra.jsonl")):
        for row in read_rows(root / name):
            arm, task, series = row["arm"], row["case"], row["rep"]
            rs = [r for session in row.get("sessions", []) for r in receipts.get(session, [])]
            models = receipt_usage(rs, row) if rs else None
            tests = row.get("tests") or {}
            old = {} if infra else published.get((arm, task, series), {})
            excluded = "Panne d’infrastructure, essai rejoué ou abandonné." if infra else None
            if not infra and report and series not in report.get("complete_reps", []):
                excluded = "Série incomplète entre les bras."
            key = f"{arm}/{task}/{series}"
            passes[key] += 1
            out.append(
                results.trial(
                    id=key if passes[key] == 1 else f"{key}/{passes[key]}",
                    task=task,
                    client="claude-code",
                    arm=arm,
                    series=series,
                    solved=tests["passed"] == tests["total"] if tests else None,
                    error="Échec de l’agent." if row.get("error") and not infra else None,
                    excluded=excluded,
                    duration_s=row.get("seconds"),
                    requests=len(rs) if rs else None,
                    usd=old.get("usd", sum(m["usd"] or 0 for m in models) if models else None),
                    models=models,
                    details={
                        "tests_passed": tests.get("passed"),
                        "tests_total": tests.get("total"),
                        "po_questions": row.get("po_questions"),
                    },
                )
            )
    return out


SHAPES = {
    "claude-run": claude_run,
    "claude-swebench": claude_swebench,
    "claude-delegation": claude_delegation,
    "hermes-cards": hermes_cards,
    "sdd": sdd,
}
