"""Receipt export and cost report against a synthetic loopback Langfuse. No real Langfuse, no credentials."""

import http.client
import json
import os
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import omr
import omr_langfuse as lf
from test_transport import serve

MARKER = "PRIVATE-PROMPT-MARKER"
TS = "2026-11-18T07:00:00.500Z"


def receipt(**extra):
    row = {
        "request_id": "11111111-2222-4333-8444-555555555555",
        "session": None,
        "route": "local",
        "model_requested": "m",
        "model_observed": "m",
        "effort_transmitted": "none",
        "effort_acknowledged": None,
        "effort_applied": None,
        "usage": {
            "total_tokens": 2894,
            "prompt_tokens": 2876,
            "completion_tokens": 18,
            "prompt_tokens_details": {"cached_tokens": 2844},
        },
        "decision_ms": 0.01,
        "status": "completed",
        "upstream_status": 200,
        "elapsed_ms": 500.0,
        "ts": TS,
    }
    row.update(extra)
    return row


def attrs(span):
    out = {}
    for a in span["attributes"]:
        value = a["value"]
        out[a["key"]] = value.get(
            "stringValue",
            value.get("intValue", value.get("boolValue", value.get("doubleValue", value.get("arrayValue")))),
        )
    return out


class FakeLangfuse:
    def __init__(self):
        self.spans, self.models, self.observations, self.requests = [], [], [], []
        self.reject = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append((self.path, dict(self.headers)))
                if self.path == "/api/public/otel/v1/traces":
                    if fake.reject:
                        return self.reply(200, {"partialSuccess": {"rejectedSpans": 1, "errorMessage": "bad"}})
                    for rs in body["resourceSpans"]:
                        for ss in rs["scopeSpans"]:
                            fake.spans += ss["spans"]
                    return self.reply(200, {})
                if self.path == "/api/public/models":
                    fake.models.append(
                        {
                            "modelName": body["modelName"],
                            "matchPattern": body["matchPattern"],
                            "prices": body["pricingTiers"][0]["prices"],
                        }
                    )
                    return self.reply(200, {"id": "x"})
                self.reply(404, {})

            def do_GET(self):
                fake.requests.append((self.path, dict(self.headers)))
                if self.path.startswith("/api/public/models"):
                    return self.reply(200, {"data": fake.models, "meta": {"totalPages": 1}})
                if self.path.startswith("/api/public/v2/observations"):
                    return self.reply(200, {"data": fake.observations, "meta": {}})
                self.reply(404, {})

        self.handler = Handler


class UsageDetails(unittest.TestCase):
    def test_chat_cached_tokens_are_priced_once(self):
        self.assertEqual(lf.usage_details(receipt()["usage"]), {"input": 32, "output": 18, "input_cache_read": 2844})

    def test_responses_cached_tokens_are_inside_input(self):
        usage = {
            "input_tokens": 100,
            "output_tokens": 7,
            "total_tokens": 107,
            "input_tokens_details": {"cached_tokens": 60},
        }
        self.assertEqual(lf.usage_details(usage), {"input": 40, "output": 7, "input_cache_read": 60})

    def test_anthropic_cache_tokens_are_outside_input(self):
        usage = {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 40,
        }
        self.assertEqual(
            lf.usage_details(usage), {"input": 10, "output": 5, "input_cache_read": 900, "input_cache_creation": 40}
        )

    def test_no_cache_and_empty(self):
        self.assertEqual(lf.usage_details({"input_tokens": 3, "output_tokens": 4}), {"input": 3, "output": 4})
        self.assertEqual(lf.usage_details({}), {})
        self.assertEqual(lf.usage_details(None), {})

    def test_inconsistent_counts_never_go_negative(self):
        self.assertEqual(
            lf.usage_details(
                {"prompt_tokens": 5, "completion_tokens": 1, "prompt_tokens_details": {"cached_tokens": 9}}
            )["input"],
            0,
        )


