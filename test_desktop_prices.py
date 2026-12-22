"""Offline Token Ledger contract tests."""

import http.client
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import desktop_prices as prices


class Prices(unittest.TestCase):
    def test_sidecar_dispatch_validates_keys_and_whitelists_errors(self):
        import io
        import sys
        import tempfile
        import desktop_sidecar

        messages = [
            {"command": "init", "key": "k" * 64},
            {"command": "price_search", "term": "example"},
            {"command": "price_offers", "model": "vendor/a"},
            {"command": "price_search", "term": "example", "key": "do not send"},
            {"command": "price_search", "term": "limited"},
        ]
        output = io.StringIO()
        search_result = {"count": 0, "models": [], "stale": False}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(sys, "argv", ["sidecar", directory]),
            patch.object(
                sys,
                "stdin",
                io.TextIOWrapper(
                    io.BytesIO("".join(json.dumps(row) + "\n" for row in messages).encode("utf-8")),
                    encoding="utf-8",
                ),
            ),
            patch.object(sys, "stdout", output),
            patch.object(
                prices,
                "search",
                side_effect=[search_result, ValueError("price_rate_limited")],
            ) as search,
            patch.object(prices, "offers", return_value={"offers": []}) as offers,
        ):
            desktop_sidecar.main()
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(
            replies[1:],
            [
                {"ok": search_result},
                {"ok": {"offers": []}},
                {"error": "request_failed"},
                {"error": "price_rate_limited"},
            ],
        )
        self.assertEqual(search.call_count, 2)
        self.assertEqual(search.call_args_list[0].args[0], "example")
        self.assertIsNotNone(search.call_args_list[0].args[1])
        self.assertEqual(offers.call_args.args[0], "vendor/a")

    def test_deadline_interrupts_trickling_body(self):
        import time

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(50):
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.03)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with (
                patch.object(prices, "TIMEOUT", 0.2),
                patch.object(
                    prices.http.client,
                    "HTTPSConnection",
                    side_effect=lambda *a, **k: http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=1
                    ),
                ),
            ):
                start = time.monotonic()
                with self.assertRaisesRegex(ValueError, "price_unavailable"):
                    prices.search("test")
                self.assertLess(time.monotonic() - start, 0.6)
        finally:
            server.shutdown()
            server.server_close()

    def test_deadline_includes_slow_connect(self):
        import time

        class Slow:
            sock = None

            def request(self, *args, **kwargs):
                time.sleep(0.35)
                raise OSError

            def close(self):
                pass

        with (
            patch.object(prices, "TIMEOUT", 0.1),
            patch.object(prices.http.client, "HTTPSConnection", return_value=Slow()),
        ):
            start = time.monotonic()
            with self.assertRaisesRegex(ValueError, "price_unavailable"):
                prices.search("test")
            self.assertLess(time.monotonic() - start, 0.3)

    def test_errors_payload_limits_and_offers(self):
        class Handler(BaseHTTPRequestHandler):
            status = 200
            body = b"{}"
            seen = []

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.seen.append((self.path, dict(self.headers)))
                self.send_response(self.status)
                self.end_headers()
                try:
                    self.wfile.write(self.body)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with patch.object(
                prices.http.client,
                "HTTPSConnection",
                side_effect=lambda *a, **k: http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=1
                ),
            ):
                for status, code in [
                    (404, "price_not_found"),
                    (429, "price_rate_limited"),
                    (503, "price_unavailable"),
                    (302, "price_unavailable"),
                ]:
                    Handler.status = status
                    with (
                        self.subTest(status=status),
                        self.assertRaisesRegex(ValueError, code),
                    ):
                        prices.search("test")
                # A catalogued model without a published price is not an outage.
                Handler.status = 503
                Handler.body = b'{"offers": [], "unavailable": 1, "source": "live"}'
                with self.assertRaisesRegex(ValueError, "price_pending"):
                    prices.offers("vendor/new")
                for body in (b"<html>", b"[]", b'{"error": "down"}'):
                    Handler.body = body
                    with (
                        self.subTest(body=body),
                        self.assertRaisesRegex(ValueError, "price_unavailable"),
                    ):
                        prices.offers("vendor/new")
                Handler.status = 200
                Handler.body = b'{"offers": []}'
                with self.assertRaisesRegex(ValueError, "price_pending"):
                    prices.offers("vendor/new")
                Handler.body = b"x" * (prices.MAX_BYTES + 1)
                with self.assertRaisesRegex(ValueError, "price_unavailable"):
                    prices.search("test")
                row = {
                    "provider": "Provider",
                    "name": "Model",
                    "input": 2,
                    "output": 10,
                    "stale": False,
                    "checked_at": "2026-12-22T10:40:51.095Z",
                }
                Handler.body = json.dumps(
                    {
                        "offers": [row]
                        + [
                            {**row, "input": value}
                            for value in [-1, True, "1", float("inf"), None, 10**400]
                        ]
                    }
                ).encode()
                self.assertEqual(prices.offers("vendor/a & b"), {"offers": [row]})
                self.assertEqual(
                    Handler.seen[-1][0], "/api/v1/prices?model=vendor%2Fa+%26+b"
                )
                self.assertEqual(
                    set(k.lower() for k in Handler.seen[-1][1]),
                    {"host", "accept-encoding", "accept"},
                )
                Handler.body = b'{"count": true, "models": [], "stale": false}'
                with self.assertRaisesRegex(ValueError, "price_unavailable"):
                    prices.search("test")
        finally:
            server.shutdown()
            server.server_close()
        with patch.object(
            prices.http.client, "HTTPSConnection", side_effect=OSError("private canary")
        ):
            with self.assertRaisesRegex(ValueError, "price_unavailable"):
                prices.search("test")
        for value in (None, "", "  ", "x" * 101):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "invalid_command"),
            ):
                prices.search(value)
        with self.assertRaisesRegex(ValueError, "invalid_command"):
            prices.offers("x" * 201)

    def test_search_encodes_only_term_and_returns_models(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append((self.path, dict(self.headers)))
                body = json.dumps(
                    {
                        "count": 1,
                        "models": [{"id": "vendor/a", "name": "A"}],
                        "stale": False,
                    }
                ).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with patch.object(
                prices.http.client,
                "HTTPSConnection",
                side_effect=lambda *a, **k: http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=1
                ),
            ):
                self.assertEqual(
                    prices.search("a /?"),
                    {
                        "count": 1,
                        "models": [{"id": "vendor/a", "name": "A"}],
                        "stale": False,
                    },
                )
            self.assertEqual(requests[0][0], "/api/v1/models?search=a+%2F%3F")
            self.assertEqual(
                set(k.lower() for k in requests[0][1]),
                {"host", "accept-encoding", "accept"},
            )
        finally:
            server.shutdown()
            server.server_close()
