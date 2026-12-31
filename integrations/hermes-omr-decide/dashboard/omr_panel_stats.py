"""Read-only aggregation of local OMR receipts and usage journal."""

import base64
import bisect
import json
import math
import re
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class InvalidFilter(ValueError):
    pass


_lock = threading.RLock()
_cache = {}
_prices = {}
_KEYS = ("input", "cache_read", "cache_write", "output")


def _timestamp(value):
    try:
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 - support all existing timestamp forms
        return value if value.utcoffset() is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _usage(row, source):
    if source == "chat":
        return None
    if source == "journal":
        u = row
        fields = ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")
        if not any(_number(u.get(k)) is not None for k in fields):
            return None
        result = {k: max(0, _number(u.get(f)) or 0) for k, f in zip(_KEYS, fields)}
        result["reasoning"] = _number(u.get("reasoning_tokens"))
        return result
    u = row.get("usage")
    if not isinstance(u, dict) or not u:
        return None
    inp = _number(u.get("input_tokens"))
    if inp is None:
        inp = _number(u.get("prompt_tokens"))
    out = _number(u.get("output_tokens"))
    if out is None:
        out = _number(u.get("completion_tokens"))
    if inp is None and out is None:
        return None
    details = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
    details = details if isinstance(details, dict) else {}
    outdetails = u.get("output_tokens_details") or u.get("completion_tokens_details") or {}
    outdetails = outdetails if isinstance(outdetails, dict) else {}
    read = max(0, _number(details.get("cached_tokens")) or 0)
    write = max(0, _number(details.get("cache_write_tokens")) or 0)
    return {
        "input": max(0, (inp or 0) - read - write),
        "cache_read": read,
        "cache_write": write,
        "output": max(0, out or 0),
        "reasoning": _number(outdetails.get("reasoning_tokens")),
    }


def _normalise(row, source):
    at = _timestamp(row.get("ts"))
    if at is None:
        return None
    journal = source == "journal"
    kind = row.get("kind")
    if journal and kind not in ("usage", "fallback", "choice"):
        return None
    if source == "chat" and kind != "decide":
        return None
    raw = row.get("status")
    status = "ok" if raw in ("decided", "completed") else "cancelled" if raw == "cancelled" else "error"
    classification = row.get("classification")
    classification = classification if isinstance(classification, dict) else {}
    ms = _number(row.get("decision_ms")) or 0
    model = (
        row.get("model_selected")
        if source == "chat"
        else row.get("model")
        if journal
        else row.get("model_observed") or row.get("model_requested")
    )
    effort = (
        row.get("effort_selected")
        if source == "chat"
        else row.get("effort")
        if journal
        else row.get("effort_transmitted")
    )
    return {
        "at": at,
        "id": row.get("request_id"),
        "source": "chat" if journal else source,
        "kind": kind if journal else "receipt",
        "model": model or None,
        "effort": effort or None,
        "mode": row.get("profile") if source == "engine" else None,
        "status": "ok" if journal else status,
        "raw_status": raw,
        "error": (row.get("error") or raw) if not journal and status == "error" else None,
        "reason": row.get("rule") if source == "chat" else row.get("reason") if not journal else None,
        "score": _number(classification.get("complexity_score") if source == "chat" else row.get("decision_score")),
        "decision_ms": ms,
        "elapsed_ms": _number(row.get("elapsed_ms")),
        "tokens": _usage(row, source),
        "unknown_cache": journal and kind == "usage" and row.get("cache_read_tokens") is None,
    }


def _load(path, source):
    if path is None:
        return False, ()
    path = Path(path)
    key = (str(path.absolute()), source)
    with _lock:
        try:
            stat = path.stat()
            version = (stat.st_mtime_ns, stat.st_size)
            if key in _cache and _cache[key][0] == version:
                return True, _cache[key][1]
            rows = []
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        item = json.loads(line)
                        if isinstance(item, dict):
                            item = _normalise(item, source)
                            if item is not None:
                                item["_ordinal"] = len(rows)
                                rows.append(item)
                    except (ValueError, TypeError):
                        continue
            _cache[key] = (version, tuple(rows))
            return True, _cache[key][1]
        except (OSError, UnicodeError):
            _cache.pop(key, None)
            return False, ()


