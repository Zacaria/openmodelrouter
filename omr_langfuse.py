"""Export OMR receipts to Langfuse and report cost in dollars. Standard library only.

Receipts carry no prompt or response, and this module sends only a fixed allowlist of
their fields: model, token counts by category, route, decision, duration, status.
Langfuse computes the dollar cost from the model and the tokens. Nothing here is read
from or written to the gateway request path.
"""

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ENVIRONMENT = "omr"
SAFE = re.compile(r"[A-Za-z0-9_.:/@+-]{1,120}")
USAGE_KEYS = ("input", "output", "input_cache_read", "input_cache_creation")
ENV_FILE = os.path.join(os.path.expanduser("~"), ".hermes", ".env")


class LangfuseError(RuntimeError):
    pass


# ---------------------------------------------------------------- credentials


def load_credentials(environ=None, env_file=ENV_FILE):
    """Read the native Hermes Langfuse settings at run time; nothing is copied elsewhere."""
    environ = os.environ if environ is None else environ
    names = {
        "base": ("HERMES_LANGFUSE_BASE_URL", "LANGFUSE_HOST"),
        "public": ("HERMES_LANGFUSE_PUBLIC_KEY", "LANGFUSE_PUBLIC_KEY"),
        "secret": ("HERMES_LANGFUSE_SECRET_KEY", "LANGFUSE_SECRET_KEY"),
    }
    values = {}
    if env_file and os.path.exists(env_file):
        with open(env_file, encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep:
                    values[key.strip()] = value.strip().strip("\"'")
    values.update({k: v for k, v in environ.items() if v})
    found = {}
    for field, options in names.items():
        found[field] = next((values[o] for o in options if values.get(o)), None)
    missing = [field for field, v in found.items() if not v]
    if missing:
        raise LangfuseError("Langfuse settings missing: " + ", ".join(missing))
    return {
        "base": found["base"].rstrip("/"),
        "auth": "Basic " + base64.b64encode(f"{found['public']}:{found['secret']}".encode()).decode(),
    }


def call(creds, method, path, body=None, timeout=60, headers=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        creds["base"] + path,
        data=data,
        method=method,
        headers={"Authorization": creds["auth"], "Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise LangfuseError(f"{method} {path} -> HTTP {error.code}: {detail}") from None
    except (urllib.error.URLError, OSError) as error:
        raise LangfuseError(f"{method} {path} failed: {error}") from None


# ---------------------------------------------------------------- receipts -> events


def _int(value):
    return value if type(value) is int and value >= 0 else None


def usage_details(usage):
    """Disjoint token categories, named as Langfuse model prices name them.

    OpenAI chat/responses usage counts cached tokens inside the input total; Anthropic
    usage reports them separately. Subtracting only where the protocol includes them
    keeps every token priced exactly once.
    """
    if not isinstance(usage, dict):
        return {}
    chat = _int(usage.get("prompt_tokens")) is not None
    inclusive = chat or ("input_tokens_details" in usage and "cache_read_input_tokens" not in usage)
    total_in = _int(usage.get("prompt_tokens" if chat else "input_tokens"))
    output = _int(usage.get("completion_tokens" if chat else "output_tokens"))
    details = usage.get("prompt_tokens_details" if chat else "input_tokens_details")
    details = details if isinstance(details, dict) else {}
    cache_read = _int(usage.get("cache_read_input_tokens"))
    cache_write = _int(usage.get("cache_creation_input_tokens"))
    if cache_read is None:
        cache_read = _int(details.get("cached_tokens"))
    if cache_write is None:
        cache_write = _int(details.get("cache_write_tokens"))
    result = {}
    if total_in is not None:
        result["input"] = max(0, total_in - (cache_read or 0) - (cache_write or 0)) if inclusive else total_in
    if output is not None:
        result["output"] = output
    if cache_read is not None:
        result["input_cache_read"] = cache_read
    if cache_write is not None:
        result["input_cache_creation"] = cache_write
    return result


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 - retain existing ISO timestamp normalization
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _iso(moment):
    return moment.astimezone(datetime.UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _safe(value):
    return value if isinstance(value, str) and SAFE.fullmatch(value) else None


def skip_reason(row):
    if not isinstance(row, dict):
        return "malformed"
    if not _safe(row.get("request_id")):
        return "malformed"
    if row.get("route") is None:
        return "no_route"  # rejected before routing, e.g. a probe
    if not _safe(row["route"]):
        return "malformed"  # not a plain route name: never exported
    if _timestamp(row.get("ts")) is None:
        return "no_timestamp"  # receipt written before `ts` existed
    return None


def _attr(key, value):
    if isinstance(value, bool):
        typed = {"boolValue": value}
    elif isinstance(value, int):
        typed = {"intValue": str(value)}
    elif isinstance(value, float):
        typed = {"doubleValue": value}
    else:
        typed = {"stringValue": str(value)}
    return {"key": key, "value": typed}


def _hex(value, length):
    """Stable OTLP ids: the request UUID itself for traces, a digest elsewhere."""
    plain = value.replace("-", "").lower()
    if length == 32 and re.fullmatch(r"[0-9a-f]{32}", plain):
        return plain
    return hashlib.sha256(value.encode()).hexdigest()[:length]


def span_for(row, environment=ENVIRONMENT):
    """One OTLP span (a Langfuse generation) per receipt, or None when the receipt has no usable identity.

    Only allowlisted receipt fields are copied. The span has no input or output attribute.
    """
    if skip_reason(row):
        return None
    end = _timestamp(row["ts"])
    assert end is not None
    elapsed = row.get("elapsed_ms")
    elapsed = (
        elapsed if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool) and 0 <= elapsed < 1e9 else 0
    )
    start = end - datetime.timedelta(milliseconds=elapsed)
    model = None if row.get("model_identity_unrecognized") else _safe(row.get("model_observed"))
    status = _safe(row.get("status")) or "unknown"
    meta = {"route": _safe(row["route"]), "status": status, "elapsed_ms": round(elapsed, 1)}
    for key in (
        "reason",
        "model_requested",
        "effort_requested",
        "effort_transmitted",
        "effort_source",
        "effort_acknowledged",
        "effort_applied",
    ):
        if _safe(row.get(key)):
            meta[key] = row[key]
    if _int(row.get("upstream_status")) is not None:
        meta["upstream_status"] = row["upstream_status"]
    if isinstance(row.get("decision_ms"), (int, float)) and not isinstance(row["decision_ms"], bool):
        meta["decision_ms"] = round(row["decision_ms"], 3)
    decision = row.get("decision_usage")
    if isinstance(decision, dict):
        for key in ("input_tokens", "output_tokens"):
            if _int(decision.get(key)) is not None:
                meta["decision_" + key] = decision[key]
    for key in ("cancelled", "model_identity_unrecognized"):
        if row.get(key) is True:
            meta[key] = True
    detail = (row.get("usage") or {}).get("completion_tokens_details") if isinstance(row.get("usage"), dict) else None
    if isinstance(detail, dict) and _int(detail.get("reasoning_tokens")) is not None:
        meta["reasoning_tokens_included_in_output"] = detail["reasoning_tokens"]
    rid = row["request_id"]
    attributes = [
        _attr("langfuse.observation.type", "generation"),
        _attr("langfuse.environment", environment),
        _attr("langfuse.trace.name", "omr-request"),
        {"key": "langfuse.trace.tags", "value": {"arrayValue": {"values": [{"stringValue": "omr"}]}}},
        _attr("langfuse.observation.usage_details", json.dumps(usage_details(row.get("usage")), sort_keys=True)),
    ]
    if model:
        attributes.append(_attr("langfuse.observation.model.name", model))
    session = _safe(row.get("session"))
    if session:
        attributes.append(_attr("langfuse.session.id", session))
    for key, value in meta.items():
        attributes.append(_attr("langfuse.observation.metadata." + key, value))
    span = {
        "traceId": _hex(rid, 32),
        "spanId": _hex(rid, 16),
        "name": "omr:" + meta["route"],
        "kind": 3,
        "startTimeUnixNano": str(int(start.timestamp() * 1e9)),
        "endTimeUnixNano": str(int(end.timestamp() * 1e9)),
        "attributes": attributes,
        "status": {"code": 1},
    }
    if status != "completed":
        span["status"] = {"code": 2, "message": status}
        attributes.append(_attr("langfuse.observation.level", "ERROR"))
        attributes.append(_attr("langfuse.observation.status_message", status))
    return span


# ---------------------------------------------------------------- export


def send(creds, spans):
    """Post one OTLP batch. A rejected span must fail the export, not vanish."""
    body = {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("service.name", "omr-receipt-export")]},
                "scopeSpans": [{"scope": {"name": "omr_langfuse"}, "spans": spans}],
            }
        ]
    }
    _, result = call(creds, "POST", "/api/public/otel/v1/traces", body, headers={"x-langfuse-ingestion-version": "4"})
    rejected = (result.get("partialSuccess") or {}).get("rejectedSpans")
    if rejected:
        raise LangfuseError(
            "Langfuse rejected {} span(s): {}".format(rejected, str(result["partialSuccess"].get("errorMessage"))[:300])
        )


