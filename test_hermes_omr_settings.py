import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tools import hermes_omr


class SettingsTests(unittest.TestCase):
    def test_subscription_ladder_declares_only_known_vision_models(self):
        from tools.savings.run import subscription_model

        for name in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol"):
            self.assertTrue(subscription_model(name, 1, None, 0, 0)["image"])
        self.assertFalse(subscription_model("unknown-model", 1, None, 0, 0)["image"])

    def test_serve_passes_settings_and_cli_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            data = {
                "levels": [{"model": f"gpt-example-{i}", "input_price": i, "output_price": i * 2} for i in range(1, 4)],
                "score_cuts": [0.25, 0.75],
                "reasoning_effort": "decider",
            }
            (state / "settings.json").write_text(json.dumps(data))
            server = mock.Mock(server_port=1234)
            start = mock.Mock(return_value=(None, server, "omr/economy"))
            stub = types.SimpleNamespace(
                LADDER=[("a", 1, "low", 1, 2), ("b", 2, "medium", 1, 2), ("c", 3, None, 1, 2)], start=start
            )
            args = types.SimpleNamespace(state=state, port=0, reasoning_effort="harness")
            with mock.patch.dict("sys.modules", {"run": stub}):
                hermes_omr.serve(args)
            self.assertEqual(start.call_args.kwargs["reasoning_effort"], "harness")
            self.assertEqual(start.call_args.kwargs["score_cuts"], [0.25, 0.75])
            self.assertEqual(start.call_args.kwargs["ladder"][0], ("gpt-example-1", 1, "low", 1, 2))
            server.serve_forever.assert_called_once()

    def test_load_and_reject_invalid_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            data = {
                "levels": [{"model": f"gpt-example-{i}", "input_price": i, "output_price": i * 2} for i in range(1, 4)],
                "score_cuts": [0.25, 0.75],
                "reasoning_effort": "decider",
            }
            path.write_text(json.dumps(data))
            self.assertEqual(hermes_omr.load_settings(path), data)
            data["score_cuts"] = [0.7, 0.3]
            path.write_text(json.dumps(data))
            with self.assertRaises(SystemExit):
                hermes_omr.load_settings(path)


if __name__ == "__main__":
    unittest.main()
