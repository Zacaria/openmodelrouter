"""Offline harness contracts, never native Windows/GUI evidence."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path


class IsolationTest(unittest.TestCase):
    def test_only_hosted_windows_with_fresh_known_folders_is_accepted(self):
        spec = importlib.util.find_spec("ci.windows_replay")
        self.assertIsNotNone(spec, "missing Windows application replay")
        from ci.windows_replay import validate_host

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                "GITHUB_ACTIONS": "true",
                "RUNNER_ENVIRONMENT": "github-hosted",
                "RUNNER_OS": "Windows",
                "CI": "true",
                "RUNNER_TEMP": tmp,
            }
            folders = [
                root / "roaming" / "io.havesomecode.omr",
                root / "local" / "io.havesomecode.omr",
            ]
            validate_host(env, "Windows", folders, [])
            for key in env:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate_host(dict(env, **{key: ""}), "Windows", folders, [])
            with self.assertRaises(ValueError):
                validate_host(env, "Linux", folders, [])
            with self.assertRaises(ValueError):
                validate_host(env, "Windows", folders, [{"name": "omr-engine.exe"}])
            folders[0].mkdir(parents=True)
            with self.assertRaises(ValueError):
                validate_host(env, "Windows", folders, [])


class InstalledBytesTest(unittest.TestCase):
    def test_large_public_tokenizer_is_hash_verified_not_skipped_or_scanned_as_receipts(
        self,
    ):
        import hashlib
        from unittest.mock import patch
        from ci import windows_replay as replay

        self.assertTrue(hasattr(replay, "PUBLIC_MODEL_FILES"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "io.havesomecode.omr"
            models = root / "models" / replay.PUBLIC_CHECKPOINT
            models.mkdir(parents=True)
            (root / "config.json").write_text("{}")
            (root / "exports").mkdir()
            (root / "exports/omr-receipts-fixture.json").write_text("[]")
            file = models / "tokenizer.json"
            file.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            expected = hashlib.sha256(file.read_bytes()).hexdigest()
            with patch.object(
                replay, "PUBLIC_MODEL_FILES", {"tokenizer.json": expected}
            ):
                rows = replay.inspect_state([root])
                self.assertEqual(
                    next(row for row in rows if row["name"].endswith("tokenizer.json"))[
                        "kind"
                    ],
                    "verified-public-checkpoint",
                )
                with patch.object(
                    replay,
                    "PUBLIC_MODEL_FILES",
                    {"tokenizer.json": expected, "model_int8.onnx": "0" * 64},
                ):
                    with self.assertRaises(ValueError):
                        replay.inspect_state([root])
                unexpected = models / "receipts.jsonl"
                unexpected.write_text("SYNTHETIC-REQUEST-CANARY")
                with self.assertRaises(ValueError):
                    replay.inspect_state([root])
                unexpected.unlink()
                file.write_text("SYNTHETIC-REQUEST-CANARY")
                with self.assertRaises(ValueError):
                    replay.inspect_state([root])

    def test_installed_app_and_sidecar_are_manifest_bytes_not_arbitrary_paths(self):
        from ci import windows_replay as replay

        self.assertTrue(
            hasattr(replay, "verify_installed"), "missing installed-byte verification"
        )
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app, engine = root / "omr-desktop.exe", root / "omr-engine.exe"
            app.write_bytes(b"app-fixture")
            engine.write_bytes(b"engine-fixture")
            row = {
                "app_path": app.name,
                "app_sha256": hashlib.sha256(app.read_bytes()).hexdigest(),
                "path": engine.name,
                "sha256": hashlib.sha256(engine.read_bytes()).hexdigest(),
            }
            self.assertEqual(replay.verify_installed(root, row), (app, engine))
            for path in (
                "../elsewhere.exe",
                "/tmp/elsewhere.exe",
                "C:\\other.exe",
                "nested/../omr-desktop.exe",
            ):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    replay.verify_installed(root, dict(row, app_path=path))
            engine.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                replay.verify_installed(root, row)

    def test_only_target_metadata_is_scanned_and_transcripts_refused(self):
        from ci import windows_replay as replay

        self.assertTrue(
            hasattr(replay, "inspect_state"), "missing scoped state inspection"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "io.havesomecode.omr"
            root.mkdir()
            (root / "config.json").write_text('{"connections": []}')
            (root / "exports").mkdir()
            (root / "exports" / "omr-receipts-123.json").write_text("[]")
            rows = replay.inspect_state([root])
            self.assertEqual(
                {r["name"] for r in rows},
                {"config.json", "exports/omr-receipts-123.json"},
            )
            (root / "receipts.jsonl").write_text("SYNTHETIC-REQUEST-CANARY")
            with self.assertRaises(ValueError):
                replay.inspect_state([root])
            with self.assertRaises(ValueError):
                replay.inspect_state([Path(tmp)])


class WebDriverProtocolTest(unittest.TestCase):
    def test_attach_and_dom_use_w3c_actions_and_read_only_ipc(self):
        self.assertIsNotNone(
            importlib.util.find_spec("ci.windows_webdriver"),
            "missing real WebView2 driver adapter",
        )
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from ci.windows_webdriver import WebView

        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                calls.append((self.path, None))
                enabled = sum(path.endswith("/enabled") for path, _ in calls) > 1
                encoded = json.dumps({"value": enabled}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, body))
                if self.path == "/session":
                    value = {"sessionId": "fixture-session"}
                elif self.path.endswith("/element"):
                    value = {"element-6066-11e4-a52e-4f735466cecf": "fixture-element"}
                elif self.path.endswith("/execute/async"):
                    value = {"ok": {"connections": []}}
                else:
                    value = None
                encoded = json.dumps({"value": value}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            view = WebView(server.server_port, 9222)
            view.button("Fournisseurs")
            self.assertGreaterEqual(
                sum(path.endswith("/enabled") for path, _ in calls), 2
            )
            view.fill("Nom de la connexion", "API synthétique locale")
            view.select("Qualité déclarée", "3")
            self.assertEqual(view.read("snapshot"), {"connections": []})
            for command in ("save_config", "quit", "shutdown", "secrets"):
                with self.subTest(command=command), self.assertRaises(ValueError):
                    view.read(command)
            caps = calls[0][1]["capabilities"]["alwaysMatch"]
            self.assertEqual(caps["browserName"], "webview2")
            self.assertEqual(
                caps["ms:edgeOptions"]["debuggerAddress"], "127.0.0.1:9222"
            )
            self.assertTrue(any(path.endswith("/value") and b["text"] == "\ue009a\ue003" for path, b in calls))
            self.assertTrue(
                any(
                    path.endswith("/value") and b["text"] == "API synthétique locale"
                    for path, b in calls
                )
            )
            scripts = [b["script"] for path, b in calls if "/execute/" in path]
            self.assertEqual(len(scripts), 1)
            self.assertNotIn("save_config", scripts[0])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


class RoutingReplayTest(unittest.TestCase):
    def test_three_profiles_and_direct_against_real_source_gateway(self):
        from ci import windows_replay as replay

        self.assertTrue(
            hasattr(replay, "exercise_routes"), "missing real gateway routing replay"
        )
        import copy
        import threading
        from http.server import ThreadingHTTPServer

        import omr
        from ci.windows_synthetic_backend import SyntheticBackend
        from desktop_engine import Runtime, decider_identity, default_config
        from test_desktop import connection

        backend = SyntheticBackend()
        backend.start()
        self.addCleanup(backend.close)
        with tempfile.TemporaryDirectory() as tmp:
            key = "test-only-ephemeral-key-" + "x" * 48
            runtime = Runtime(Path(tmp), key)
            config = default_config()
            c = connection()
            c["url"] = backend.url + "/v1"
            c["models"].append(
                copy.deepcopy(connection("synthetic-large", 3, 10)["models"][0])
            )
            config["connections"] = [c]
            config["baseline"] = c["models"][1]["id"]
            config["decider"] = {
                "connection": c["id"],
                "model": "synthetic-decider",
                "consent": True,
            }
            runtime.save_config(config, 0, decider_identity(config))
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                omr.handler(
                    {
                        "routes": {
                            "unused": {
                                "url": "http://127.0.0.1:1/v1",
                                "model": "unused",
                                "protocol": "chat",
                            }
                        },
                        "default_route": "unused",
                        "decision": {"type": "fixed"},
                    },
                    desktop=runtime,
                ),
            )
            runtime.port = server.server_port
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            class SourceGatewayReadFixture:
                def read(self, command):
                    if command == "snapshot":
                        return runtime.snapshot()
                    return {
                        "endpoint": f"http://127.0.0.1:{server.server_port}/v1",
                        "key": key,
                    }

            try:
                result = replay.exercise_routes(SourceGatewayReadFixture(), backend)
                self.assertEqual(
                    result["routes"],
                    [
                        "economy-simple",
                        "economy-complex",
                        "balanced",
                        "quality",
                        "direct-stream",
                    ],
                )
                self.assertEqual(result["decisions"], 4)
                self.assertEqual(len(runtime.rows), 5)
                self.assertNotIn(key, str(result))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(2)


class DomJourneyTest(unittest.TestCase):
    def test_autosave_requires_new_revision_values_and_saved_indicator(self):
        from unittest.mock import Mock, patch
        from ci import windows_replay as replay

        view = Mock()
        view.read.side_effect = [
            {"revision": 4, "config": {"enabled": True}},
            {"revision": 5, "config": {"enabled": False}},
            {"revision": 5, "config": {"enabled": True}},
            {"revision": 5, "config": {"enabled": True}},
        ]
        view.text.side_effect = [
            "Réglages enregistrés",
            "Réglages enregistrés",
            "Enregistrement…",
            "Réglages enregistrés",
        ]
        from ci import windows_webdriver
        with patch.object(windows_webdriver.time, "sleep"):
            replay.save(view, "decider", 4, lambda config: config["enabled"])
        self.assertEqual(view.read.call_count, 4)
        view.button.assert_not_called()

    def test_configuration_is_only_dom_actions_and_ipc_reads(self):
        from ci import windows_replay as replay

        self.assertTrue(hasattr(replay, "configure"), "missing configuration journey")

        class TraceView:
            def __init__(self):
                self.actions = []
                self.revision = 0
                self.large_added = False

            def page(self, label):
                self.actions.append(("page", label))

            def open_details(self, label, scope=""):
                self.actions.append(("open_details", label))

            def button(self, label):
                self.actions.append(("button", label))
                if label == "Appliquer les réglages":
                    self.revision += 1

            def fill(self, label, value, scope=""):
                self.actions.append(("fill", label, value))

            def click(self, selector):
                self.actions.append(("click", selector))
                if "catalogue-option" in selector:
                    self.large_added = True

            def select(self, label, value, scope="", option=None):
                self.actions.append(("select", label, value))

            def switch(self, label, scope=""):
                self.actions.append(("switch", label))

            def read(self, command):
                self.actions.append(("read", command))
                self.revision += 1
                return {
                    "revision": self.revision,
                    "port": 12345,
                    "config": {
                        "baseline": "large",
                        "decider": {"model": "synthetic-decider", "connection": "fixture-connection", "consent": True},
                        "connections": [
                            {
                                "id": "fixture-connection",
                                "name": "API synthétique locale",
                                "url": "http://127.0.0.1:23456/v1",
                                "transport": "pi-ai",
                                "models": [
                                    {
                                        "id": "small", "upstream": "synthetic-small", "quality": 1,
                                        "tools": True, "protocols": ["chat"], "input_price": 1, "output_price": 2,
                                    },
                                ] + ([{
                                    "id": "large", "upstream": "synthetic-large", "quality": 3,
                                    "enabled": True, "input_price": 10, "output_price": 20,
                                }] if self.large_added else []),
                            }
                        ]
                    },
                }

            def expect_text(self, value):
                pass

            def text(self):
                return "Réglages enregistrés"

        class Backend:
            url = "http://127.0.0.1:23456"
            models = ()

        view = TraceView()
        replay.configure(view, Backend())
        self.assertLess(view.actions.index(("button", "Passer la visite")), view.actions.index(("page", "État")))
        self.assertLess(view.actions.index(("page", "État")), view.actions.index(("button", "Configurer OMR")))
        self.assertIn(("open_details", "synthetic-small"), view.actions)
        self.assertIn(("open_details", "synthetic-large"), view.actions)
        self.assertIn(("select", "Qualité déclarée du répondant", "1"), view.actions)
        self.assertTrue(
            all(a == ("read", "snapshot") for a in view.actions if a[0] == "read")
        )
        self.assertIn(
            ("fill", "URL API du parcours guidé", Backend.url + "/v1"),
            view.actions,
        )
        self.assertIn(
            ("select", "Connexion du décideur", "fixture-connection"), view.actions
        )
        self.assertIn(("select", "Modèle de référence", "large"), view.actions)
        self.assertIn(("switch", "J’autorise l’envoi"), view.actions)
        self.assertFalse(
            any("autostart" in str(a) or "save_config" in str(a) for a in view.actions)
        )


class LifecycleTest(unittest.TestCase):
    def test_observed_notification_chevron_requires_full_identity_not_an_id_fallback(
        self,
    ):
        source = Path("ci/windows_native.ps1").read_text()
        self.assertIn("Named 'Notification Chevron' $notificationArea", source)
        for check in (
            "$nativeChevron.Current.ClassName -cne 'Button'",
            "$nativeChevron.Current.AutomationId -cne '1502'",
            "$nativeChevron.Current.ProcessId -ne $tray.Current.ProcessId",
            "$nativeChevron.Current.ControlType.ProgrammaticName -cne 'ControlType.Button'",
        ):
            self.assertIn(check, source)

    def test_secondary_state_failure_preserves_close_failure(self):
        from unittest.mock import Mock

        from ci import windows_replay as replay

        view = Mock()
        view.read.return_value = {
            "endpoint": "http://127.0.0.1:12345/v1",
            "key": "fixture",
        }
        native = Mock(
            side_effect=[
                {"alive": True, "visible": True, "identity": {"handle": 42}},
                replay.ReplayError("native_close_failed"),
                OSError("secretcanary"),
            ]
        )
        report: dict = {"passes": []}
        with self.assertRaisesRegex(replay.ReplayError, "native_close_failed"):
            replay.lifecycle(view, native, report)
        self.assertEqual(report["lifecycle"]["failure_state_error"], "OSError")
        self.assertNotIn("secretcanary", str(report))

    def test_native_timeout_invalid_json_and_tray_failure_are_not_passes(self):
        import json
        from unittest.mock import Mock, patch

        from ci import windows_replay as replay

        cases = [
            (
                replay.subprocess.TimeoutExpired("secretcanary", 30),
                "native_action_timeout",
            ),
            (
                replay.subprocess.CompletedProcess([], 0, "secretcanary", ""),
                "native_report_missing",
            ),
            (
                replay.subprocess.CompletedProcess(
                    [],
                    1,
                    json.dumps(
                        {
                            "error": "exact_omr_tray_icon_not_exposed",
                            "diagnostics": {
                                "stage": "find-exact-icon",
                                "chevron_attempted": True,
                            },
                        }
                    ),
                    "secretcanary",
                ),
                "exact_omr_tray_icon_not_exposed",
            ),
        ]
        for result, code in cases:
            with self.subTest(code=code):
                report = {}
                runner = Mock()
                if isinstance(result, Exception):
                    runner.side_effect = result
                else:
                    runner.return_value = result
                with (
                    patch.object(replay.subprocess, "run", runner),
                    self.assertRaisesRegex(replay.ReplayError, code),
                ):
                    replay.native_action(Path("unused"), "Reopen", 42, report=report)
                self.assertNotIn("secretcanary", str(report))
                self.assertIn("Reopen", report["native"])

    def test_close_failure_keeps_before_and_failure_state_without_masking_error(self):
        from unittest.mock import Mock

        from ci import windows_replay as replay

        view = Mock()
        view.read.return_value = {
            "endpoint": "http://127.0.0.1:12345/v1",
            "key": "fixture",
        }
        state = {
            "alive": True,
            "visible": True,
            "processes": [{"pid": 42}],
            "identity": {"handle": 42},
        }
        calls = []

        def native(action):
            calls.append(action)
            if action == "Close":
                raise replay.ReplayError("native_close_failed")
            return state.copy()

        report: dict = {"passes": []}
        with self.assertRaisesRegex(replay.ReplayError, "native_close_failed"):
            replay.lifecycle(view, native, report)
        self.assertEqual(report["phase"], "native-close")
        self.assertEqual(report["passes"], [])
        self.assertEqual(report["lifecycle"]["before_close"], state)
        self.assertEqual(report["lifecycle"]["failure_state"], state)
        self.assertEqual(calls, ["State", "Close", "State"])

    def test_native_failure_records_fixed_gesture_diagnostics_not_stderr(self):
        import json
        from unittest.mock import patch

        from ci import windows_replay as replay

        report = {}
        diagnostics = {"stage": "post-wm-close", "window_handle": 42, "win32_error": 5}
        completed = replay.subprocess.CompletedProcess(
            [],
            1,
            json.dumps(
                {
                    "error": "native_close_failed",
                    "diagnostics": diagnostics,
                }
            ),
            "secretcanary",
        )
        with (
            patch.object(replay.subprocess, "run", return_value=completed),
            self.assertRaisesRegex(replay.ReplayError, "native_close_failed"),
        ):
            replay.native_action(Path("unused"), "Close", 42, report=report)
        self.assertEqual(report["native"]["Close"]["diagnostics"], diagnostics)
        self.assertNotIn("secretcanary", str(report))

    def test_native_close_tray_reopen_and_explicit_quit_are_separate(self):
        from ci import windows_replay as replay

        self.assertTrue(hasattr(replay, "lifecycle"), "missing native lifecycle replay")
        from unittest.mock import patch

        events = []
        state = {
            "alive": True,
            "visible": True,
            "processes": [{"pid": 42, "name": "omr-engine.exe"}],
            "identity": {"handle": 42},
        }

        exit_polls = []

        def native(action):
            events.append(action)
            if action == "Close":
                state["visible"] = False
            if action == "Reopen":
                state["visible"] = True
            if action == "ExitState":
                exit_polls.append(action)
                # Window may be destroyed before process exit; no identity here.
                return {"alive": len(exit_polls) == 1, "processes": []}
            return state

        class View:
            def read(self, command):
                return {
                    "endpoint": "http://127.0.0.1:12345/v1",
                    "key": "ephemeral-fixture-key",
                }

            def expect_text(self, value):
                events.append(value)

            def button(self, label):
                events.append(label)
                if label == "Arrêter le moteur et quitter":
                    state.update(alive=False, processes=[])

        report = {"passes": []}
        with (
            patch.object(replay, "gateway", return_value=b"{}"),
            patch.object(replay, "port_closed", return_value=True),
        ):
            replay.lifecycle(View(), native, report)
        self.assertEqual(
            report["passes"], ["native-close", "tray-reopen", "explicit-quit"]
        )
        self.assertLess(events.index("Close"), events.index("Reopen"))
        self.assertLess(
            events.index("Reopen"), events.index("Arrêter le moteur et quitter")
        )
        self.assertLess(
            events.index("Arrêter le moteur et quitter"), events.index("ExitState")
        )
        self.assertEqual(len(exit_polls), 2)
        self.assertNotIn("ephemeral-fixture-key", str(report))

    def test_failure_to_reopen_is_not_passed_or_replaced_by_ipc(self):
        from ci import windows_replay as replay

        self.assertTrue(hasattr(replay, "lifecycle"), "missing native lifecycle replay")
        from unittest.mock import patch

        def native(action):
            if action == "Reopen":
                raise RuntimeError("exact_omr_tray_icon_not_exposed")
            return {"alive": True, "visible": False, "identity": {"handle": 42}}

        class View:
            def read(self, command):
                return {"endpoint": "http://127.0.0.1:12345/v1", "key": "fixture"}

        report = {"passes": []}
        with (
            patch.object(replay, "gateway", return_value=b"{}"),
            self.assertRaisesRegex(RuntimeError, "exact_omr_tray_icon_not_exposed"),
        ):
            replay.lifecycle(View(), native, report)
        self.assertEqual(report["passes"], ["native-close"])
        self.assertEqual(report["phase"], "tray-reopen")


class WindowIdentityTest(unittest.TestCase):
    def test_native_adapter_receives_the_exact_pinned_identity(self):
        import json
        from unittest.mock import patch

        from ci import windows_replay as replay

        identity = {
            "handle": 131798,
            "pid": 42,
            "thread": 7,
            "process_start": 1234,
            "path": "C:\\owned\\omr-desktop.exe",
            "marker": "OMR.Replay.fixture",
        }
        with patch.object(
            replay.subprocess,
            "run",
            return_value=replay.subprocess.CompletedProcess(
                [], 0, '{"alive": true}', ""
            ),
        ) as run:
            replay.native_action(Path("unused"), "State", 42, window_identity=identity)
        args = run.call_args.args[0]
        self.assertEqual(json.loads(args[args.index("-WindowIdentity") + 1]), identity)

    def test_different_or_missing_window_cannot_pass_hidden_assertion(self):
        from unittest.mock import Mock, patch

        from ci import windows_replay as replay

        for changed, at_poll in (
            ({"handle": 590546}, False),
            (None, False),
            ({"handle": 590546}, True),
            (None, True),
        ):
            with self.subTest(changed=changed, at_poll=at_poll):
                identity = {"handle": 131798}
                first = {"alive": True, "visible": True, "identity": identity}
                hidden = {"alive": True, "visible": False, "identity": changed}
                view = Mock()
                view.read.return_value = {
                    "endpoint": "http://127.0.0.1:12345/v1",
                    "key": "fixture",
                }
                calls = []

                def native(
                    action, calls=calls, first=first, hidden=hidden, at_poll=at_poll
                ):
                    calls.append(action)
                    if action == "Reopen":
                        raise replay.ReplayError("unsafe_reopen_reached")
                    return (
                        first
                        if len(calls) == 1 or (at_poll and action == "Close")
                        else hidden
                    )

                report = {"passes": []}
                with (
                    patch.object(replay, "gateway"),
                    self.assertRaisesRegex(
                        replay.ReplayError, "window_identity_changed"
                    ),
                ):
                    replay.lifecycle(view, native, report)
                self.assertEqual(report["passes"], [])


class EntryPointTest(unittest.TestCase):
    def test_non_windows_fails_before_install_and_writes_honest_report(self):
        from ci import windows_replay as replay

        self.assertTrue(hasattr(replay, "main"), "missing runnable replay entrypoint")
        import json
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "results.json"
            with (
                patch.object(replay.platform, "system", return_value="Linux"),
                patch.object(replay.subprocess, "run") as run,
            ):
                code = replay.main(
                    [
                        tmp,
                        "--manifest-sha256",
                        "0" * 64,
                        "--installer-sha256",
                        "1" * 64,
                        "--report",
                        str(report),
                    ]
                )
            self.assertEqual(code, 1)
            run.assert_not_called()
            result = json.loads(report.read_text())
            self.assertEqual(result["gui"], "failed")
            self.assertEqual(result["passes"], [])
            self.assertEqual(result["error"], "hosted_windows_required")

    def test_child_environment_has_no_runner_tokens_or_provider_credentials(self):
        from ci import windows_replay as replay

        self.assertTrue(
            hasattr(replay, "child_environment"),
            "missing credential-free child environment",
        )
        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {
                "SystemRoot": "C:\\Windows",
                "OPENAI_API_KEY": "canary",
                "GH_TOKEN": "canary",
                "GITHUB_TOKEN": "canary",
                "AWS_SECRET_ACCESS_KEY": "canary",
            },
        ):
            env = replay.child_environment()
        self.assertFalse(any("canary" in value for value in env.values()))
        self.assertIn("SystemRoot", env)

    def test_exception_text_is_never_used_as_a_report_secret_channel(self):
        import json
        from unittest.mock import patch

        from ci import windows_replay as replay

        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "results.json"
            with patch.object(
                replay, "perform", side_effect=RuntimeError("secretcanaryalllower")
            ):
                code = replay.main(
                    [
                        tmp,
                        "--manifest-sha256",
                        "0" * 64,
                        "--installer-sha256",
                        "1" * 64,
                        "--report",
                        str(report),
                    ]
                )
            self.assertEqual(code, 1)
            self.assertNotIn("secretcanaryalllower", report.read_text())
            self.assertEqual(json.loads(report.read_text())["error"], "RuntimeError")


class WorkflowModeTest(unittest.TestCase):
    def test_download_by_id_layout_reaches_candidate_verifier(self):
        import hashlib
        import io
        import json
        import zipfile

        from ci.windows_candidate import TARGET, verify

        SOURCE = "a" * 40

        inputs = {"path": "candidate", "merge-multiple": "true"}
        artifact_name = f"omr-desktop-{TARGET}-{SOURCE}"
        installer = f"OMR-Desktop-0.1.0-{TARGET}.exe"
        payload = b"synthetic layout fixture, never executable"
        installer_hash = hashlib.sha256(payload).hexdigest()
        manifest = json.dumps(
            {
                "schema": 1,
                "source_sha": SOURCE,
                "target": TARGET,
                "version": "0.1.0",
                "packages": [
                    {
                        "name": installer,
                        "size": len(payload),
                        "sha256": installer_hash,
                        "embedded_sidecar": {"ipc": "pass"},
                    }
                ],
            }
        ).encode()
        manifest_hash = hashlib.sha256(manifest).hexdigest()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("verification.json", manifest)
            bundle.writestr("SHA256SUMS", f"{installer_hash}  {installer}\n")
            bundle.writestr(installer, payload)

        # Exact destination rule in pinned download-artifact src/download-artifact.ts
        # lines 47, 172-179: name || mergeMultiple ? resolvedPath : join(path, name).
        # This is an offline layout contract, not execution of the remote action.
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / inputs["path"]
            for merge, expected in (
                ("false", False),
                (inputs.get("merge-multiple"), True),
            ):
                with self.subTest(merge=merge):
                    destination = (
                        candidate if merge == "true" else candidate / artifact_name
                    )
                    with zipfile.ZipFile(archive) as bundle:
                        bundle.extractall(destination)
                    if expected:
                        result = verify(
                            candidate, manifest_hash, installer_hash, SOURCE
                        )
                        self.assertEqual(result["installer_sha256"], installer_hash)
                    else:
                        with self.assertRaisesRegex(ValueError, "missing manifest"):
                            verify(candidate, manifest_hash, installer_hash, SOURCE)
            with self.assertRaisesRegex(ValueError, "wrong source"):
                verify(candidate, manifest_hash, installer_hash, "b" * 40)

    def test_replay_consumes_collected_candidate_and_always_uploads_evidence(self):
        workflow = Path(".github/workflows/desktop-build.yml").read_text()
        qualification = workflow.split(
            "      - name: Exercise installed Windows bytes", 1
        )[1]
        self.assertIn(
            'python ci/windows_replay.py "dist/desktop-$TARGET"', qualification
        )
        self.assertIn(
            "if: always() && runner.os == 'Windows' && runner.environment == 'github-hosted'",
            qualification,
        )
        for forbidden in (
            "npm ",
            "cargo ",
            "build_sidecar",
            "upload-release",
            "contents: write",
        ):
            self.assertNotIn(forbidden, qualification)
        self.assertNotIn("GH_TOKEN:", qualification)
        replay_job = workflow.split("  windows-replay:\n", 1)[1]
        self.assertIn("actions: read", replay_job)
        self.assertIn("merge-multiple: true", replay_job)
        self.assertIn(
            "OMR_CANDIDATE_SOURCE: ${{ inputs.replay_source_sha }}", replay_job
        )


class CleanupTest(unittest.TestCase):
    def test_cleanup_alone_fails_entrypoint_without_claiming_gui_pass(self):
        import json
        from unittest.mock import patch

        from ci import windows_replay as replay

        def perform(args, report):
            report["phase"] = "targeted-state-files"
            report["cleanup_errors"] = [
                {"stage": "native", "error": "scoped_cleanup_incomplete"}
            ]

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            with patch.object(replay, "perform", side_effect=perform):
                code = replay.main(
                    [
                        tmp,
                        "--manifest-sha256",
                        "0" * 64,
                        "--installer-sha256",
                        "1" * 64,
                        "--report",
                        str(path),
                    ]
                )
            result = json.loads(path.read_text())
            self.assertEqual(code, 1)
            self.assertEqual(result["gui"], "failed")
            self.assertEqual(result["phase"], "targeted-state-files")
            self.assertEqual(result["error"], "cleanup_failed")

    def test_multiple_cleanup_errors_are_bounded_and_do_not_leak_exception_text(self):
        from unittest.mock import Mock

        from ci import windows_replay as replay

        driver, app = Mock(), Mock()
        driver.poll.return_value = 0
        driver.wait.side_effect = replay.subprocess.TimeoutExpired("secretcanary", 10)
        app.wait.side_effect = OSError("secretcanary")
        native = Mock(side_effect=replay.ReplayError("native_cleanup_failed"))
        report = {}
        replay.cleanup(native, driver, app, report)
        self.assertEqual(
            report["cleanup_errors"],
            [
                {"stage": "driver", "error": "TimeoutExpired"},
                {"stage": "native", "error": "native_cleanup_failed"},
                {"stage": "app-wait", "error": "OSError"},
            ],
        )
        driver.wait.assert_called_once_with(timeout=10)
        app.wait.assert_called_once_with(timeout=10)
        self.assertNotIn("secretcanary", str(report))

    def test_primary_failure_survives_real_perform_finally_and_cleanup_failure(self):
        import json
        from contextlib import ExitStack
        from unittest.mock import Mock, patch

        from ci import windows_replay as replay

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            (root / "verification.json").write_text(
                json.dumps({"packages": [{"embedded_sidecar": {}}]})
            )
            app = root / "omr-desktop.exe"
            engine = root / "omr-engine.exe"
            app.write_bytes(b"fixture")
            engine.write_bytes(b"fixture")
            native_calls = []

            def native(_root, action, *args, **kwargs):
                native_calls.append(action)
                if action == "Preflight":
                    return {"folders": [], "processes": [], "interactive": True}
                if action == "Runtime":
                    return {"folder": tmp}
                if action == "Cleanup":
                    return {"remaining": 2}
                return {
                    "alive": True,
                    "visible": True,
                    "processes": [{"name": "omr-engine.exe", "pid": 2}],
                    "identity": {"handle": 131798},
                }

            def failed_lifecycle(view, native, report):
                report["phase"] = "native-close"
                raise replay.ReplayError("window_not_hidden")

            for name, value in {
                "validate_environment": None,
                "validate_host": None,
                "verify": {"installer": "fixture.exe"},
                "prepare_driver": (root / "driver.exe", {}),
                "verify_installed": (app, engine),
                "configure": None,
                "exercise_routes": {},
                "inspect_gui": None,
                "managed_inference": {},
                "wait_for": True,
            }.items():
                stack.enter_context(patch.object(replay, name, return_value=value))
            stack.enter_context(
                patch.dict(
                    os.environ,
                    {
                        "RUNNER_TEMP": tmp,
                        "GITHUB_RUN_ID": "1",
                        "GITHUB_RUN_ATTEMPT": "1",
                    },
                )
            )
            stack.enter_context(
                patch.object(replay, "native_action", side_effect=native)
            )
            stack.enter_context(
                patch.object(replay, "lifecycle", side_effect=failed_lifecycle)
            )
            stack.enter_context(patch.object(replay.subprocess, "run"))
            stack.enter_context(
                patch.object(replay.subprocess, "Popen", return_value=Mock())
            )
            view = Mock()
            view.last_action = {"kind": "ipc-read", "command": "credentials"}
            view.read.return_value = {"key": "ephemeral-fixture"}
            stack.enter_context(patch.object(replay, "WebView", return_value=view))
            stack.enter_context(patch.object(replay, "SyntheticBackend"))
            report = root / "report.json"
            code = replay.main(
                [
                    tmp,
                    "--manifest-sha256",
                    "0" * 64,
                    "--installer-sha256",
                    "1" * 64,
                    "--report",
                    str(report),
                ]
            )
            result = json.loads(report.read_text())
            self.assertEqual(code, 1)
            self.assertEqual(result["phase"], "native-close")
            self.assertEqual(result["error"], "window_not_hidden")
            self.assertEqual(
                result["cleanup_errors"],
                [{"stage": "native", "error": "scoped_cleanup_incomplete"}],
            )
            self.assertEqual(result["cleanup"]["remaining"], 2)
            self.assertEqual(native_calls[-1], "Cleanup")

    def test_dead_driver_never_skips_owned_app_cleanup(self):
        from ci import windows_replay as replay

        self.assertTrue(
            hasattr(replay, "cleanup"), "missing unconditional owned-process cleanup"
        )
        from unittest.mock import Mock

        events = []
        driver = Mock()
        driver.poll.return_value = None
        driver.terminate.side_effect = OSError("fixture_dead_driver")
        app = Mock()

        def native(action):
            events.append(action)
            return {"remaining": 0}

        report = {}
        replay.cleanup(native, driver, app, report)
        self.assertEqual(
            report["cleanup_errors"], [{"stage": "driver", "error": "OSError"}]
        )
        self.assertEqual(events, ["Cleanup"])
        app.wait.assert_called_once_with(timeout=10)
        self.assertEqual(report["cleanup"], {"remaining": 0})


class RedirectSafetyTest(unittest.TestCase):
    def test_loopback_redirect_does_not_forward_gateway_key(self):
        import threading
        import urllib.error
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from ci.windows_replay import gateway

        reached = []

        class Sink(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                reached.append(True)
                self.send_response(200)
                self.end_headers()

        sink = ThreadingHTTPServer(("127.0.0.1", 0), Sink)

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header(
                    "Location", f"http://127.0.0.1:{sink.server_port}/sink"
                )
                self.end_headers()

        source = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        threads = [
            threading.Thread(target=s.serve_forever, daemon=True)
            for s in (sink, source)
        ]
        for thread in threads:
            thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError):
                gateway(
                    {
                        "endpoint": f"http://127.0.0.1:{source.server_port}/v1",
                        "key": "ephemeral-test-only",
                    }
                )
            self.assertEqual(reached, [])
        finally:
            for server in (source, sink):
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(2)


if __name__ == "__main__":
    unittest.main()
