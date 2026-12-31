"""Local OMR panel settings. No credentials or file paths leave this module."""

import copy
import datetime as dt
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

DEFAULT_LADDER = [
    ("gpt-6-luna", 1, "low", 0.10, 0.50),
    ("gpt-6.1-terra", 2, "medium", 1.0, 5.0),
    ("gpt-6.1-sol", 3, None, 2.0, 10.0),
]
DEFAULT_CUTS = (0.2, 0.625)
EFFORTS = [None, "none", "low", "medium", "high", "xhigh", "max"]
PRESETS = [
    {"id": "economy", "thresholds": [0.35, 0.75]},
    {"id": "balanced", "thresholds": [0.2, 0.625]},
    {"id": "quality", "thresholds": [0.1, 0.45]},
]
UNITS = ("omr-decide.service", "omr-hermes.service")
DEFAULTS = {
    "url": "http://127.0.0.1:8767/v1/decide",
    "proxy_url": "http://127.0.0.1:8766/v1",
    "proxy_receipts": "~/.local/share/omr/hermes-engine/receipts.jsonl",
    "providers": "claude-subscription-directsdk-experimental",
    "decide_config": "~/.local/share/omr/decide/decide.json",
    "enabled": True,
    "log_selection": True,
    "grid": "~/.hermes/routing-grid.json",
}
LOCK = threading.RLock()
_MODELS = {}
_WORKER = None


class PanelError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def invalid(message="Les réglages sont invalides."):
    raise PanelError(422, "invalid", message)


def _config():
    from hermes_cli.config import load_config_readonly

    return load_config_readonly()


def _plugin(config):
    entry = config.get("plugins", {}).get("entries", {}).get("omr-decide", {})
    return {**DEFAULTS, **(entry.get("settings", entry.get("config", {})) or {})}


def _decide(plugin):
    return Path(plugin["decide_config"]).expanduser()


def _read(path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def paths():
    plugin = _plugin(_config())
    path = _decide(plugin)
    data = _read(path, {})
    receipt = data.get("receipts")
    chat = Path(receipt).expanduser() if isinstance(receipt, str) and receipt else None
    if chat is not None and not chat.is_absolute():
        chat = path.parent / chat
    return {"chat": chat, "engine": Path(plugin["proxy_receipts"]).expanduser(), "journal": path.parent / "usage.jsonl"}


def revision(values):
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _atomic(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".omr-panel-", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _undo_path(plugin):
    return _decide(plugin).parent / "panel-undo.json"


def _undo(plugin):
    return _read(_undo_path(plugin), {})


def _item(values, supported=True, reason=None, **extra):
    return {
        "supported": supported,
        "reason": reason,
        "revision": revision(values),
        "can_undo": False,
        "values": values,
        **extra,
    }


def _chat(data):
    try:
        decision = data["decision"]
        bands = decision["bands"]
        if decision["type"] != "s1d1" or not isinstance(bands, list) or not bands:
            raise ValueError()
        names = [pair[1] for pair in bands] + [decision["high_route"]]
        if len(set(names)) != len(names):
            raise ValueError()
        routes = [data["routes"][name] for name in names]
        if any("url" in route for route in routes):
            raise ValueError()
        values = {
            "levels": [
                {"name": name, "model": route["model"], "effort": route.get("effort")}
                for name, route in zip(names, routes)
            ],
            "thresholds": [pair[0] for pair in bands],
        }
        return values, None
    except (KeyError, ValueError, TypeError, IndexError):
        return {"levels": [], "thresholds": []}, "Cette configuration de choix ne peut pas être modifiée ici."


def _grid(plugin, levels):
    """What Routage's grid makes of the chat levels: display only, never saved."""
    import omr_panel_grid

    try:
        grid = omr_panel_grid.load_grid(plugin["grid"])
    except ValueError:
        return {"valid": False, "levels": []}
    if grid is None:
        return None
    providers = [p.strip() for p in plugin["providers"].split(",")]
    result = []
    for level in levels:
        cell = grid.get(level["name"])
        row = cell or {"model": level["model"], "provider": providers[0], "effort": level["effort"]}
        result.append(
            {
                "name": level["name"],
                "model": row["model"].removesuffix("[1m]"),
                "provider": row["provider"],
                "effort": row["effort"],
                "switches": bool(cell) and cell["provider"] not in providers,
            }
        )
    return {"valid": True, "levels": result}


def _engine_file(plugin):
    return Path(plugin["proxy_receipts"]).expanduser().parent / "settings.json"


def _engine_values(plugin):
    raw = _read(_engine_file(plugin), None)
    if raw is None:
        raw = {
            "levels": [{"model": row[0], "input_price": row[3], "output_price": row[4]} for row in DEFAULT_LADDER],
            "score_cuts": list(DEFAULT_CUTS),
            "reasoning_effort": "harness",
        }
    return {
        "levels": [{"model": row["model"]} for row in raw["levels"]],
        "thresholds": raw["score_cuts"],
        "reasoning_effort": raw["reasoning_effort"],
    }


def _picker(config, plugin):
    for name, provider in config.get("providers", {}).items():
        if not isinstance(provider, dict):
            continue
        if any(
            isinstance(provider.get(k), str) and provider[k].rstrip("/") == plugin["proxy_url"].rstrip("/")
            for k in ("api", "base_url", "url")
        ):
            model = provider.get("default_model", "omr/economy")
            mode = model[4:] if isinstance(model, str) and model.startswith("omr/") else "economy"
            return name, {"default_mode": mode}
    return None, {"default_mode": "economy"}


def _advertised_models(provider):
    now = time.monotonic()
    if provider not in _MODELS or now - _MODELS[provider][0] >= 3600:
        try:
            from hermes_cli.models import provider_model_ids

            found = list(provider_model_ids(provider))
        except Exception:  # noqa: BLE001 - unavailable model catalogue falls back to history
            found = []
        _MODELS[provider] = (now, found)
    return [m.replace("[1m]", "") for m in _MODELS[provider][1] if isinstance(m, str)]


def _models(provider, current, source, paths_):
    found = _advertised_models(provider)
    if "claude" in provider:
        found = [m for m in found if "claude" in m.lower()]
    if source == "engine":
        found = [m for m in found if not m.endswith("-900k")]
    if not found:
        import omr_panel_stats

        found = omr_panel_stats.models_seen(paths_, source)
    return list(dict.fromkeys(found + current))


def _environment():
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))
    return env