def export(receipts, creds, environment=ENVIRONMENT, state_path=None, batch_size=40, dry_run=False):
    state_path = state_path or receipts + ".langfuse-offset"
    offset = 0
    try:
        with open(state_path, encoding="utf-8") as f:
            offset = int(json.load(f)["offset"])
    except (OSError, ValueError, KeyError, TypeError):
        offset = 0
    size = os.path.getsize(receipts)
    if offset > size:
        offset = 0  # file replaced or rotated
    summary = {"sent": 0, "skipped": {}, "offset_from": offset}
    pending, consumed = [], offset
    with open(receipts, "rb") as f:
        f.seek(offset)
        while True:
            line = f.readline()
            if not line.endswith(b"\n"):
                break  # partial last line: leave it for the next run
            consumed += len(line)
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            span = span_for(row, environment)
            if span is None:
                reason = skip_reason(row)
                summary["skipped"][reason] = summary["skipped"].get(reason, 0) + 1
            else:
                pending.append(span)
    if not dry_run:
        for start in range(0, len(pending), batch_size):
            send(creds, pending[start : start + batch_size])
        if consumed != offset:
            tmp = state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"offset": consumed}, f)
            os.replace(tmp, state_path)
    summary["sent"] = len(pending)
    summary["offset_to"] = consumed
    return summary


