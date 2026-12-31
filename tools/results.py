#!/usr/bin/env python3
"""Read and check the public benchmark dataset."""

import argparse
import datetime
import ipaddress
import json
import math
import re
import statistics
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL_FIELDS = (
    "id",
    "task",
    "group",
    "client",
    "arm",
    "series",
    "started_at",
    "solved",
    "error",
    "excluded",
    "replays",
    "duration_s",
    "requests",
    "usd",
    "models",
    "details",
)
MODEL_FIELDS = (
    "role",
    "model",
    "effort",
    "requests",
    "input_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "output_tokens",
    "usd",
    "requests_without_usage",
)


def trial(**values):
    unknown = values.keys() - set(TRIAL_FIELDS)
    if unknown:
        raise TypeError(f"unknown trial fields: {sorted(unknown)}")
    return {key: values.get(key, {} if key == "details" else None) for key in TRIAL_FIELDS}


def usage(**values):
    unknown = values.keys() - set(MODEL_FIELDS)
    if unknown:
        raise TypeError(f"unknown model fields: {sorted(unknown)}")
    return {key: values.get(key, "agent" if key == "role" else None) for key in MODEL_FIELDS}


def write_trials(folder, rows):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "trials.jsonl").open("w", encoding="utf-8") as out:
        for row in sorted(rows, key=lambda r: (r["arm"], r["task"], r["series"], r["id"])):
            out.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")


def load(folder):
    folder = Path(folder)
    campaign = json.loads((folder / "campaign.json").read_text(encoding="utf-8"))
    path = folder / "trials.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return campaign, rows


def counted(trials, view="final"):
    if view not in ("first", "final"):
        raise ValueError(f"unknown view: {view}")
    eligible = [r for r in trials if not r["excluded"]]
    if view == "first":
        return [r for r in eligible if not r["replays"]]
    replaced = {r["replays"] for r in eligible if r["replays"]}
    return [r for r in eligible if r["id"] not in replaced]


def measure(trials, name):
    if name == "trials":
        return len(trials)
    if name == "solved":
        return sum(r["solved"] is True for r in trials)
    if name.startswith(("usd:", "requests:")):
        field, model = name.split(":", 1)
        if any(r["models"] is None for r in trials):
            return None
        vals = [
            m[field]
            for r in trials
            for m in r["models"]
            if m["model"] == model and m["role"] in ("agent", "subagent", "reviewer")
        ]
        return None if any(v is None for v in vals) else sum(vals)
    if name in (
        "usd",
        "requests",
        "seconds",
        "seconds_median",
        "seconds_mean",
        "minutes",
        "minutes_median",
        "usd_median",
        "usd_per_series",
        "usd_per_trial",
        "usd_per_solved",
    ):
        field = (
            "duration_s"
            if name.startswith(("seconds", "minutes"))
            else ("usd" if name.startswith("usd") else "requests")
        )
        vals = [r[field] for r in trials]
        if any(v is None for v in vals):
            return None
        total = sum(vals)
        if name in ("seconds_median", "minutes_median", "usd_median"):
            value = statistics.median(vals) if vals else None
        elif name == "seconds_mean":
            value = total / len(vals) if vals else None
        elif name.startswith("usd_per_"):
            denominator = {
                "usd_per_series": len({r["series"] for r in trials}),
                "usd_per_trial": len(trials),
                "usd_per_solved": sum(r["solved"] is True for r in trials),
            }[name]
            value = total / denominator if denominator else None
        else:
            value = total
        return value / 60 if name.startswith("minutes") and value is not None else value
    raise ValueError(f"unknown measure: {name}")


def _number(value, integer=False):
    return value is None or (
        not isinstance(value, bool)
        and isinstance(value, int if integer else (int, float))
        and math.isfinite(value)
        and value >= 0
    )