def _systemctl(*args, env=None):
    return subprocess.run(
        ["systemctl", "--user", *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
        env=env or _environment(),
    ).stdout


def _systemd_available():
    if not shutil.which("systemctl"):
        return False
    try:
        _systemctl("list-units", "omr*", "--all", "--output=json")
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def restart(unit):
    if unit not in UNITS:
        raise ValueError("unit not permitted")
    _systemctl("restart", unit)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(base):
    u = urlsplit(base)
    try:
        loopback = u.hostname == "localhost" or ipaddress.ip_address(u.hostname).is_loopback
    except (ValueError, TypeError):
        loopback = False
    if u.scheme != "http" or not loopback or u.username or u.password or not u.hostname:
        raise ValueError("loopback HTTP required")
    host = "[" + u.hostname + "]" if ":" in u.hostname else u.hostname
    url = "http://" + host + (":" + str(u.port) if u.port else "") + "/v1/models"
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(url, timeout=2):
            return True
    except HTTPError:
        return True
    except OSError:
        return False


def _restart_and_probe(unit, url):
    restart(unit)
    deadline = time.monotonic() + 30
    while True:
        if probe(url):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("probe failed")
        time.sleep(1)


def _timestamp(value):
    if not value or value in ("n/a", "0"):
        return None
    try:
        return dt.datetime.strptime(value, "%a %Y-%m-%d %H:%M:%S %Z").replace(tzinfo=dt.UTC).isoformat()
    except ValueError:
        return None


def _unit_properties(units):
    env = _environment()
    env.update(TZ="UTC", LC_ALL="C")
    text = _systemctl("show", *units, "-p", "Id,ActiveState,ActiveEnterTimestamp,NRestarts,Description", env=env)
    result = {}
    for block in text.strip().split("\n\n"):
        row = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if row.get("Id"):
            result[row["Id"]] = row
    return result


def services():
    plugin = _plugin(_config())
    probes = {UNITS[0]: probe(plugin["url"]), UNITS[1]: probe(plugin["proxy_url"])}
    labels = {
        UNITS[0]: ("Choix du modèle des chats", "chat"),
        UNITS[1]: ("Modèles OMR dans Hermes", "engine"),
        "omr.service": ("Passerelle locale", None),
        "omr-litellm.service": ("Passerelle LiteLLM", None),
        "omr-langfuse-export.timer": ("Export des coûts vers Langfuse", None),
    }
    try:
        rows = json.loads(_systemctl("list-units", "omr*", "--all", "--output=json"))
        units = [
            r.get("unit")
            for r in rows
            if r.get("unit", "").endswith((".service", ".timer")) and r.get("load") == "loaded"
        ]
        if "omr-langfuse-export.timer" in units and "omr-langfuse-export.service" in units:
            units.remove("omr-langfuse-export.service")
        properties = _unit_properties(units) if units else {}
        manageable = True
    except (OSError, subprocess.SubprocessError, ValueError):
        units, properties, manageable = list(UNITS), {}, False
    result = []
    for unit in units:
        row = properties.get(unit, {})
        label, role = labels.get(unit, (row.get("Description", unit), None))
        try:
            restarts = int(row.get("NRestarts", 0))
        except ValueError:
            restarts = 0
        result.append(
            {
                "unit": unit,
                "label": label,
                "role": role,
                "state": row.get("ActiveState", "unknown"),
                "since": _timestamp(row.get("ActiveEnterTimestamp")),
                "restarts": restarts,
                "responding": probes.get(unit),
                "restartable": manageable and unit in UNITS,
            }
        )
    result.sort(key=lambda r: (0 if r["role"] == "chat" else 1 if r["role"] == "engine" else 2, r["unit"]))
    return {"manageable": manageable, "services": result}


def pending(plugin):
    path = _engine_file(plugin)
    if not path.exists():
        return False
    try:
        stamp = _timestamp(_unit_properties([UNITS[1]]).get(UNITS[1], {}).get("ActiveEnterTimestamp"))
        return not stamp or path.stat().st_mtime > dt.datetime.fromisoformat(stamp).timestamp()
    except (OSError, subprocess.SubprocessError):
        return False


def busy(plugin):
    receipt = Path(plugin["proxy_receipts"]).expanduser()
    try:
        if time.time() - receipt.stat().st_mtime < 60:
            return True
    except OSError:
        pass
    port = urlsplit(plugin["proxy_url"]).port or 80
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            for line in Path(name).read_text().splitlines()[1:]:
                fields = line.split()
                if fields[3] == "01" and int(fields[1].split(":")[1], 16) == port:
                    return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def _wait_worker():
    """Restart the engine once idle: a restart cuts the request being served."""
    while True:
        time.sleep(5)
        with LOCK:
            plugin = _plugin(_config())
            if not pending(plugin):
                return
            if not busy(plugin):
                try:
                    _restart_and_probe(UNITS[1], plugin["proxy_url"])
                except Exception:  # noqa: BLE001, S110 - background restart is best effort
                    pass
                return


def _start_worker():
    global _WORKER
    if _WORKER is None or not _WORKER.is_alive():
        _WORKER = threading.Thread(target=_wait_worker, daemon=True)
        _WORKER.start()


def settings(start_worker=True):
    import omr_panel_stats

    with LOCK:
        config = _config()
        plugin = _plugin(config)
        p = paths()
        data = _read(_decide(plugin), {})
        chat_values, reason = _chat(data)
        engine_values = _engine_values(plugin)
        provider, picker_values = _picker(config, plugin)
        engine_supported = _engine_file(plugin).parent.is_dir()
        is_pending = pending(plugin) if engine_supported else False
        undo = _undo(plugin)
        used = lambda name, values: [r["model"] for v in (values, undo.get(name) or {}) for r in v.get("levels", [])]
        result = {
            "chat": _item(
                chat_values,
                reason is None,
                reason,
                models=_models(plugin["providers"].split(",")[0].strip(), used("chat", chat_values), "chat", p),
                efforts=EFFORTS,
                presets=PRESETS,
                scores=omr_panel_stats.scores(p, "chat", days=30),
            ),
            "plugin": _item({k: plugin[k] for k in ("enabled", "providers", "log_selection")}),
            "engine": _item(
                engine_values,
                engine_supported,
                None if engine_supported else "Le moteur OMR est absent.",
                models=_models("openai-codex", used("engine", engine_values), "engine", p),
                scores=omr_panel_stats.scores(p, "engine", days=30),
                pending=is_pending,
                busy=busy(plugin) if engine_supported else False,
            ),
            "picker": _item(
                picker_values, provider is not None, None if provider is not None else "Le fournisseur OMR est absent."
            ),
        }
        result["chat"]["grid"] = _grid(plugin, chat_values["levels"])
        for name, item in result.items():
            item["can_undo"] = name in undo and undo[name] != item["values"]
        if is_pending and start_worker:
            _start_worker()
        return result


def _thresholds(value, count):
    if (
        not isinstance(value, list)
        or len(value) != count
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)
    ):
        invalid()
    result = [round(v, 3) for v in value]
    if any(not 0 < v <= 1 or (i and result[i - 1] >= v) for i, v in enumerate(result)):
        invalid()
    return result