class SpanForReceipt(unittest.TestCase):
    def test_generation_carries_model_usage_route_and_timing_only(self):
        span = lf.span_for(receipt(session="aaaaaaaa-0000-4000-8000-000000000001"))
        a = attrs(span)
        self.assertEqual(a["langfuse.observation.type"], "generation")
        self.assertEqual(a["langfuse.observation.model.name"], "m")
        self.assertEqual(
            json.loads(a["langfuse.observation.usage_details"]), {"input": 32, "output": 18, "input_cache_read": 2844}
        )
        self.assertEqual(a["langfuse.environment"], "omr")
        self.assertEqual(a["langfuse.observation.metadata.route"], "local")
        self.assertEqual(a["langfuse.session.id"], "aaaaaaaa-0000-4000-8000-000000000001")
        self.assertEqual(span["traceId"], "11111111222243338444555555555555")
        self.assertEqual(int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"]), 500_000_000)
        self.assertNotIn("langfuse.observation.input", a)
        self.assertNotIn("langfuse.observation.output", a)

    def test_failed_request_is_an_error_observation(self):
        a = attrs(lf.span_for(receipt(status="upstream_error", usage={})))
        self.assertEqual(a["langfuse.observation.level"], "ERROR")

    def test_untrusted_strings_and_unknown_fields_are_not_exported(self):
        row = receipt(
            model_observed=f"{MARKER} injected",
            route="r",
            extra_text=MARKER,
            prompt=MARKER,
            effort_transmitted=MARKER + " x",
            session=MARKER + " y",
        )
        row["usage"]["private"] = MARKER
        text = json.dumps(lf.span_for(row))
        self.assertNotIn(MARKER, text)
        self.assertNotIn("langfuse.observation.model.name", attrs(lf.span_for(row)))

    def test_unrecognized_model_identity_is_not_priced_as_observed(self):
        self.assertNotIn(
            "langfuse.observation.model.name", attrs(lf.span_for(receipt(model_identity_unrecognized=True)))
        )

    def test_rows_without_identity_are_skipped_with_a_reason(self):
        self.assertEqual(lf.skip_reason(receipt(route=None)), "no_route")
        row = receipt()
        del row["ts"]
        self.assertEqual(lf.skip_reason(row), "no_timestamp")
        self.assertIsNone(lf.span_for(row))
        self.assertEqual(lf.skip_reason({"route": "x"}), "malformed")

    def test_unsafe_route_is_malformed_not_a_crash(self):
        for route in ("a b", "x" * 121, "", 7, ["local"], {"k": "v"}, True, "bad\nroute"):
            row = receipt(route=route)
            self.assertEqual(lf.skip_reason(row), "malformed", route)
            self.assertIsNone(lf.span_for(row), route)

    def test_same_receipt_always_gets_the_same_ids(self):
        a, b = lf.span_for(receipt()), lf.span_for(receipt())
        self.assertEqual((a["traceId"], a["spanId"]), (b["traceId"], b["spanId"]))


class Credentials(unittest.TestCase):
    def test_read_from_native_env_file_without_copying(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, ".env")
            path.write_text(
                'HERMES_LANGFUSE_BASE_URL=https://lf.example/\nHERMES_LANGFUSE_PUBLIC_KEY=pk\nHERMES_LANGFUSE_SECRET_KEY="sk"\nOTHER=1\n'
            )
            creds = lf.load_credentials({}, str(path))
        self.assertEqual(creds["base"], "https://lf.example")
        self.assertTrue(creds["auth"].startswith("Basic "))

    def test_missing_settings_name_the_missing_field_not_the_value(self):
        with self.assertRaisesRegex(lf.LangfuseError, "secret"):
            lf.load_credentials(
                {"HERMES_LANGFUSE_BASE_URL": "http://x", "HERMES_LANGFUSE_PUBLIC_KEY": "p"}, "/nonexistent"
            )


class Export(unittest.TestCase):
    def setUp(self):
        self.fake = FakeLangfuse()
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "receipts.jsonl")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, *rows, partial=""):
        with open(self.path, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(row) + "\n" for row in rows)
            f.write(partial)

    def run_export(self, port, **kw):
        return lf.export(self.path, {"base": f"http://127.0.0.1:{port}", "auth": "Basic abc"}, **kw)

    def test_exports_once_and_never_resends(self):
        self.write(
            receipt(),
            receipt(request_id="22222222-2222-4333-8444-555555555555"),
            receipt(route=None),
            {k: v for k, v in receipt(request_id="x3").items() if k != "ts"},
        )
        with serve(self.fake.handler) as port:
            first = self.run_export(port)
            second = self.run_export(port)
        self.assertEqual((first["sent"], first["skipped"]), (2, {"no_route": 1, "no_timestamp": 1}))
        self.assertEqual(second["sent"], 0)
        self.assertEqual(len(self.fake.spans), 2)
        _path, headers = self.fake.requests[0]
        lowered = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(lowered["x-langfuse-ingestion-version"], "4")
        self.assertEqual(lowered["authorization"], "Basic abc")

    def test_unsafe_route_is_counted_and_does_not_block_later_receipts(self):
        self.write(
            receipt(route="has space"),
            receipt(route=["local"]),
            receipt(request_id="55555555-2222-4333-8444-555555555555"),
        )
        with serve(self.fake.handler) as port:
            first = self.run_export(port)
            second = self.run_export(port)
        self.assertEqual((first["sent"], first["skipped"]), (1, {"malformed": 2}))
        self.assertEqual(second["sent"], 0)
        self.assertEqual(len(self.fake.spans), 1)

    def test_new_receipts_after_an_export_are_picked_up_and_partial_line_waits(self):
        self.write(receipt())
        with serve(self.fake.handler) as port:
            self.run_export(port)
            self.write(receipt(request_id="33333333-2222-4333-8444-555555555555"), partial='{"request_id": "44')
            summary = self.run_export(port)
            self.assertEqual(summary["sent"], 1)
            with open(self.path, "a") as f:
                f.write(
                    f'444444-2222-4333-8444-555555555555", "route": "local", "ts": "{TS}", "status": "completed"}}\n'
                )
            self.assertEqual(self.run_export(port)["sent"], 1)
        self.assertEqual(len(self.fake.spans), 3)

    def test_rejected_span_fails_and_is_retried_not_lost(self):
        self.write(receipt())
        self.fake.reject = True
        with serve(self.fake.handler) as port:
            with self.assertRaises(lf.LangfuseError):
                self.run_export(port)
            self.fake.reject = False
            self.assertEqual(self.run_export(port)["sent"], 1)

    def test_dry_run_sends_nothing_and_keeps_offset(self):
        self.write(receipt())
        with serve(self.fake.handler) as port:
            self.assertEqual(self.run_export(port, dry_run=True)["sent"], 1)
            self.assertEqual(self.fake.spans, [])
            self.assertEqual(self.run_export(port)["sent"], 1)

    def test_marker_in_receipt_file_never_reaches_langfuse(self):
        self.write(receipt(prompt=MARKER, messages=[{"content": MARKER}]))
        with serve(self.fake.handler) as port:
            self.run_export(port)
        self.assertNotIn(MARKER, json.dumps(self.fake.spans))