def validate(folder):
    folder = Path(folder)
    errors = []
    try:
        campaign, rows = load(folder)
    except (OSError, ValueError, TypeError) as exc:
        return [f"{folder}: {exc}"]

    def error(message):
        errors.append(f"{folder}: {message}")

    def bad_numbers(value):
        if isinstance(value, bool) or value is None:
            return False
        if isinstance(value, (int, float)):
            return not _number(value)
        if isinstance(value, dict):
            return any(bad_numbers(v) for v in value.values())
        if isinstance(value, list):
            return any(bad_numbers(v) for v in value)
        return False

    if bad_numbers(campaign) or bad_numbers(rows):
        error("numbers must be finite and non-negative")
    if not isinstance(campaign, dict):
        return errors + [f"{folder}: campaign must be an object"]
    required = (
        "schema",
        "benchmark",
        "campaign",
        "date",
        "title",
        "question",
        "verdict",
        "method",
        "limits",
        "missing",
        "task_set",
        "arms",
        "versions",
        "prices_usd_per_million",
        "cost_source",
        "quota",
        "details_fields",
        "published",
    )
    for key in required:
        if key not in campaign:
            error(f"missing campaign field {key}")
    if type(campaign.get("schema")) is not int or campaign.get("schema") != 1:
        error("schema must be 1")
    for key in ("benchmark", "campaign", "date", "title", "question", "verdict", "method", "cost_source"):
        if not isinstance(campaign.get(key), str) or not campaign[key].strip():
            error(f"{key} must be a non-empty string")
    if (
        folder.parent.name != campaign.get("benchmark")
        or folder.name != f"{campaign.get('date')}__{campaign.get('campaign')}"
    ):
        error("campaign path does not match benchmark/date/campaign")
    try:
        datetime.date.fromisoformat(campaign.get("date", ""))
    except (ValueError, TypeError):
        error("date must be ISO date")
    for key in ("limits", "missing"):
        if not isinstance(campaign.get(key), list) or not all(isinstance(x, str) and x.strip() for x in campaign[key]):
            error(f"{key} must be a list of non-empty strings")
    for key in ("arms", "details_fields"):
        obj = campaign.get(key)
        if not isinstance(obj, dict) or not all(
            isinstance(k, str) and k and isinstance(v, str) and v.strip() for k, v in obj.items()
        ):
            error(f"{key} must map names to descriptions")
    task_set = campaign.get("task_set")
    if (
        not isinstance(task_set, dict)
        or not all(k in task_set for k in ("count", "source", "selection"))
        or not _number(task_set.get("count"), True)
        or task_set.get("count") is None
        or any(not isinstance(task_set.get(k), str) or not task_set[k].strip() for k in ("source", "selection"))
    ):
        error("invalid task_set")
    for key in ("versions", "prices_usd_per_million"):
        if not isinstance(campaign.get(key), dict):
            error(f"{key} must be an object")
    versions = campaign.get("versions")
    if isinstance(versions, dict) and any(
        not isinstance(k, str) or (v is not None and not isinstance(v, str)) for k, v in versions.items()
    ):
        error("invalid versions")
    prices = campaign.get("prices_usd_per_million")
    if isinstance(prices, dict):
        for model, rates in prices.items():
            if (
                not isinstance(model, str)
                or not isinstance(rates, dict)
                or not all(k in rates and _number(rates[k]) for k in ("input", "cache_read", "cache_write", "output"))
                or ("note" in rates and not isinstance(rates["note"], str))
            ):
                error("invalid model prices")
    if not isinstance(campaign.get("published"), list):
        error("published must be a list")
    quota = campaign.get("quota")
    if quota is not None and (
        not isinstance(quota, dict)
        or not all(k in quota for k in ("provider", "before_percent", "after_percent", "window", "note"))
        or any(not _number(quota.get(k)) for k in ("before_percent", "after_percent"))
    ):
        error("invalid quota")
    has_trials = (folder / "trials.jsonl").exists()
    if has_trials == ("aggregates" in campaign):
        error("campaign must have trials.jsonl or aggregates, exclusively")
    if "aggregates" in campaign and not isinstance(campaign["aggregates"], dict):
        error("aggregates must be an object")
    ids = set()
    for i, row in enumerate(rows, 1):
        label = f"trial {i}"
        if not isinstance(row, dict) or tuple(row) != TRIAL_FIELDS:
            error(f"{label}: fields or order invalid")
            continue
        for key in ("id", "task", "client", "arm"):
            if not isinstance(row[key], str) or not row[key].strip():
                error(f"{label}: invalid {key}")
        for key in ("group", "error", "excluded", "replays"):
            if row[key] is not None and (not isinstance(row[key], str) or not row[key].strip()):
                error(f"{label}: invalid {key}")
        if type(row["series"]) is not int or row["series"] < 1:
            error(f"{label}: invalid series")
        if row["solved"] is not None and type(row["solved"]) is not bool:
            error(f"{label}: invalid solved")
        if row["started_at"] is not None:
            try:
                dt = datetime.datetime.fromisoformat(row["started_at"])
                if dt.utcoffset() != datetime.timedelta(0):
                    raise ValueError()
            except (ValueError, TypeError, AttributeError):
                error(f"{label}: invalid started_at")
        for key in ("duration_s", "requests", "usd"):
            if not _number(row[key], key == "requests"):
                error(f"{label}: invalid {key}")
        if isinstance(row["id"], str):
            prefix = f"{row['arm']}/{row['task']}/{row['series']}"
            if row["id"] != prefix and not re.fullmatch(re.escape(prefix) + r"/[1-9][0-9]*", row["id"]):
                error(f"{label}: invalid id prefix")
            if row["id"] in ids:
                error(f"{label}: duplicate id")
            ids.add(row["id"])
        arms = campaign.get("arms")
        if not isinstance(arms, dict) or not isinstance(row["arm"], str) or row["arm"] not in arms:
            error(f"{label}: unknown arm")
        descriptions = campaign.get("details_fields")
        if (
            not isinstance(row["details"], dict)
            or not isinstance(descriptions, dict)
            or not set(row["details"]).issubset(descriptions)
        ):
            error(f"{label}: undescribed details")
        models = row["models"]
        if models is not None and not isinstance(models, list):
            error(f"{label}: models must be a list or null")
            continue
        if models is None:
            continue
        valid = True
        for model in models:
            if not isinstance(model, dict) or set(model) != set(MODEL_FIELDS):
                error(f"{label}: model fields or order invalid")
                valid = False
                continue
            if model["role"] not in ("agent", "subagent", "reviewer"):
                error(f"{label}: invalid model role")
            for key in ("model", "effort"):
                if model[key] is not None and (not isinstance(model[key], str) or not model[key].strip()):
                    error(f"{label}: invalid model {key}")
            for key in MODEL_FIELDS[3:]:
                if not _number(model[key], key != "usd"):
                    error(f"{label}: invalid model {key}")
                    valid = False
        if valid:
            reqs = [m["requests"] for m in models if m["role"] in ("agent", "subagent")]
            expected_requests = sum(reqs) if all(x is not None for x in reqs) else None
            if row["requests"] != expected_requests:
                error(f"{label}: requests mismatch")
            if (
                row["usd"] is not None
                and _number(row["usd"])
                and all(
                    m["usd"] is not None and (m["requests_without_usage"] is None or m["requests_without_usage"] == 0)
                    for m in models
                )
            ):
                total = sum(m["usd"] for m in models)
                if abs(total - row["usd"]) > max(0.0005, row["usd"] * 0.005):
                    error(f"{label}: usd mismatch")
    for i, row in enumerate(rows, 1):
        if (
            isinstance(row, dict)
            and row.get("replays") is not None
            and (not isinstance(row["replays"], str) or row["replays"] not in ids)
        ):
            error(f"trial {i}: replays references missing trial")
    return errors