def _price(model, usage):
    try:
        if not model:
            return None
        name = re.sub(r"\[1m\]$", "", model)
        provider = "anthropic" if name.startswith("claude") else "openai" if name.startswith("gpt") else None
        now = time.monotonic()
        with _lock:
            cached = _prices.get(name)
            if cached and cached[0] > now:
                entry = cached[1]
            else:
                from agent.usage_pricing import get_pricing_entry

                entry = get_pricing_entry(name, provider=provider)
                _prices[name] = (now + (3600 if entry is not None else 300), entry)
        if entry is None or entry.source == "none":
            return None
        threshold = entry.tier_threshold_tokens
        above = (
            threshold is not None
            and sum(usage.get(k, 0) or 0 for k in ("input", "cache_read", "cache_write")) > threshold
        )
        result = float(entry.request_cost or 0)
        for k in _KEYS:
            count = usage.get(k, 0) or 0
            rate = getattr(entry, k + "_cost_per_million", None)
            higher = getattr(entry, k + "_cost_per_million_above", None) if above else None
            if higher is not None:
                rate = higher
            if count and rate is None:
                return None
            if rate is not None:
                result += count * float(rate) / 1000000
        return result
    except Exception:  # noqa: BLE001 - pricing is optional and may come from plugins
        return None


def _filters(query, now):
    q = {k: v or None for k, v in query.items()}
    days = q.get("days") or "7"
    if days not in ("1", "7", "30", "90"):
        raise InvalidFilter("Période inconnue")
    try:
        zone = ZoneInfo(q.get("tz") or "UTC")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise InvalidFilter("Fuseau horaire inconnu") from None
    for key, allowed in (
        ("source", ("chat", "engine")),
        ("mode", ("economy", "balanced", "quality")),
        ("status", ("ok", "error", "cancelled")),
    ):
        if q.get(key) is not None and q[key] not in allowed:
            raise InvalidFilter("Filtre " + key + " inconnu")
    now = now or datetime.now(UTC)
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(zone)
    days = int(days)
    if days == 1:
        endhour = local.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        starts = [(endhour - timedelta(hours=i)).astimezone(zone) for i in range(23, -1, -1)]
    else:
        starts = [
            datetime.combine(local.date() - timedelta(days=i), datetime.min.time(), zone)
            for i in range(days - 1, -1, -1)
        ]
    return q, now, zone, days, starts


def _matches(row, q):
    if q.get("source") and q["source"] != row["source"]:
        return False
    if q.get("model") and (row["kind"] == "fallback" or q["model"] != row["model"]):
        return False
    if q.get("effort") and (row["kind"] == "fallback" or (row["effort"] or "unset") != q["effort"]):
        return False
    if q.get("mode") and q["mode"] != row["mode"]:
        return False
    return not (q.get("status") and q["status"] != row["status"])


def _values(paths):
    data = {s: _load(paths.get(s), s) for s in ("chat", "engine", "journal")}
    choices = {r["id"]: r for r in data["journal"][1] if r["kind"] == "choice" and r["id"]}
    chat = [
        dict(r, model=choices[r["id"]]["model"], effort=choices[r["id"]]["effort"]) if r["id"] in choices else r
        for r in data["chat"][1]
    ]
    data["chat"] = (data["chat"][0], chat)
    data["journal"] = (data["journal"][0], [r for r in data["journal"][1] if r["kind"] != "choice"])
    return data


def _money(row, price):
    if (
        row["tokens"] is None
        or row.get("unknown_cache")
        or (row["kind"] == "receipt" and (row["source"] != "engine" or row["status"] != "ok"))
    ):
        return None, None
    usage = {k: row["tokens"][k] for k in _KEYS}

    def call(model):
        try:
            value = price(model, usage)
            return float(value) if value is not None and math.isfinite(float(value)) else None
        except Exception:  # noqa: BLE001 - an unavailable price must not break the dashboard
            return None

    return call(row["model"]), call("claude-opus-5-6")


def _percentiles(values):
    values = sorted(values)
    return {
        "count": len(values),
        "p50": values[math.ceil(len(values) * 0.5) - 1] if values else None,
        "p95": values[math.ceil(len(values) * 0.95) - 1] if values else None,
        "max": values[-1] if values else None,
    }


def _aggregate(rows):
    receipts = [r for r in rows if r["kind"] == "receipt"]
    tokenrows = [r["tokens"] for r in rows if r["tokens"] is not None]
    tokens = {k: sum(t[k] for t in tokenrows) if tokenrows else None for k in _KEYS}
    reasoning = [t["reasoning"] for t in tokenrows if t["reasoning"] is not None]
    tokens["reasoning"] = sum(reasoning) if reasoning else None
    tokens["total"] = sum(tokens[k] for k in _KEYS) if tokenrows else None
    priced = [r["cost"] for r in rows if r["cost"] is not None]
    refs = [r["reference"] for r in rows if r["reference"] is not None]
    pairs = [(r["cost"], r["reference"]) for r in rows if r["cost"] is not None and r["reference"] is not None]
    saving = sum(b - a for a, b in pairs) if pairs else None
    reference = sum(b for _, b in pairs)
    times = [r["decision_ms"] for r in receipts if r["decision_ms"] > 0]
    return {
        "requests": len(receipts),
        "choices": len(times),
        "follow_ups": len(receipts) - len(times),
        "ok": sum(r["status"] == "ok" for r in receipts),
        "errors": sum(r["status"] == "error" for r in receipts),
        "cancelled": sum(r["status"] == "cancelled" for r in receipts),
        "fallbacks": sum(r["kind"] == "fallback" for r in rows),
        "cost_usd": sum(priced) if priced else None,
        "reference_usd": sum(refs) if refs else None,
        "saving_usd": saving,
        "saving_ratio": saving / reference if pairs and reference else None,
        "priced": len(priced),
        "unpriced": sum(
            r["tokens"] is not None
            and r["cost"] is None
            and (r["kind"] == "usage" or r["source"] == "engine" and r["status"] == "ok")
            for r in rows
        ),
        "tokens": tokens,
        "decision_ms": _percentiles(times),
    }