class Prices(unittest.TestCase):
    def test_declares_only_what_langfuse_cannot_resolve(self):
        fake = FakeLangfuse()
        fake.models.append(
            {
                "modelName": "gpt-5.6-terra",
                "matchPattern": "(?i)^(gpt-5.6-terra)$",
                "prices": {"input": {"price": 2e-06}},
            }
        )
        wanted = [
            {"modelName": "gpt-5.6-terra", "prices": {"input": 1}},
            {"modelName": "local:8k", "prices": {"input": 0, "output": 0}},
        ]
        with serve(fake.handler) as port:
            creds = {"base": f"http://127.0.0.1:{port}", "auth": "Basic abc"}
            first = lf.ensure_prices(creds, wanted, ["local:8k", "unknown-model"])
            second = lf.ensure_prices(creds, wanted)
        self.assertEqual(first["created"], ["local:8k"])
        self.assertEqual(first["unpriced_route_models"], ["unknown-model"])
        self.assertEqual(second["created"], [])
        self.assertEqual(fake.models[-1]["prices"], {"input": 0, "output": 0})
        self.assertEqual(fake.models[-1]["matchPattern"], "(?i)^(local:8k)$")

    def test_shipped_price_file_declares_the_local_route_model_at_zero(self):
        data = json.loads(Path(__file__).with_name("langfuse-prices.json").read_text())
        local = {m["modelName"]: m["prices"] for m in data["models"]}
        self.assertEqual(set(local["omr-hermes-qwen3-4b:ctx8192"].values()), {0})