def _model(model, offered):
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9_.:/@+~-]{1,256}", model) or model not in offered:
        invalid()


def _price(model):
    try:
        from agent.usage_pricing import get_pricing_entry

        entry = get_pricing_entry(model, provider="openai")
        if entry:
            values = [
                float(entry[k] if isinstance(entry, dict) else getattr(entry, k))
                for k in ("input_cost_per_million", "output_cost_per_million")
            ]
            if all(math.isfinite(x) and x >= 0 for x in values):
                return values
    except Exception:  # noqa: BLE001, S110 - unavailable pricing falls back to known prices
        pass
    for row in DEFAULT_LADDER:
        if row[0] == model:
            return [row[3], row[4]]
    invalid(f"Le prix de {model} est inconnu : OMR ne peut pas le comparer aux autres.")


def _save_plugin(values, old):
    from hermes_cli.plugins_state import save_plugin_setting

    try:
        for key in ("enabled", "providers", "log_selection"):
            if values[key] != old[key]:
                save_plugin_setting("omr-decide", (key,), values[key])
    except PermissionError:
        raise PanelError(501, "unsupported", "Ces réglages sont gérés par votre administrateur.") from None


def _save_picker(provider, mode):
    from hermes_cli import config
    from hermes_cli.plugins_state import _locked_plugin_state

    try:
        with _locked_plugin_state(config.get_config_path()), config._CONFIG_LOCK:
            config.read_user_config_raw()
            config.save_config(
                {"providers": {provider: {"default_model": "omr/" + mode}}},
                preserve_keys={("providers", provider, "default_model")},
                merge_existing=True,
            )
    except PermissionError:
        raise PanelError(501, "unsupported", "Ces réglages sont gérés par votre administrateur.") from None