def _normal(text):
    text = text.replace("**", "").replace(",", ".")
    return re.sub(r"(?<=\d)[\u0020\u00a0\u202f\u2009](?=\d)", "", text)


def _matches(value, actual):
    if actual is None:
        return value == "null"
    try:
        expected = Decimal(value.replace(",", "."))
        places = max(0, -expected.as_tuple().exponent)
        rounded = Decimal(repr(actual)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return rounded == expected or Decimal(str(round(actual, places))) == expected
    except (InvalidOperation, ValueError, TypeError):
        return str(actual) == value


def _privacy(root):
    errors = []
    patterns = [
        r"/home/",
        r"/Users/",
        r"/srv/",
        r"\bt_[0-9a-f]{8}\b",
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
        r"\bsk-[A-Za-z0-9_-]{8,}",
        r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
        r"\.ts\.net\b",
    ]

    def long_string(obj):
        if isinstance(obj, str):
            return len(obj) > 1500
        if isinstance(obj, list):
            return any(long_string(v) for v in obj)
        if isinstance(obj, dict):
            return any(long_string(k) or long_string(v) for k, v in obj.items())
        return False

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            errors.append(f"{path}: cannot scan file")
            continue
        if any(re.search(p, text, re.IGNORECASE) for p in patterns):
            errors.append(f"{path}: private material detected")
        for match in re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", text):
            try:
                ip = ipaddress.IPv4Address(match)
                if any(ip in ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
                    errors.append(f"{path}: private IPv4 address detected")
                    break
            except ValueError:
                pass
        if path.name == "trials.jsonl":
            for line in text.splitlines():
                try:
                    if long_string(json.loads(line)):
                        errors.append(f"{path}: string exceeds 1500 characters")
                        break
                except ValueError:
                    pass
    return errors


def _get(obj, key):
    for part in key.split("."):
        obj = obj[part]
    return obj


def check(root=ROOT):
    root = Path(root)
    results = root / "results"
    errors = _privacy(results)
    gaps = []
    folders = sorted(p for p in results.glob("*/*") if p.is_dir())
    try:
        readme = (results / "README.md").read_text(encoding="utf-8")
    except OSError:
        readme = ""
        errors.append("results/README.md missing")
    for folder in folders:
        label = folder.relative_to(results).as_posix()
        if not re.search(r"\]\((?:\./)?" + re.escape(label) + r"/?(?:#[^)]*)?\)", readme):
            errors.append(f"{label}: missing README link")
        problems = validate(folder)
        errors.extend(problems)
        try:
            campaign, rows = load(folder)
            chosen = counted(rows)
            print(f"{label}: {len(rows)} trials, {len(chosen)} counted, {measure(chosen, 'solved')} solved")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            print(f"{label}: invalid campaign")
            if not problems:
                errors.append(f"{label}: {exc}")
            continue
        for entry in campaign.get("published", []):
            try:
                doc, text, values = entry["doc"], entry["text"], entry["values"]
                if not isinstance(doc, str) or not isinstance(text, str) or not text or not isinstance(values, dict):
                    raise ValueError("invalid published entry")
                path = (root / doc).resolve()
                if not path.is_relative_to(root.resolve()):
                    raise ValueError("published doc outside repository")
                if text not in path.read_text(encoding="utf-8"):
                    errors.append(f"{label}: published text missing in {doc}")
                selected = counted(rows, entry.get("view", "final"))
                where = entry.get("where", {})
                for field, wanted in where.items():
                    selected = [
                        r for r in selected if _get(r, field) in (wanted if isinstance(wanted, list) else [wanted])
                    ]
                declared = entry.get("gap", {})
                if not isinstance(declared, dict):
                    raise ValueError("invalid gap")  # noqa: TRY004 -- malformed campaign data is reported as a value error
                for name in declared.keys() - values.keys():
                    errors.append(f"{label}: gap {name} has no published value")
                for name, value in values.items():
                    if not isinstance(value, str):
                        raise ValueError(f"{name} value must be a string")  # noqa: TRY004 -- malformed campaign data is reported as a value error
                    needle = _normal(value)
                    if not re.search(r"(?<![\d.])" + re.escape(needle) + r"(?![\d.])", _normal(text)):
                        errors.append(f"{label}: {name} value absent from text")
                    actual = _get(campaign["aggregates"], name) if "aggregates" in campaign else measure(selected, name)
                    mismatch = actual is None or not _matches(value, actual)
                    gap = declared.get(name)
                    if gap is not None:
                        if (
                            not isinstance(gap, dict)
                            or not isinstance(gap.get("computed"), str)
                            or not isinstance(gap.get("why"), str)
                            or not gap["why"].strip()
                            or not _matches(gap["computed"], actual)
                        ):
                            errors.append(f"{label}: invalid gap {name}")
                        elif not mismatch:
                            errors.append(f"{label}: stale gap {name}")
                        else:
                            gaps.append(
                                f"{label}: {name}: published {value}, computed {gap['computed']} ({gap['why']})"
                            )
                    elif mismatch:
                        errors.append(f"{label}: {name} published {value}, computed {actual}")
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                errors.append(f"{label}: invalid published entry: {exc}")
    for gap in gaps:
        print("GAP:", gap)
    for error in errors:
        print("ERROR:", error)
    return errors


def compare(folder, arm_a, arm_b, view="final"):
    campaign, rows = load(folder)
    if arm_a == arm_b or arm_a not in campaign["arms"] or arm_b not in campaign["arms"]:
        raise ValueError("choose two different campaign arms")
    selected = counted(rows, view)
    by_arm = {arm: {} for arm in (arm_a, arm_b)}
    for row in selected:
        if row["arm"] in by_arm:
            key = (row["task"], row["series"])
            if key in by_arm[row["arm"]]:
                raise ValueError("multiple counted trials for one arm/task/series")
            by_arm[row["arm"]][key] = row
    common = by_arm[arm_a].keys() & by_arm[arm_b].keys()
    result = {"pairs": len(common), "arms": {}}
    for arm in (arm_a, arm_b):
        subset = [by_arm[arm][key] for key in sorted(common)]
        tokens = {}
        for field in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens"):
            vals = [m[field] for row in subset if row["models"] is not None for m in row["models"]]
            tokens[field] = (
                None if any(row["models"] is None for row in subset) or any(v is None for v in vals) else sum(vals)
            )
        result["arms"][arm] = {
            name: measure(subset, name) for name in ("solved", "usd", "usd_per_solved", "requests", "seconds_median")
        }
        result["arms"][arm]["tokens"] = tokens
    for arm, other in ((arm_a, arm_b), (arm_b, arm_a)):
        result["arms"][arm]["solved_only"] = [
            f"{task}/{series}"
            for task, series in sorted(common)
            if by_arm[arm][task, series]["solved"] is True and by_arm[other][task, series]["solved"] is False
        ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("list")
    cmp = sub.add_parser("compare")
    cmp.add_argument("campaign")
    cmp.add_argument("arm_a")
    cmp.add_argument("arm_b")
    cmp.add_argument("--view", choices=("first", "final"), default="final")
    cmp.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command == "check":
        return int(bool(check()))
    if args.command == "list":
        for path in sorted((ROOT / "results").glob("*/*/campaign.json")):
            try:
                campaign, rows = load(path.parent)
                print(f"{path.parent.relative_to(ROOT / 'results')}: {campaign['title']} ({len(rows)} trials)")
            except (OSError, ValueError, KeyError) as exc:
                print(f"ERROR: {path}: {exc}")
                return 1
        return 0
    folder = Path(args.campaign)
    if not folder.exists():
        folder = ROOT / "results" / folder
    try:
        result = compare(folder, args.arm_a, args.arm_b, args.view)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"Matched task/series: {result['pairs']}\nMeasure\t{args.arm_a}\t{args.arm_b}")
            for key in ("solved", "usd", "usd_per_solved", "requests", "seconds_median", "tokens", "solved_only"):
                values = (result["arms"][arm][key] for arm in (args.arm_a, args.arm_b))
                print(key, *(round(v, 4) if isinstance(v, float) else v for v in values), sep="\t")
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