class Report(unittest.TestCase):
    def test_real_cost_next_to_the_same_tokens_at_the_baseline_price(self):
        fake = FakeLangfuse()
        fake.models.append(
            {
                "modelName": "base",
                "matchPattern": "(?i)^(base)$",
                "prices": {"input": {"price": 1e-06}, "output": {"price": 1e-05}, "input_cache_read": {"price": 1e-07}},
            }
        )
        usage = {"input": 100, "output": 10, "input_cache_read": 1000}
        fake.observations = [
            {
                "id": "a",
                "startTime": "2026-11-18T07:00:00.000Z",
                "model": "cheap",
                "usageDetails": dict(usage, total=1110),
                "totalCost": 0.0002,
            },
            {
                "id": "a",
                "startTime": "2026-11-18T07:00:00.000Z",
                "model": "cheap",
                "usageDetails": dict(usage, total=1110),
                "totalCost": 0.0002,
            },  # re-sent span
            {
                "id": "b",
                "startTime": "2026-11-18T08:00:00.000Z",
                "model": "local",
                "usageDetails": usage,
                "totalCost": 0,
            },
            {
                "id": "c",
                "startTime": "2026-11-19T01:00:00.000Z",
                "model": None,
                "usageDetails": {"input": 5},
                "totalCost": None,
            },
        ]
        with serve(fake.handler) as port:
            result = lf.report(
                {"base": f"http://127.0.0.1:{port}", "auth": "x"},
                "2026-11-18T00:00:00Z",
                "2026-11-20T00:00:00Z",
                "base",
            )
        day = result["periods"]["2026-11-18"]
        self.assertEqual((day["calls"], day["tokens"]), (2, 2220))
        self.assertAlmostEqual(day["real_usd"], 0.0002)
        self.assertAlmostEqual(day["baseline_usd"], 2 * (100 * 1e-06 + 10 * 1e-05 + 1000 * 1e-07))
        self.assertEqual(result["periods"]["2026-11-19"]["unpriced_calls"], 1)
        text = lf.format_report(result)
        self.assertIn("estimation", text)
        self.assertIn("2026-11-19", text)

    def test_unknown_baseline_is_refused_not_guessed(self):
        fake = FakeLangfuse()
        with serve(fake.handler) as port:  # noqa: SIM117 - Keep setup and assertion scopes distinct.
            with self.assertRaisesRegex(lf.LangfuseError, "baseline"):
                lf.report({"base": f"http://127.0.0.1:{port}", "auth": "x"}, "a", "b", "nothing")


class GatewayReceiptTimestamp(unittest.TestCase):
    def test_real_gateway_receipt_has_utc_ts_and_exports(self):
        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps(
                    {
                        "model": "actual",
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 9,
                            "completion_tokens": 2,
                            "total_tokens": 11,
                            "prompt_tokens_details": {"cached_tokens": 4},
                        },
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as d, serve(Upstream) as upstream:
            path = Path(d, "r.jsonl")
            config = {
                "routes": {"local": {"url": f"http://127.0.0.1:{upstream}/v1", "model": "actual", "protocol": "chat"}},
                "default_route": "local",
                "receipts": str(path),
            }
            before = time.time()
            with serve(omr.handler(config)) as gateway:
                c = http.client.HTTPConnection("127.0.0.1", gateway, timeout=3)
                c.request(
                    "POST",
                    "/v1/chat/completions",
                    json.dumps({"model": "open-model-router", "messages": [{"role": "user", "content": MARKER}]}),
                    {"Content-Type": "application/json"},
                )
                c.getresponse().read()
                c.close()
                for _ in range(100):
                    if path.exists() and path.stat().st_size:
                        break
                    time.sleep(0.02)
            row = json.loads(path.read_text())
            self.assertNotIn(MARKER, path.read_text())
            ts = lf._timestamp(row["ts"])
            self.assertIsNotNone(ts)
            self.assertTrue(before - 1 <= ts.timestamp() <= time.time() + 1)
            fake = FakeLangfuse()
            with serve(fake.handler) as port:
                lf.export(str(path), {"base": f"http://127.0.0.1:{port}", "auth": "x"})
            a = attrs(fake.spans[0])
            self.assertEqual(
                json.loads(a["langfuse.observation.usage_details"]), {"input": 5, "output": 2, "input_cache_read": 4}
            )
            self.assertNotIn(MARKER, json.dumps(fake.spans))


if __name__ == "__main__":
    unittest.main()
