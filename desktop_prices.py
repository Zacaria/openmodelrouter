"""Explicit, unauthenticated Token Ledger price lookups."""

import http.client
import json
import math
import ssl
import threading
import time
from urllib.parse import urlencode

HOST = "token-ledger.havesomecode.io"
TIMEOUT = 8
MAX_BYTES = 256 * 1024


def _get(endpoint, query, context):
    # The thread bounds the whole exchange: DNS, TLS and a trickling reply included.
    result = []

    def run():
        try:
            result.append(_download(endpoint, query, context))
        except ValueError as error:
            code = str(error)
            known = code in ("price_not_found", "price_rate_limited", "price_pending")
            result.append(ValueError(code if known else "price_unavailable"))
        except (OSError, http.client.HTTPException, RecursionError):
            pass

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(TIMEOUT)
    outcome = result[0] if result else ValueError("price_unavailable")
    if isinstance(outcome, ValueError):
        raise outcome
    return outcome


def _download(endpoint, query, context):
    deadline = time.monotonic() + TIMEOUT
    connection = http.client.HTTPSConnection(
        HOST, timeout=TIMEOUT, context=context or ssl.create_default_context()
    )
    try:
        connection.request(
            "GET",
            endpoint + "?" + urlencode(query),
            headers={"Accept": "application/json"},
        )
        response = connection.getresponse()
        if response.status == 404:
            raise ValueError("price_not_found")
        if response.status == 429:
            raise ValueError("price_rate_limited")
        if response.status not in (200, 503):
            raise ValueError("price_unavailable")
        body = b""
        while chunk := response.read1(65536):
            body += chunk
            if len(body) > MAX_BYTES or time.monotonic() >= deadline:
                raise ValueError("price_unavailable")
        data = json.loads(body)
        if response.status == 503:
            # Token Ledger also answers 503 for a listed model with no price yet.
            pending = isinstance(data, dict) and data.get("offers") == []
            raise ValueError("price_pending" if pending else "price_unavailable")
        return data
    finally:
        connection.close()


def _input(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("invalid_command")


def _text(value, limit=256):
    return isinstance(value, str) and 0 < len(value) <= limit


def search(term, context=None):
    _input(term, 100)
    data = _get("/api/v1/models", {"search": term}, context)
    if not isinstance(data, dict):
        raise ValueError("price_unavailable")
    count, models, stale = data.get("count"), data.get("models"), data.get("stale")
    if (
        type(count) is not int
        or count < 0
        or not isinstance(models, list)
        or len(models) > 50
        or count < len(models)
        or type(stale) is not bool
    ):
        raise ValueError("price_unavailable")
    if any(
        not isinstance(row, dict)
        or not _text(row.get("id"), 200)
        or not _text(row.get("name"))
        for row in models
    ):
        raise ValueError("price_unavailable")
    return {
        "count": count,
        "models": [{"id": row["id"], "name": row["name"]} for row in models],
        "stale": stale,
    }


def _price(value):
    try:
        return type(value) in (int, float) and value >= 0 and math.isfinite(value)
    except OverflowError:
        return False


def offers(model, context=None):
    _input(model, 200)
    data = _get("/api/v1/prices", {"model": model}, context)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("offers"), list)
        or len(data["offers"]) > 256
    ):
        raise ValueError("price_unavailable")
    result = []
    for row in data["offers"]:
        if not isinstance(row, dict):
            raise ValueError("price_unavailable")
        if any(not _price(row.get(k)) for k in ("input", "output")):
            continue
        if (
            not _text(row.get("provider"))
            or not _text(row.get("name"))
            or not _text(row.get("checked_at"), 64)
            or type(row.get("stale")) is not bool
        ):
            raise ValueError("price_unavailable")
        result.append(
            {
                k: row[k]
                for k in ("provider", "name", "input", "output", "stale", "checked_at")
            }
        )
    if not result:
        raise ValueError("price_pending")
    return {"offers": result}