# ---------------------------------------------------------------- prices


def list_models(creds):
    models, page = [], 1
    while True:
        _, result = call(creds, "GET", f"/api/public/models?limit=100&page={page}")
        models += result["data"]
        if page >= result["meta"]["totalPages"]:
            return models
        page += 1


def find_model(models, name):
    for model in models:
        try:
            if re.search(model["matchPattern"], name):
                return model
        except re.error:
            continue
    return None


def ensure_prices(creds, wanted, route_models=()):
    """Create the declared models that Langfuse cannot already resolve. Never edits an existing model."""
    models = list_models(creds)
    created, present = [], []
    for entry in wanted:
        name = entry["modelName"]
        existing = find_model(models, name)
        if existing:
            present.append(name)
            continue
        tier = {"name": "Standard", "isDefault": True, "priority": 0, "conditions": [], "prices": dict(entry["prices"])}
        body = {
            "modelName": name,
            "matchPattern": f"(?i)^({re.escape(name)})$",
            "unit": "TOKENS",
            "pricingTiers": [tier],
        }
        call(creds, "POST", "/api/public/models", body)
        created.append(name)
        models = list_models(creds)
    unpriced = sorted({m for m in route_models if m and not find_model(models, m)})
    return {"created": created, "present": present, "unpriced_route_models": unpriced}


# ---------------------------------------------------------------- report


def baseline_cost(usage, model):
    """Same token categories at another model's prices. An estimate, never the executed arm."""
    prices = model.get("prices") or {}
    total, missing = 0.0, []
    for key, count in usage.items():
        entry = prices.get(key) or (prices.get("input") if key.startswith("input") else None)
        if entry is None:
            missing.append(key)
            continue
        total += count * entry["price"]
    return total, missing


def fetch_generations(creds, since, until, environment=ENVIRONMENT):
    """All generations in the window. OTLP ingestion appends, so a re-sent span would show twice: keep one per id."""
    seen, cursor = {}, None
    while True:
        query = (
            "/api/public/v2/observations?type=GENERATION&limit=50&environment={}&fromStartTime={}&toStartTime={}"
            "&fields={}".format(
                urllib.parse.quote(environment),
                urllib.parse.quote(since),
                urllib.parse.quote(until),
                urllib.parse.quote("core,basic,usage,model"),
            )
        )
        if cursor:
            query += "&cursor=" + urllib.parse.quote(cursor)
        _, result = call(creds, "GET", query)
        for g in result["data"]:
            seen[g["id"]] = g
        cursor = (result.get("meta") or {}).get("cursor")
        if not cursor:
            return list(seen.values())