def _prepare(paths, query, price, now):
    q, now, zone, days, starts = _filters(query, now)
    data = _values(paths)
    start = starts[0].astimezone(UTC)
    end = now.astimezone(UTC)
    rows = []
    for source in ("chat", "engine", "journal"):
        for original in data[source][1]:
            if start <= original["at"].astimezone(UTC) <= end and _matches(original, q):
                row = original.copy()
                row["cost"], row["reference"] = _money(row, price or _price)
                rows.append(row)
    return q, now, zone, days, starts, data, rows


def overview(paths, query, price=None, now=None):
    q, now, zone, days, starts, data, rows = _prepare(paths, query, price, now)
    journal_readable = data["journal"][0]
    totals = _aggregate(rows)
    if not journal_readable:
        totals["fallbacks"] = None
    since90 = now.astimezone(zone).date() - timedelta(days=89)
    opts = [
        r
        for s in ("chat", "engine", "journal")
        for r in data[s][1]
        if r["kind"] != "fallback"
        and since90 <= r["at"].astimezone(zone).date() <= now.astimezone(zone).date()
        and r["at"] <= now
    ]
    options = {
        "sources": sorted({r["source"] for r in opts}),
        "models": sorted({r["model"] for r in opts if r["model"]}),
        "efforts": sorted({r["effort"] or "unset" for r in opts}),
        "modes": sorted({r["mode"] for r in opts if r["mode"]}),
        "statuses": sorted({r["status"] for r in opts}),
    }
    sources = {}
    for source in ("chat", "engine"):
        items = data[source][1]
        costitems = data["journal"][1] if source == "chat" else items
        dates = [r["at"] for r in items]
        costs = [r["at"] for r in costitems if r["tokens"] is not None]
        sources[source] = {
            "readable": data[source][0],
            "first_at": min(dates).isoformat() if dates else None,
            "last_at": max(dates).isoformat() if dates else None,
            "cost_since": min(costs).isoformat() if costs else None,
        }
    grouped = [[] for _ in starts]
    boundaries = [d.timestamp() for d in starts]
    for r in rows:
        i = bisect.bisect_right(boundaries, r["at"].timestamp()) - 1
        if 0 <= i < len(grouped):
            grouped[i].append(r)
    # A source is measurable from its first valid receipt or journal row, independent of filters.
    candidates = [
        r["at"]
        for s in ("chat", "engine", "journal")
        for r in data[s][1]
        if not q.get("source") or r["source"] == q["source"]
    ]
    first = min(candidates).timestamp() if candidates else None
    buckets = []
    for i, (start, group) in enumerate(zip(starts, grouped)):
        a = _aggregate(group)
        measured = first is not None and first < (
            boundaries[i + 1] if i + 1 < len(boundaries) else now.timestamp() + 1e-6
        )
        models = defaultdict(int)
        for r in group:
            if r["kind"] == "receipt" and r["model"] is not None:
                models[r["model"]] += 1
        buckets.append(
            {
                "start": start.isoformat(),
                "requests": a["requests"] if measured else None,
                "errors": a["errors"] if measured else None,
                "fallbacks": a["fallbacks"] if measured and journal_readable else None,
                "cost_usd": a["cost_usd"],
                "reference_usd": a["reference_usd"],
                "decision_p50": a["decision_ms"]["p50"],
                "decision_p95": a["decision_ms"]["p95"],
                "tokens": {k: a["tokens"][k] for k in _KEYS},
                "models": dict(models),
            }
        )
    groups = defaultdict(list)
    for r in rows:
        if r["kind"] != "fallback":
            groups[(r["source"], r["model"])].append(r)
    models = []
    for (source, model), group in groups.items():
        a = _aggregate(group)
        t = a["tokens"]
        denominator = sum(t[k] or 0 for k in ("input", "cache_read", "cache_write"))
        models.append(
            {
                "source": source,
                "model": model,
                "requests": a["requests"],
                "errors": a["errors"],
                "cost_usd": a["cost_usd"],
                "reference_usd": a["reference_usd"],
                "tokens": t["total"],
                "cache_ratio": t["cache_read"] / denominator if denominator else None,
            }
        )
    models.sort(key=lambda x: -x["requests"])
    receipts = [r for r in rows if r["kind"] == "receipt"]

    def breakdown(key, include, fields):
        groups = defaultdict(list)
        for r in receipts:
            if include(r):
                groups[tuple(r[k] for k in key)].append(r)
        result = []
        for values, group in groups.items():
            a = _aggregate(group)
            item = dict(zip(key, values))
            item["requests"] = len(group)
            for field in fields:
                item[field] = max(r["at"] for r in group).isoformat() if field == "last_at" else a[field]
            result.append(item)
        return sorted(result, key=lambda x: -x["requests"])

    histogram = []
    low = 0
    for bound in (25, 50, 100, 250, 500, 1000, None):
        histogram.append(
            {
                "upto_ms": bound,
                "requests": sum(
                    r["decision_ms"] > low and (bound is None or r["decision_ms"] <= bound) for r in receipts
                ),
            }
        )
        low = bound
    return {
        "generated_at": now.isoformat(),
        "period": {
            "days": days,
            "from": starts[0].isoformat(),
            "to": now.astimezone(zone).isoformat(),
            "unit": "hour" if days == 1 else "day",
        },
        "filters": {k: q.get(k) for k in ("source", "model", "effort", "mode", "status")},
        "options": options,
        "sources": sources,
        "totals": totals,
        "buckets": buckets,
        "models": models,
        "efforts": breakdown(("effort",), lambda r: True, ()),
        "modes": breakdown(("mode",), lambda r: bool(r["mode"]), ("errors", "cost_usd", "reference_usd")),
        "reasons": breakdown(("source", "reason"), lambda r: bool(r["reason"]), ()),
        "errors": breakdown(("source", "error"), lambda r: r["status"] == "error" and bool(r["error"]), ("last_at",)),
        "decision_histogram": histogram,
    }