def save(section, rev, values):
    with LOCK:
        all_settings = settings(start_worker=False)
        if section not in all_settings:
            invalid("Cette section est inconnue.")
        current = all_settings[section]
        if rev != current["revision"]:
            raise PanelError(409, "stale", "Les réglages ont changé depuis leur lecture.")
        if not current["supported"]:
            raise PanelError(501, "unsupported", current["reason"])
        if not isinstance(values, dict) or set(values) != set(current["values"]):
            invalid()
        config = _config()
        plugin = _plugin(config)
        old = current["values"]
        applied = True
        values = copy.deepcopy(values)
        if section == "chat":
            levels = values["levels"]
            if not isinstance(levels, list) or len(levels) != len(old["levels"]):
                invalid()
            for row, before in zip(levels, old["levels"]):
                if (
                    not isinstance(row, dict)
                    or set(row) != {"name", "model", "effort"}
                    or row["name"] != before["name"]
                    or row["effort"] not in EFFORTS
                ):
                    invalid()
                _model(row["model"], current["models"])
            values["thresholds"] = _thresholds(values["thresholds"], len(levels) - 1)
            path = _decide(plugin)
            old_bytes = path.read_bytes()
            mode = path.stat().st_mode & 0o777
            data = json.loads(old_bytes)
            for row in levels:
                route = data["routes"][row["name"]]
                route["model"] = row["model"]
                if row["effort"] is None:
                    route.pop("effort", None)
                else:
                    route["effort"] = row["effort"]
            for band, threshold in zip(data["decision"]["bands"], values["thresholds"]):
                band[0] = threshold
            _atomic(path, _json_bytes(data), mode)
            if _systemd_available():
                try:
                    _restart_and_probe(UNITS[0], plugin["url"])
                except Exception:  # noqa: BLE001 - restore previous settings after any restart failure
                    _atomic(path, old_bytes, mode)
                    try:
                        restart(UNITS[0])
                    except Exception:  # noqa: BLE001, S110 - rollback restart is best effort
                        pass
                    raise PanelError(
                        502, "restart_failed", "Le redémarrage a échoué. Les réglages précédents ont été remis."
                    ) from None
            else:
                applied = False
        elif section == "plugin":
            if (
                type(values["enabled"]) is not bool
                or type(values["log_selection"]) is not bool
                or not isinstance(values["providers"], str)
            ):
                invalid()
            ids = [p.strip() for p in values["providers"].split(",")]
            if not 1 <= len(ids) <= 10 or any(not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", p) for p in ids):
                invalid()
            values["providers"] = ",".join(ids)
            _save_plugin(values, old)
        elif section == "picker":
            if values["default_mode"] not in ("economy", "balanced", "quality"):
                invalid()
            provider, _ = _picker(config, plugin)
            _save_picker(provider, values["default_mode"])
        else:
            levels = values["levels"]
            if (
                not isinstance(levels, list)
                or len(levels) != 3
                or values["reasoning_effort"] not in ("harness", "decider")
            ):
                invalid()
            priced = []
            saved = _read(_engine_file(plugin), {})
            saved_levels = saved.get("levels", []) if isinstance(saved, dict) else []
            for index, row in enumerate(levels):
                if not isinstance(row, dict) or set(row) != {"model"}:
                    invalid()
                if row["model"] != old["levels"][index]["model"]:
                    # Visible historical/undo IDs are not evidence of Codex support.
                    if isinstance(row["model"], str) and re.match(
                        r"^(?:claude|gemini)(?:[-./]|$)", row["model"], re.IGNORECASE
                    ):
                        invalid(
                            "Ce modèle appartient à un autre fournisseur et ne peut pas utiliser l’adaptateur Codex."
                        )
                    advertised = _advertised_models("openai-codex")
                    if not advertised:
                        invalid(
                            "La liste des modèles Codex est indisponible. Réessayez avant de choisir un nouveau modèle."
                        )
                    if row["model"] not in advertised:
                        invalid("Ce modèle ne figure pas dans la liste des modèles Codex disponibles.")
                _model(row["model"], current["models"])
                previous = (
                    saved_levels[index] if index < len(saved_levels) and isinstance(saved_levels[index], dict) else {}
                )
                prices = [previous.get("input_price"), previous.get("output_price")]
                if row["model"] == previous.get("model") and all(
                    type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in prices
                ):
                    inp, out = prices
                else:
                    inp, out = _price(row["model"])
                priced.append({"model": row["model"], "input_price": inp, "output_price": out})
            cuts = _thresholds(values["thresholds"], 2)
            _atomic(
                _engine_file(plugin),
                _json_bytes({"levels": priced, "score_cuts": cuts, "reasoning_effort": values["reasoning_effort"]}),
            )
            applied = False
        undo = _undo(plugin)
        undo[section] = old
        _atomic(_undo_path(plugin), _json_bytes(undo))
        result = settings(start_worker=False)[section]
        if section == "engine" and result["pending"]:
            _start_worker()
        return {"section": section, "settings": result, "applied": applied}


def undo(section, rev):
    with LOCK:
        current = settings(start_worker=False)
        if section not in current:
            invalid("Cette section est inconnue.")
        if rev != current[section]["revision"]:
            raise PanelError(409, "stale", "Les réglages ont changé depuis leur lecture.")
        previous = _undo(_plugin(_config())).get(section)
        if previous is None or previous == current[section]["values"]:
            invalid("Il n’y a aucun réglage à annuler.")
        return save(section, rev, previous)


def apply_engine():
    with LOCK:
        plugin = _plugin(_config())
        if not _engine_file(plugin).parent.is_dir():
            raise PanelError(501, "unsupported", "Le moteur OMR est absent.")
        try:
            _restart_and_probe(UNITS[1], plugin["proxy_url"])
        except Exception:  # noqa: BLE001 - translate restart failures into a panel error
            raise PanelError(502, "restart_failed", "Le redémarrage du moteur a échoué.") from None
        return {"section": "engine", "settings": settings(start_worker=False)["engine"], "applied": True}