def report(creds, since, until, baseline_model, group="day", environment=ENVIRONMENT):
    baseline = find_model(list_models(creds), baseline_model)
    if baseline is None:
        raise LangfuseError(f"baseline model {baseline_model!r} has no Langfuse price")
    width = {"day": 10, "hour": 13, "month": 7, "all": 0}[group]
    buckets = {}
    for g in fetch_generations(creds, since, until, environment):
        b = buckets.setdefault(
            (g.get("startTime") or "")[:width] or "all",
            {"calls": 0, "tokens": 0, "real_usd": 0.0, "baseline_usd": 0.0, "unpriced_calls": 0},
        )
        usage = {k: v for k, v in (g.get("usageDetails") or {}).items() if k in USAGE_KEYS and type(v) is int}
        cost = g.get("totalCost")
        b["calls"] += 1
        b["tokens"] += sum(usage.values())
        if usage and (cost is None or not g.get("model")):
            b["unpriced_calls"] += 1  # tokens without a price: real cost is a floor
        b["real_usd"] += cost or 0.0
        b["baseline_usd"] += baseline_cost(usage, baseline)[0]
    return {
        "baseline_model": baseline_model,
        "environment": environment,
        "group": group,
        "periods": dict(sorted(buckets.items())),
    }


def format_report(result):
    lines = [
        f"Coût réel vs même volume au prix de {result['baseline_model']} (estimation)",
        "",
        f"{'période':<14}{'appels':>8}{'tokens':>12}{'réel $':>12}{'estimé $':>12}{'écart $':>12}{'sans prix':>11}",
    ]
    total = {"calls": 0, "tokens": 0, "real_usd": 0.0, "baseline_usd": 0.0, "unpriced_calls": 0}
    for period, b in result["periods"].items():
        lines.append(
            f"{period:<14}{b['calls']:>8}{b['tokens']:>12}{b['real_usd']:>12.4f}{b['baseline_usd']:>12.4f}{b['baseline_usd'] - b['real_usd']:>12.4f}{b['unpriced_calls']:>11}"
        )
        for k in total:
            total[k] += b[k]
    lines.append(
        f"{'total':<14}{total['calls']:>8}{total['tokens']:>12}{total['real_usd']:>12.4f}{total['baseline_usd']:>12.4f}{total['baseline_usd'] - total['real_usd']:>12.4f}{total['unpriced_calls']:>11}"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------- cli


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    e = sub.add_parser("export", help="send new receipts to Langfuse")
    e.add_argument("--receipts", required=True)
    e.add_argument("--state")
    e.add_argument("--environment", default=ENVIRONMENT)
    e.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("prices", help="declare missing model prices")
    p.add_argument("--file", default=os.path.join(here, "langfuse-prices.json"))
    p.add_argument("--config", help="OMR config: report its route models that Langfuse cannot price")
    r = sub.add_parser("report", help="real cost vs same tokens at a baseline model")
    r.add_argument("--baseline-model", required=True)
    r.add_argument("--since", required=True, help="ISO 8601 UTC, e.g. 2026-11-18T00:00:00Z")
    r.add_argument("--until")
    r.add_argument("--by", choices=("hour", "day", "month", "all"), default="day")
    r.add_argument("--environment", default=ENVIRONMENT)
    r.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        creds = load_credentials()
        if args.action == "export":
            print(json.dumps(export(args.receipts, creds, args.environment, args.state, dry_run=args.dry_run)))
        elif args.action == "prices":
            with open(args.file, encoding="utf-8") as f:
                wanted = json.load(f)["models"]
            route_models = []
            if args.config:
                with open(args.config, encoding="utf-8") as f:
                    route_models = [v.get("model") for v in json.load(f).get("routes", {}).values()]
            print(json.dumps(ensure_prices(creds, wanted, route_models)))
        else:
            until = args.until or _iso(datetime.datetime.now(datetime.UTC))
            result = report(creds, args.since, until, args.baseline_model, args.by, args.environment)
            print(json.dumps(result, indent=2) if args.json else format_report(result))
    except (LangfuseError, OSError) as error:
        print("omr_langfuse: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
