import ast
import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from contextlib import nullcontext
from unittest import mock

ROOT = pathlib.Path(__file__).parent
DASH = ROOT / "integrations/hermes-omr-decide/dashboard"
sys.path.insert(0, str(DASH))
import omr_panel_settings as panel


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.decide = self.dir / "decide.json"
        self.engine = self.dir / "engine"
        self.engine.mkdir()
        self.grid = self.dir / "routing-grid.json"
        self.data = {
            "receipts": "receipts.jsonl",
            "decision": {
                "type": "s1d1",
                "weights": "/private/weights",
                "bands": [[0.2, "small"], [0.625, "medium"]],
                "high_route": "large",
            },
            "routes": {
                "small": {"model": "claude-small", "effort": "low"},
                "medium": {"model": "claude-medium"},
                "large": {"model": "claude-large", "effort": "high"},
            },
            "default_route": "medium",
        }
        self.decide.write_text(json.dumps(self.data))
        self.decide.chmod(0o640)
        self.config = {
            "plugins": {
                "entries": {
                    "omr-decide": {
                        "settings": {
                            "decide_config": str(self.decide),
                            "proxy_receipts": str(self.engine / "receipts.jsonl"),
                            "grid": str(self.grid),
                        }
                    }
                }
            },
            "providers": {
                "omr": {"base_url": "http://127.0.0.1:8766/v1", "api_key": "secret-api", "key_cmd": "secret-command"}
            },
        }
        parent = types.ModuleType("hermes_cli")
        parent.__path__ = []
        config = types.ModuleType("hermes_cli.config")
        config.load_config_readonly = lambda: copy.deepcopy(self.config)
        config.get_config_path = lambda: self.dir / "config.yaml"
        config._CONFIG_LOCK = threading.RLock()
        config.read_user_config_raw = lambda: None
        self.picker_writes = []

        def save_config(partial, **kwargs):
            self.picker_writes.append((partial, kwargs))
            self.config["providers"]["omr"].update(partial["providers"]["omr"])

        config.save_config = save_config
        state = types.ModuleType("hermes_cli.plugins_state")
        state._locked_plugin_state = lambda path: nullcontext()

        def save_setting(plugin, key, value):
            self.config["plugins"]["entries"][plugin]["settings"][key[0]] = value

        state.save_plugin_setting = save_setting
        models = types.ModuleType("hermes_cli.models")
        models.provider_model_ids = lambda provider: (
            ["claude-small[1m]", "claude-medium", "claude-large", "claude-new"]
            if "claude" in provider
            else [r[0] for r in panel.DEFAULT_LADDER]
        )
        parent.config = config
        self.modules = mock.patch.dict(
            sys.modules,
            {
                "hermes_cli": parent,
                "hermes_cli.config": config,
                "hermes_cli.plugins_state": state,
                "hermes_cli.models": models,
            },
        )
        self.modules.start()
        self.addCleanup(self.modules.stop)
        panel._MODELS.clear()
        self.systemctl = mock.patch.object(panel, "_systemctl", side_effect=OSError("offline"))
        self.systemctl.start()
        self.addCleanup(self.systemctl.stop)
        self.probe = mock.patch.object(panel, "probe", return_value=True)
        self.probe.start()
        self.addCleanup(self.probe.stop)

    def state(self):
        return panel.settings(start_worker=False)

    def test_shape_and_redaction(self):
        state = self.state()
        self.assertEqual(set(state), {"chat", "plugin", "engine", "picker"})
        self.assertEqual([x["name"] for x in state["chat"]["values"]["levels"]], ["small", "medium", "large"])
        self.assertEqual(panel.paths()["chat"], self.dir / "receipts.jsonl")
        raw = json.dumps([state, panel.services()])
        for secret in (str(self.dir), "/private/weights", "secret-api", "secret-command"):
            self.assertNotIn(secret, raw)
        self.assertEqual(state["picker"]["values"], {"default_mode": "economy"})

    def write_grid(self):
        claude = "claude-subscription-directsdk-experimental"
        self.grid.write_text(
            json.dumps(
                {
                    "other": {
                        "easy": {"model": "claude-small[1m]", "provider": claude, "effort": None},
                        "medium": {"model": "gpt-x", "provider": "openai-codex", "effort": "high"},
                        "hard": {"model": "claude-large", "provider": claude, "effort": "max"},
                    }
                }
            )
        )

    def test_no_grid(self):
        self.assertIsNone(self.state()["chat"]["grid"])

    def test_grid_levels_follow_the_chat_levels(self):
        # Route names are the grid's: haiku, sonnet, opus. 'extra' is not one of them.
        data = copy.deepcopy(self.data)
        data["decision"] = {
            "type": "s1d1",
            "bands": [[0.2, "haiku"], [0.4, "extra"], [0.625, "sonnet"]],
            "high_route": "opus",
        }
        data["routes"] = {
            "haiku": {"model": "claude-small"},
            "extra": {"model": "claude-medium[1m]", "effort": "low"},
            "sonnet": {"model": "claude-medium"},
            "opus": {"model": "claude-large"},
        }
        self.decide.write_text(json.dumps(data))
        before = self.state()["chat"]
        self.write_grid()
        after = self.state()["chat"]
        claude = "claude-subscription-directsdk-experimental"
        row = lambda *v: dict(zip(("name", "model", "provider", "effort", "switches"), v))
        self.assertEqual(
            after["grid"],
            {
                "valid": True,
                "levels": [
                    row("haiku", "claude-small", claude, None, False),
                    row("extra", "claude-medium", claude, "low", False),
                    row("sonnet", "gpt-x", "openai-codex", "high", True),
                    row("opus", "claude-large", claude, "max", False),
                ],
            },
        )
        self.assertEqual((after["values"], after["revision"]), (before["values"], before["revision"]))
        self.config["plugins"]["entries"]["omr-decide"]["settings"]["providers"] = claude + ", openai-codex"
        self.assertFalse(any(x["switches"] for x in self.state()["chat"]["grid"]["levels"]))

    def test_invalid_grid(self):
        self.grid.write_text('{"other": {}}')
        self.assertEqual(self.state()["chat"]["grid"], {"valid": False, "levels": []})

    def test_thresholds_save_with_grid(self):
        self.write_grid()
        current = self.state()["chat"]
        values = copy.deepcopy(current["values"])
        values["thresholds"] = [0.3, 0.7]
        original = self.grid.read_bytes()
        with mock.patch.object(panel.shutil, "which", return_value=None):
            result = panel.save("chat", current["revision"], values)
        self.assertEqual(result["settings"]["values"], values)
        self.assertTrue(result["settings"]["grid"]["valid"])
        self.assertEqual(self.grid.read_bytes(), original)

    def test_chat_save_preserves_unrelated_fields_and_mode(self):
        current = self.state()["chat"]
        values = copy.deepcopy(current["values"])
        values["levels"][0]["model"] = "claude-new"
        values["levels"][0]["effort"] = None
        values["thresholds"] = [0.25, 0.7]
        with mock.patch.object(panel.shutil, "which", return_value=None):
            result = panel.save("chat", current["revision"], values)
        self.assertFalse(result["applied"])
        data = json.loads(self.decide.read_text())
        self.assertEqual(data["decision"]["weights"], "/private/weights")
        self.assertEqual(data["receipts"], "receipts.jsonl")
        self.assertNotIn("effort", data["routes"]["small"])
        self.assertEqual(self.decide.stat().st_mode & 0o777, 0o640)

    def test_invalid_chat_is_byte_identical(self):
        current = self.state()["chat"]
        original = self.decide.read_bytes()
        variants = []
        for change in ("bool", "order", "model", "effort", "name", "extra"):
            value = copy.deepcopy(current["values"])
            if change == "bool":
                value["thresholds"][0] = True
            if change == "order":
                value["thresholds"] = [0.8, 0.2]
            if change == "model":
                value["levels"][0]["model"] = "unknown/model"
            if change == "effort":
                value["levels"][0]["effort"] = "invalid"
            if change == "name":
                value["levels"][0]["name"] = "other"
            if change == "extra":
                value["extra"] = 1
            variants.append(value)
        for value in variants:
            with self.subTest(value=value), self.assertRaises(panel.PanelError) as raised:
                panel.save("chat", current["revision"], value)
            self.assertEqual(raised.exception.status, 422)
            self.assertEqual(self.decide.read_bytes(), original)

    def test_stale_and_undo_redo(self):
        initial = self.state()["plugin"]
        value = dict(initial["values"], enabled=False)
        first = panel.save("plugin", initial["revision"], value)
        with self.assertRaises(panel.PanelError) as raised:
            panel.save("plugin", initial["revision"], value)
        self.assertEqual(raised.exception.status, 409)
        undo = panel.undo("plugin", first["settings"]["revision"])
        self.assertTrue(undo["settings"]["values"]["enabled"])
        redo = panel.undo("plugin", undo["settings"]["revision"])
        self.assertFalse(redo["settings"]["values"]["enabled"])

    def test_probe_timeout_after_restart(self):
        clock = mock.Mock()
        clock.monotonic.side_effect = [0, 31]
        with (  # noqa: SIM117 - Keep setup and assertion scopes distinct.
            mock.patch.object(panel, "time", clock),
            mock.patch.object(panel, "probe", return_value=False),
            mock.patch.object(panel, "restart") as restart,
        ):
            with self.assertRaises(RuntimeError):
                panel._restart_and_probe("omr-decide.service", "http://127.0.0.1:8767/v1")
        restart.assert_called_once_with("omr-decide.service")

    def test_failed_probe_rolls_back_and_restarts_twice(self):
        current = self.state()["chat"]
        values = copy.deepcopy(current["values"])
        values["thresholds"][0] = 0.3
        original = self.decide.read_bytes()

        def fail_probe(unit, url):
            panel.restart(unit)
            raise RuntimeError("probe failed")

        with (  # noqa: SIM117 - Keep setup and assertion scopes distinct.
            mock.patch.object(panel, "_systemd_available", return_value=True),
            mock.patch.object(panel, "restart") as restart,
            mock.patch.object(panel, "_restart_and_probe", side_effect=fail_probe),
        ):
            with self.assertRaises(panel.PanelError) as raised:
                panel.save("chat", current["revision"], values)
        self.assertEqual(raised.exception.status, 502)
        self.assertEqual(restart.call_count, 2)
        self.assertEqual(self.decide.read_bytes(), original)

    def test_engine_file_accepted_and_apply(self):
        from tools.hermes_omr import load_settings

        current = self.state()["engine"]
        values = copy.deepcopy(current["values"])
        values["thresholds"] = [0.25, 0.75]
        with (
            mock.patch.object(panel, "pending", return_value=True),
            mock.patch.object(panel, "_start_worker") as worker,
        ):
            result = panel.save("engine", current["revision"], values)
        self.assertFalse(result["applied"])
        self.assertTrue(result["settings"]["pending"])
        worker.assert_called_once()
        self.assertEqual(load_settings(self.engine / "settings.json")["score_cuts"], [0.25, 0.75])
        self.assertEqual((self.engine / "settings.json").stat().st_mode & 0o777, 0o600)
        with mock.patch.object(panel, "_restart_and_probe") as restart:
            result = panel.apply_engine()
        self.assertTrue(result["applied"])
        restart.assert_called_once()

    def test_engine_keeps_configured_model_when_registry_is_unavailable(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-current")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        panel._MODELS.clear()
        with (
            mock.patch.object(sys.modules["hermes_cli.models"], "provider_model_ids", return_value=[]),
            mock.patch.object(panel, "_price", return_value=(1, 5)),
            mock.patch.object(panel, "_start_worker"),
        ):
            current = self.state()["engine"]
            self.assertIn("gpt-current", current["models"])
            panel.save("engine", current["revision"], current["values"])
        self.assertEqual(json.loads(path.read_text())["levels"][2]["model"], "gpt-current")

    def test_engine_rejects_new_non_codex_family_before_writing(self):
        models = sys.modules["hermes_cli.models"]
        with (
            mock.patch.object(
                models,
                "provider_model_ids",
                return_value=["gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol", "claude-sonnet-5-6"],
            ),
            mock.patch.object(panel, "_price", return_value=(1, 5)),
            mock.patch.object(panel, "_start_worker") as worker,
        ):
            current = self.state()["engine"]
            values = copy.deepcopy(current["values"])
            values["levels"][0]["model"] = "claude-sonnet-5-6"
            with self.assertRaises(panel.PanelError) as raised:
                panel.save("engine", current["revision"], values)
            self.assertIn("Codex", raised.exception.message)
            self.assertFalse((self.engine / "settings.json").exists())
            self.assertFalse((self.dir / "panel-undo.json").exists())
            worker.assert_not_called()

    def test_engine_rejects_unadvertised_gpt_even_if_seen(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-legacy")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        # Undo entries make IDs visible without proving they are advertised.
        (self.dir / "panel-undo.json").write_text(
            json.dumps(
                {
                    "engine": {
                        "levels": [{"model": "gpt-unknown"}, {"model": "gpt-6.1-terra"}, {"model": "gpt-legacy"}],
                        "thresholds": [0.2, 0.625],
                        "reasoning_effort": "harness",
                    }
                }
            )
        )
        current = self.state()["engine"]
        values = copy.deepcopy(current["values"])
        self.assertIn("gpt-unknown", current["models"])
        values["levels"][0]["model"] = "gpt-unknown"
        original = path.read_bytes()
        with (  # noqa: SIM117 - Keep setup and assertion scopes distinct.
            mock.patch.object(panel, "_price", return_value=(1, 5)),
            mock.patch.object(panel, "_start_worker") as worker,
        ):
            with self.assertRaises(panel.PanelError) as raised:
                panel.save("engine", current["revision"], values)
        self.assertIn("Codex", raised.exception.message)
        self.assertEqual(path.read_bytes(), original)
        worker.assert_not_called()

    def test_engine_accepts_advertised_codex_model(self):
        models = sys.modules["hermes_cli.models"]
        with (
            mock.patch.object(models, "provider_model_ids", return_value=["gpt-compatible"]),
            mock.patch.object(panel, "_price", return_value=(1, 5)),
            mock.patch.object(panel, "_start_worker"),
        ):
            current = self.state()["engine"]
            values = copy.deepcopy(current["values"])
            values["levels"][0]["model"] = "gpt-compatible"
            panel.save("engine", current["revision"], values)
        self.assertEqual(
            json.loads((self.engine / "settings.json").read_text())["levels"][0]["model"], "gpt-compatible"
        )

    def test_engine_outage_rejects_new_id_without_changing_route(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-legacy")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        original = path.read_bytes()
        with (
            mock.patch.object(
                sys.modules["hermes_cli.models"], "provider_model_ids", side_effect=RuntimeError("offline")
            ),
            mock.patch.object(panel, "_start_worker") as worker,
        ):
            current = self.state()["engine"]
            values = copy.deepcopy(current["values"])
            values["levels"][0]["model"] = "gpt-new"
            with self.assertRaises(panel.PanelError) as raised:
                panel.save("engine", current["revision"], values)
        self.assertIn("indisponible", raised.exception.message.lower())
        self.assertEqual(path.read_bytes(), original)
        worker.assert_not_called()

    def test_engine_preserves_existing_prices_when_pricing_changes(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        current = self.state()["engine"]
        values = copy.deepcopy(current["values"])
        values["thresholds"][0] = 0.3
        with mock.patch.object(panel, "_price", return_value=(99, 99)), mock.patch.object(panel, "_start_worker"):
            panel.save("engine", current["revision"], values)
        self.assertEqual(json.loads(path.read_text())["levels"], data["levels"])

    def test_engine_preserves_existing_unknown_price_offline(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-new")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        with (
            mock.patch.object(
                sys.modules["hermes_cli.models"], "provider_model_ids", side_effect=RuntimeError("offline")
            ),
            mock.patch.object(panel, "_start_worker"),
        ):
            current = self.state()["engine"]
            values = copy.deepcopy(current["values"])
            values["thresholds"][0] = 0.3
            panel.save("engine", current["revision"], values)
        self.assertEqual(json.loads(path.read_text())["levels"][2], data["levels"][2])

    def test_engine_keeps_existing_foreign_id_but_does_not_infer(self):
        path = self.engine / "settings.json"
        data = {
            "levels": [
                {"model": name, "input_price": 1, "output_price": 5}
                for name in ("gemini-4-flash", "gpt-6.1-terra", "gpt-6.1-sol")
            ],
            "score_cuts": [0.2, 0.625],
            "reasoning_effort": "harness",
        }
        path.write_text(json.dumps(data))
        with (
            mock.patch.object(sys.modules["hermes_cli.models"], "provider_model_ids", return_value=[]),
            mock.patch.object(panel, "_start_worker"),
            mock.patch("socket.socket.connect", side_effect=AssertionError("unexpected network")),
        ):
            current = self.state()["engine"]
            panel.save("engine", current["revision"], current["values"])
        self.assertEqual(json.loads(path.read_text())["levels"][0], data["levels"][0])

    def test_busy_receipt(self):
        plugin = {
            **panel._plugin(self.config),
            "proxy_url": "http://127.0.0.1:1/v1",
        }  # never the real engine's connections
        self.assertFalse(panel.busy(plugin))
        (self.engine / "receipts.jsonl").touch()
        self.assertTrue(panel.busy(plugin))

    def test_picker_only_writes_default_model(self):
        current = self.state()["picker"]
        panel.save("picker", current["revision"], {"default_mode": "quality"})
        partial, kwargs = self.picker_writes[0]
        self.assertEqual(partial, {"providers": {"omr": {"default_model": "omr/quality"}}})
        self.assertEqual(kwargs["preserve_keys"], {("providers", "omr", "default_model")})

    def test_pending_and_loaded_services(self):
        engine_settings = self.engine / "settings.json"
        engine_settings.write_text("{}")
        stamp = "Thu 2020-01-02 03:04:05 UTC"
        properties = {
            "omr-hermes.service": {
                "Id": "omr-hermes.service",
                "ActiveState": "active",
                "ActiveEnterTimestamp": stamp,
                "NRestarts": "2",
                "Description": "Engine",
            }
        }
        with mock.patch.object(panel, "_unit_properties", return_value=properties):
            self.assertTrue(panel.pending(panel._plugin(self.config)))
            listing = [
                {"unit": "omr-hermes.service", "load": "loaded"},
                {"unit": "omr-langfuse-export.timer", "load": "loaded"},
                {"unit": "omr-langfuse-export.service", "load": "loaded"},
                {"unit": "omr-bad.service", "load": "not-found"},
            ]
            with mock.patch.object(panel, "_systemctl", return_value=json.dumps(listing)):
                service = panel.services()
        self.assertTrue(service["manageable"])
        self.assertEqual([x["unit"] for x in service["services"]], ["omr-hermes.service", "omr-langfuse-export.timer"])
        self.assertEqual(service["services"][0]["since"], "2020-01-02T03:04:05+00:00")

    def test_rejects_unapproved_unit_and_remote_probe(self):
        with self.assertRaises(ValueError):
            panel.restart("other.service")
        with mock.patch.object(panel, "probe", wraps=self.probe.temp_original):  # noqa: SIM117 - Keep setup and assertion scopes distinct.
            with self.assertRaises(ValueError):
                panel.probe("http://example.org/v1")

    def test_generated_interface_is_up_to_date(self):
        done = subprocess.run(
            [sys.executable, "-B", str(DASH.parent / "scripts/build.py"), "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_constants_match_source(self):
        tree = ast.parse((ROOT / "tools/savings/run.py").read_text())
        ladder = next(
            ast.literal_eval(n.value)
            for n in tree.body
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LADDER" for t in n.targets)
        )
        tree = ast.parse((ROOT / "desktop_managed.py").read_text())
        cuts = next(
            ast.literal_eval(n.value)
            for n in tree.body
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SCORE_CUTS" for t in n.targets)
        )
        self.assertEqual(panel.DEFAULT_LADDER, ladder)
        self.assertEqual(panel.DEFAULT_CUTS, cuts)


try:
    import fastapi
    from fastapi.testclient import TestClient
except ImportError:
    fastapi = None


@unittest.skipUnless(fastapi, "FastAPI unavailable")
class RoutesTests(unittest.TestCase):
    write_grid = SettingsTests.write_grid

    def setUp(self):
        SettingsTests.setUp(self)
        spec = importlib.util.spec_from_file_location("panel_api_test", DASH / "plugin_api.py")
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        self.api = api
        app = fastapi.FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.api_settings = mock.patch.object(api, "settings", panel)
        self.api_settings.start()
        self.addCleanup(self.api_settings.stop)

    def test_routes_and_errors(self):
        with mock.patch.object(self.api.stats, "overview", return_value={"ok": True}) as overview:
            response = self.client.get("/overview?days=7")
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(overview.call_args.args[1], {"days": "7"})
        response = self.client.get("/settings")
        self.assertEqual(response.status_code, 200)
        for secret in (str(self.dir), "/private/weights", "secret-api", "secret-command"):
            self.assertNotIn(secret, response.text)
        self.write_grid()
        response = self.client.get("/settings")
        self.assertTrue(response.json()["chat"]["grid"]["valid"])
        for secret in (str(self.dir), "routing-grid"):
            self.assertNotIn(secret, response.text)
        raw = self.client.get("/services").text
        self.assertNotIn(str(self.dir), raw)
        self.assertNotIn("secret-api", raw)
        self.assertEqual(
            self.client.post("/settings/chat", json={"revision": "x" * 65, "values": {}}).json()["detail"]["code"],
            "invalid",
        )
        with mock.patch.object(panel, "apply_engine", return_value={"applied": True}):
            self.assertTrue(self.client.post("/settings/engine/apply").json()["applied"])
        with mock.patch.object(self.api.stats, "overview", side_effect=self.api.stats.InvalidFilter("x")):
            self.assertEqual(self.client.get("/overview").status_code, 422)


if __name__ == "__main__":
    unittest.main()
