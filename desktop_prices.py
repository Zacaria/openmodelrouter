"""Unauthenticated Token Ledger lookups and the desktop price cache."""

import http.client
import ipaddress
import json
import math
import re
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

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
        raise ValueError("price_unavailable")  # noqa: TRY004 - malformed prices use the ValueError contract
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


def match(upstream, lookup):
    """Find one exact catalogue identity, retrying an Anthropic date suffix."""
    term = upstream.removeprefix("models/")
    if not term or len(term) > 100:
        return None
    candidates = [term]
    undated = re.sub(r"-\d{8}$", "", term)
    if undated != term:
        candidates.append(undated)
    normalize = lambda value: value.lower().replace(".", "-")
    for candidate in candidates:
        matches = [
            row["id"]
            for row in lookup(candidate)["models"]
            if normalize(row["id"] if "/" in candidate else row["id"].partition("/")[2])
            == normalize(candidate)
        ]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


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
            raise ValueError("price_unavailable")  # noqa: TRY004 - malformed offers use the ValueError contract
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


def local(connection):
    if connection.get("subscription"):
        return False
    host = (urlsplit(connection["url"]).hostname or "").lower().rstrip(".")
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        # Names that only resolve on a private network, single labels included.
        return "." not in host or host.endswith(
            (".localhost", ".local", ".lan", ".home.arpa", ".internal", ".ts.net")
        )


