#!/usr/bin/env python3
"""Publish benchmark reports as per-trial results."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import omr_langfuse


def generations(environment, since, until, cache):
    cache = Path(cache)
    if cache.exists():
        rows = json.loads(cache.read_text())
    else:
        fields = ("id", "sessionId", "startTime", "model", "usageDetails", "totalCost", "level")
        rows = [
            {k: g.get(k) for k in fields}
            for g in omr_langfuse.fetch_generations(omr_langfuse.load_credentials(), since, until, environment)
        ]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows, ensure_ascii=False))
    return {g["id"]: g for g in rows}


def receipt_usage(receipts, models, generations=None, role="agent"):
    from tools import results

    prices = json.loads((ROOT / "tools/savings/codex-prices.json").read_text())["models"]
    groups = {}
    for r in receipts:
        usage = omr_langfuse.usage_details(r.get("usage"))
        model = (
            (models.get(r.get("route"), {}).get("upstream") or r.get("model_observed"))
            if usage or r.get("model_observed")
            else None
        )
        effort = r.get("effort_acknowledged") or r.get("effort_transmitted")
        key = (model, effort)
        if key not in groups:
            groups[key] = results.usage(
                role=role,
                model=model,
                effort=effort,
                requests=0,
                input_tokens=0,
                cache_read_tokens=0,
                cache_write_tokens=None,
                output_tokens=0,
                usd=0.0,
                requests_without_usage=0,
            )
        row = groups[key]
        row["requests"] += 1
        if not usage:
            row["requests_without_usage"] += 1
            continue
        for source, dest in [
            ("input", "input_tokens"),
            ("input_cache_read", "cache_read_tokens"),
            ("input_cache_creation", "cache_write_tokens"),
            ("output", "output_tokens"),
        ]:
            if source in usage:
                row[dest] = (row[dest] or 0) + usage[source]
        g = (generations or {}).get(omr_langfuse._hex(r["request_id"], 16), {})
        cost = g.get("totalCost")
        if cost is None:
            price = omr_langfuse.find_model(prices, model or "")
            configured = models.get(r.get("route"), {})
            if price:
                cost = omr_langfuse.baseline_cost(usage, price)[0]
            elif configured.get("input_price") == 0 and configured.get("output_price") == 0:
                cost = 0.0
            else:
                cost = None
        if cost is None:
            row["usd"] = None
        elif row["usd"] is not None:
            row["usd"] += cost
    for row in groups.values():
        if row["requests"] == row["requests_without_usage"]:  # nothing measured: unknown, not zero
            row.update(
                dict.fromkeys(("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "usd"))
            )
    return list(groups.values())


def window_generations(environment, since, until):
    import hashlib

    key = hashlib.sha256(f"{environment}|{since}|{until}".encode()).hexdigest()
    cache = Path.home() / ".local/share/omr-bench-raw/build/langfuse" / (key + ".json")
    return generations(environment, since.replace("+00:00", "Z"), until.replace("+00:00", "Z"), cache)


def state_data(state):
    from tools.savings import summarize

    receipts = state / "receipts.jsonl"
    return (summarize.models(state), [json.loads(line) for line in receipts.read_text().splitlines() if line])


def difficulty(task):
    import tomllib

    path = Path.home() / ".cache/omr-harbor/terminal-bench" / task / "task.toml"
    if not path.exists():
        return None
    with path.open("rb") as f:
        return tomllib.load(f).get("metadata", {}).get("difficulty")


def tbench(report, runs, gen=None):
    from tools import results
    from tools.savings import tbench_report

    runs = Path(runs)
    rows = []
    for arm, data in report["arms"].items():
        if not isinstance(data, dict):
            continue
        for series in data.get("series", []):
            n = series["series"]
            state = runs / f"{arm}-{n}"
            models, receipts = state_data(state)
            series_gen = gen
            if series_gen is None and series.get("langfuse_environment") and series.get("window"):
                series_gen = window_generations(series["langfuse_environment"], *series["window"])
            jobs = {r["task"]: r for r in tbench_report.trials(runs / "jobs" / f"{arm}-{n}")}
            for task in series.get("tasks", []):
                name = task["task"]
                job = jobs[name]
                selected = [r for r in receipts if job["session"] is not None and r.get("session") == job["session"]]
                usage = receipt_usage(selected, models, series_gen)
                rows.append(
                    results.trial(
                        id=f"{arm}/{name}/{n}",
                        task=name,
                        group=difficulty(name),
                        client="codex",
                        arm=arm,
                        series=n,
                        started_at=job["window"][0],
                        solved=task["solved"],
                        error=task.get("exception"),
                        duration_s=task.get("agent_seconds"),
                        requests=task.get("requests"),
                        usd=task.get("usd"),
                        models=usage,
                        details={
                            "unpriced_requests": task.get("unpriced_requests"),
                            "failed_requests": len(task.get("failed_receipts", [])),
                        },
                    )
                )
    return rows


def summarize(report, runs, gen=None):
    from tools import results

    runs = Path(runs)
    rows = []
    for arm, data in report["arms"].items():
        if not isinstance(data, dict):
            continue
        for series in data.get("series", []):
            if "tasks" not in series:
                continue
            n = series["series"]
            run = json.loads((runs / f"{arm}-{n}.json").read_text())
            models, receipts = state_data(runs / f"{arm}-{n}")
            series_gen = gen
            if series_gen is None and data.get("langfuse_environment") and run["tasks"]:
                series_gen = window_generations(
                    data["langfuse_environment"], run["tasks"][0]["started"], run["tasks"][-1]["ended"]
                )
            tasks = {t["task"]: t for t in run["tasks"]}
            for task in series["tasks"]:
                name = task["task"]
                source = tasks[name]
                selected = [
                    r for r in receipts if source["started"] <= r["ts"].replace("+00:00", "Z") <= source["ended"]
                ]
                usage = receipt_usage(selected, models, series_gen)
                rows.append(
                    results.trial(
                        id=f"{arm}/{name}/{n}",
                        task=name,
                        group=run.get("set"),
                        client="codex",
                        arm=arm,
                        series=n,
                        started_at=source["started"],
                        solved=task.get("passed"),
                        duration_s=task.get("seconds"),
                        requests=len(selected),
                        usd=task.get("usd"),
                        models=usage,
                        details={},
                    )
                )
    return rows


SHAPES = {"tbench": tbench, "summarize": summarize}


def main(argv=None):
    import argparse
    import importlib

    from tools import results

    for module in ("publish_swebench", "publish_claude"):
        try:
            extension = importlib.import_module("tools.savings." + module)
        except ModuleNotFoundError as e:
            if e.name != "tools.savings." + module:
                raise
        else:
            SHAPES.update(extension.SHAPES)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shape", choices=SHAPES)
    parser.add_argument("report", type=Path)
    parser.add_argument("runs", type=Path)
    parser.add_argument("campaign", type=Path)
    args = parser.parse_args(argv)
    results.write_trials(args.campaign, SHAPES[args.shape](json.loads(args.report.read_text()), args.runs))


if __name__ == "__main__":
    main()