def decisions(paths, query, price=None, now=None):
    q, now, _zone, _days, _starts, _data, rows = _prepare(paths, query, price, now)
    try:
        limit = int(q.get("limit") or 50)
        if not 1 <= limit <= 200:
            raise ValueError
    except (ValueError, TypeError):
        raise InvalidFilter("Limite invalide") from None
    receipts = [r for r in rows if r["kind"] == "receipt"]

    # The append-stable ordinal distinguishes even duplicate IDs and timestamps.
    def key(r):
        return (r["at"].timestamp(), str(r["id"] or ""), r["source"], r["_ordinal"])

    receipts.sort(key=key, reverse=True)
    total = len(receipts)
    if q.get("before"):
        try:
            cursor = json.loads(base64.b64decode(q["before"], altchars=b"-_", validate=True))
            if (
                not isinstance(cursor, list)
                or len(cursor) != 4
                or not isinstance(cursor[0], (int, float))
                or not math.isfinite(cursor[0])
                or not all(isinstance(x, str) for x in cursor[1:3])
                or cursor[2] not in ("chat", "engine")
                or not isinstance(cursor[3], int)
                or cursor[3] < 0
            ):
                raise ValueError
            receipts = [r for r in receipts if key(r) < tuple(cursor)]
        except (ValueError, TypeError, UnicodeError):
            raise InvalidFilter("Curseur invalide") from None
    page = receipts[:limit]
    next_cursor = (
        base64.urlsafe_b64encode(json.dumps(key(page[-1]), separators=(",", ":")).encode()).decode()
        if len(receipts) > limit
        else None
    )
    output = []
    for r in page:
        output.append(
            {
                "id": r["id"],
                "at": r["at"].isoformat(),
                "source": r["source"],
                "model": r["model"],
                "effort": r["effort"],
                "mode": r["mode"],
                "status": r["status"],
                "raw_status": r["raw_status"],
                "error": r["error"],
                "reason": r["reason"],
                "score": r["score"],
                "scored": r["decision_ms"] > 0,
                "decision_ms": r["decision_ms"],
                "elapsed_ms": r["elapsed_ms"],
                "tokens": r["tokens"],
                "cost_usd": r["cost"],
                "reference_usd": r["reference"],
            }
        )
    return {"rows": output, "next": next_cursor, "total": total}


def scores(paths, source, days=30, now=None):
    if source not in ("chat", "engine"):
        raise InvalidFilter("Source inconnue")
    now = now or datetime.now(UTC)
    rows = _load(paths.get(source), source)[1]
    return [
        r["score"]
        for r in sorted(rows, key=lambda r: r["at"])
        if r["score"] is not None and now - timedelta(days=days) <= r["at"] <= now
    ]


def models_seen(paths, source):
    if source not in ("chat", "engine"):
        raise InvalidFilter("Source inconnue")
    return sorted({r["model"] for r in _load(paths.get(source), source)[1] if r["model"]})