class PriceCache:
    """One background scheduler; all mutable state uses the runtime lock."""

    def __init__(
        self,
        runtime,
        clock=time.time,
        debounce=3,
        day=86400,
        monotonic=time.monotonic,
        tick=1,
        pause=5,
    ):
        self.runtime = runtime
        self.clock, self.debounce, self.day = clock, debounce, day
        self.monotonic, self.tick = monotonic, tick
        # Token Ledger shares 16 price reads a minute between all its users.
        self.pause = pause
        self.halt = threading.Event()
        self.path = Path(runtime.directory) / "token-ledger-prices.json"
        self.entries = {}
        self.refreshed_at = None
        self.refreshing = False
        self.error = None
        self.event = threading.Event()
        self.stopped = False
        self.retry_at = 0
        self.forced_at = None
        self.thread = None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            entries = data["entries"]
            if not isinstance(entries, dict):
                raise ValueError()  # noqa: TRY004 - invalid cache data follows the ValueError recovery path
            for key, entry in entries.items():
                if (
                    not isinstance(key, str)
                    or not key
                    or not isinstance(entry, dict)
                    or set(entry)
                    != {
                        "status",
                        "id",
                        "provider",
                        "input",
                        "output",
                        "checked_at",
                        "stale",
                        "fetched_at",
                    }
                    or entry["status"] not in ("ok", "pending", "not_found")
                    or type(entry["stale"]) is not bool
                    or type(entry["fetched_at"]) not in (int, float)
                    or not math.isfinite(entry["fetched_at"])
                    or any(
                        entry[k] is not None and not _text(entry[k])
                        for k in ("id", "provider", "checked_at")
                    )
                    or any(
                        entry[k] is not None and not _price(entry[k])
                        for k in ("input", "output")
                    )
                    or ((entry["input"] is None) != (entry["output"] is None))
                    or (entry["status"] == "ok") != (entry["input"] is not None)
                ):
                    raise ValueError()
            timestamp = data.get("refreshed_at")
            if timestamp is not None and (
                type(timestamp) not in (int, float) or not math.isfinite(timestamp)
            ):
                raise ValueError()
            self.entries, self.refreshed_at = entries, timestamp
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            pass

    def wanted(self):
        return {
            m["upstream"]
            for c in self.runtime.config["connections"]
            if not local(c)
            for m in c["models"]
            if m["upstream"]
        }

    def overlay(self, connection, model):
        entry = self.entries.get(model["upstream"])
        if (
            not local(connection)
            and model["input_price"] is None
            and model["output_price"] is None
            and entry
            and entry["input"] is not None
        ):
            return {
                **model,
                "input_price": entry["input"],
                "output_price": entry["output"],
            }
        return model

    def snapshot(self):
        models = {}
        for c in self.runtime.config["connections"]:
            for model in c["models"]:
                entry = self.entries.get(model["upstream"]) if not local(c) else None
                models[model["id"]] = {
                    "status": "local"
                    if local(c)
                    else entry["status"]
                    if entry
                    else "unknown",
                    "input": entry["input"] if entry else None,
                    "output": entry["output"] if entry else None,
                    "provider": entry["provider"] if entry else None,
                    "checked_at": entry["checked_at"] if entry else None,
                    "stale": entry["stale"] if entry else False,
                }
        return {
            "models": models,
            "refreshing": self.refreshing,
            "refreshed_at": self.refreshed_at,
            "error": self.error,
        }

    def persist(self):
        from desktop_engine import atomic_json_bytes

        self.entries = {k: v for k, v in self.entries.items() if k in self.wanted()}
        data = {"entries": self.entries, "refreshed_at": self.refreshed_at}
        atomic_json_bytes(self.path, json.dumps(data, allow_nan=False).encode())

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped = True
        self.halt.set()
        self.event.set()

    def notify(self):
        self.event.set()

    def force(self):
        with self.runtime.lock:
            self.forced_at = self.clock()
            self.retry_at = 0
            self.refreshing = True
        self.event.set()
        return True

    def due(self, wanted, now):
        # Entries read since the button was pressed are kept, so a round stopped by a
        # rate limit resumes with the remaining models.
        forced = self.forced_at if (self.forced_at or 0) <= now else None
        return [
            key
            for key in sorted(wanted)
            if key not in self.entries
            or self.entries[key]["fetched_at"] > now
            or now - self.entries[key]["fetched_at"] >= self.day
            or (forced is not None and self.entries[key]["fetched_at"] < forced)
        ]

    def run(self):
        previous = None
        changed = self.monotonic()
        while not self.stopped:
            with self.runtime.lock:
                wanted = self.wanted()
                now = self.clock()
                if wanted != previous:
                    previous, changed = wanted, self.monotonic()
                    self.retry_at = 0
                stable = self.monotonic() - changed >= self.debounce
                due = self.due(wanted, now)
                ready = stable and now >= self.retry_at and bool(due)
                if ready:
                    self.refreshing = True
                    # A press during the round sets this back to 0.
                    self.retry_at = None
                elif stable:
                    self.refreshing = False
                    if not due:
                        self.error = None
            if ready:
                error = self.round(due)
                with self.runtime.lock:
                    self.error = error
                    pressed = self.retry_at == 0
                    self.refreshing = pressed
                    if not pressed:
                        delay = {"price_rate_limited": 60, "price_unavailable": 900}
                        self.retry_at = self.clock() + delay[error] if error else 0
            self.event.wait(self.tick if stable else min(0.2, self.tick))
            self.event.clear()

    def round(self, wanted):
        error = None
        for index, upstream in enumerate(wanted):
            if index and self.halt.wait(self.pause):
                break
            if self.stopped:
                break
            with self.runtime.lock:
                if upstream not in self.wanted():
                    continue
                old = self.entries.get(upstream)
            now = self.clock()
            entry = {
                "status": "not_found",
                "id": None,
                "provider": None,
                "input": None,
                "output": None,
                "checked_at": None,
                "stale": False,
                "fetched_at": now,
            }
            try:
                ledger_id = match(
                    upstream, lambda term: search(term, self.runtime.tls_context)
                )
                if ledger_id:
                    entry["id"] = ledger_id
                    offer = offers(ledger_id, self.runtime.tls_context)["offers"][0]
                    entry.update(
                        {
                            k: offer[k]
                            for k in (
                                "provider",
                                "input",
                                "output",
                                "checked_at",
                                "stale",
                            )
                        }
                    )
                    entry["status"] = "ok"
            except ValueError as exc:
                code = str(exc)
                if code in ("price_unavailable", "price_rate_limited"):
                    error = code
                    break
                entry["status"] = "pending" if code == "price_pending" else "not_found"
            if entry["status"] != "ok" and old and old["input"] is not None:
                entry.update(
                    {
                        k: old[k]
                        for k in ("id", "provider", "input", "output", "checked_at")
                    }
                )
                entry.update(status="ok", stale=True)
            with self.runtime.lock:
                if upstream in self.wanted() and not self.stopped:
                    self.entries[upstream] = entry
        with self.runtime.lock:
            if not error and not self.stopped:
                self.refreshed_at = self.clock()
            try:
                self.persist()
            except OSError:
                pass
        return error
