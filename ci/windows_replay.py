"""Replay immutable OMR on a disposable hosted Windows runner; stdlib only."""

import argparse
import base64
import io
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

# Read the checked-out product's public checkpoint pins, never downloaded claims.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop_managed import CHECKPOINT as PUBLIC_CHECKPOINT
from desktop_managed import FILES as PUBLIC_MODEL_FILES
from desktop_managed import MAX_FILE as PUBLIC_MODEL_MAX_SIZE

try:
    from .windows_candidate import digest, verify
    from .windows_synthetic_backend import SyntheticBackend
    from .windows_webdriver import (
        HTTP,
        AutomationError,
        WebView,
        request_json,
        wait_for,
    )
except ImportError:  # Direct script entrypoint.
    from windows_candidate import digest, verify
    from windows_synthetic_backend import SyntheticBackend
    from windows_webdriver import HTTP, AutomationError, WebView, request_json, wait_for


def gateway(credentials, payload=None):
    endpoint = credentials["endpoint"]
    url = urlsplit(endpoint)
    require(
        url.scheme == "http"
        and url.hostname == "127.0.0.1"
        and url.port
        and url.path == "/v1"
        and not url.username
        and not url.password,
        "non_loopback_gateway",
    )
    request = urllib.request.Request(
        endpoint + ("/models" if payload is None else "/chat/completions"),
        None if payload is None else json.dumps(payload).encode(),
        {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + credentials["key"],
            "X-OMR-Session": "11111111-1111-4111-8111-111111111111",
        },
    )
    with HTTP.open(request, timeout=15) as response:
        return response.read()


def exercise_routes(view, backend, report=None):
    config = view.read("snapshot")["config"]
    connection = config["connections"][0]
    require(connection["url"] == backend.url + "/v1", "unexpected_upstream")
    credentials = view.read("credentials")  # Ephemeral; never returned or persisted.
    start = len(backend.models)
    cases = [
        ("economy-simple", "economy", "simple", "synthetic-small"),
        ("economy-complex", "economy", "COMPLEX", "synthetic-large"),
        ("balanced", "balanced", "simple", "synthetic-large"),
        ("quality", "quality", "simple", "synthetic-large"),
    ]
    routes = []
    for name, profile, task, expected in cases:
        reply = json.loads(
            gateway(
                credentials,
                {
                    "model": "omr/" + profile,
                    "messages": [
                        {"role": "user", "content": "SYNTHETIC-REQUEST-CANARY " + task}
                    ],
                },
            )
        )
        if report is not None:
            snapshot = view.read("snapshot")
            report["route_probe"] = {
                "case": name,
                "expected": expected,
                "observed": reply["model"]
                if reply["model"] in ("synthetic-small", "synthetic-large")
                else "unexpected_model",
                "models": [
                    {
                        key: model[key]
                        for key in ("upstream", "quality", "enabled", "protocols")
                    }
                    for model in connection["models"]
                ],
                "receipt": {
                    key: snapshot["receipts"][-1].get(key)
                    for key in (
                        "status",
                        "mode",
                        "required_quality",
                        "reason",
                        "model_observed",
                        "decision_usage",
                    )
                }
                if snapshot["receipts"]
                else None,
                "upstream_models": list(backend.models),
            }
        require(reply["model"] == expected, "wrong_" + name.replace("-", "_"))
        routes.append(name)
    decisions = backend.models[start:].count("synthetic-decider")
    require(decisions == 4, "missing_decider_calls")
    direct = f"direct/{connection['id']}/{connection['models'][0]['id']}"
    stream = gateway(
        credentials,
        {
            "model": direct,
            "stream": True,
            "messages": [{"role": "user", "content": "SYNTHETIC-REQUEST-CANARY"}],
        },
    )
    require(
        b"[DONE]" in stream and b"synthetic-small" in stream, "invalid_direct_stream"
    )
    require(
        backend.models[start:].count("synthetic-decider") == decisions,
        "direct_used_decider",
    )
    routes.append("direct-stream")
    wait_for(lambda: view.read("snapshot")["active"] == 0, "gateway_still_active")
    require(len(view.read("snapshot")["receipts"]) >= 5, "missing_receipts")
    return {
        "routes": routes,
        "decisions": decisions,
        "upstream_models": backend.models[start:],
    }


class ReplayError(ValueError):
    """A locally defined assertion code, never raw external exception text."""


def require(condition, code):
    if not condition:
        raise ReplayError(code)


LAST_MODEL = (
    "(//*[contains(concat(' ',normalize-space(@class),' '),' model ')])[last()]"
)


def save(view, step, revision, accepted):
    # Edits are saved automatically; prove both the new revision and its values.
    seen = {}

    def applied():
        snapshot = view.read("snapshot")
        seen.update(
            step=step,
            new_revision=snapshot["revision"] > revision,
            values=bool(accepted(snapshot["config"])),
            saved_label="Réglages enregistrés" in view.text(),
        )
        return seen["new_revision"] and seen["values"] and seen["saved_label"]

    try:
        wait_for(applied, "config_not_applied")
    except RuntimeError:
        view.last_action = {"kind": "save", **seen}
        raise


def configure(view, backend):
    view.expect_text("Moteur disponible")
    view.button("Passer la visite")
    view.page("État")
    view.button("Configurer OMR")
    view.expect_text("Brancher OMR, à votre rythme")
    require(not backend.models, "onboarding_sent_generation")
    view.fill("Nom de la connexion guidée", "API synthétique locale")
    view.fill("URL API du parcours guidé", backend.url + "/v1")
    view.fill("Modèle répondant · identifiant exact", "synthetic-small")
    view.select("Qualité déclarée du répondant", "1", option="1 · léger")
    view.button("Enregistrer le répondant")
    wait_for(
        lambda: len(view.read("snapshot")["config"]["connections"]) == 1,
        "respondent_not_saved",
    )
    view.button("Continuer en accès direct")
    view.page("Fournisseurs")
    view.open_details("synthetic-small", LAST_MODEL + "/..")
    revision = view.read("snapshot")["revision"]
    view.click(LAST_MODEL + "//label[contains(.,'Chat Completions')]//input")
    view.switch("Outils compatibles", LAST_MODEL)
    view.fill("Entrée · USD / M tokens", "1", LAST_MODEL)
    view.fill("Sortie · USD / M tokens", "2", LAST_MODEL)
    save(view, "respondent-model", revision, lambda c: c["connections"][0]["models"][0]["output_price"] == 2
         and c["connections"][0]["models"][0]["input_price"] == 1
         and c["connections"][0]["models"][0]["tools"]
         and "chat" in c["connections"][0]["models"][0]["protocols"])
    port = view.read("snapshot")["port"]
    view.button("Découvrir les modèles")
    view.expect_text("Modèles annoncés par l’API")
    require(not backend.models, "discovery_sent_generation")
    revision = view.read("snapshot")["revision"]
    view.click("//label[contains(@class,'catalogue-option')][span[normalize-space(.)='synthetic-large']]//button[@role='checkbox']")
    view.open_details("synthetic-large", LAST_MODEL + "/..")
    view.select("Qualité déclarée", "3", LAST_MODEL, option="3 · complexe")
    view.fill("Entrée · USD / M tokens", "10", LAST_MODEL)
    view.fill("Sortie · USD / M tokens", "20", LAST_MODEL)
    save(view, "catalogue-model", revision, lambda c: len(c["connections"][0]["models"]) == 2
         and c["connections"][0]["models"][1]["enabled"]
         and c["connections"][0]["models"][1]["quality"] == 3
         and c["connections"][0]["models"][1]["input_price"] == 10
         and c["connections"][0]["models"][1]["output_price"] == 20)
    require(view.read("snapshot")["port"] == port, "config_restarted_gateway")
    view.page("Profils & règles")
    connection = view.read("snapshot")["config"]["connections"][0]
    require(connection["transport"] == "pi-ai", "real_pi_ai_required")
    # Accents cross the shell-to-engine pipe on every save.
    require(connection["name"] == "API synthétique locale", "connection_name_mangled")
    require(
        {model["upstream"]: model["quality"] for model in connection["models"]}
        == {"synthetic-small": 1, "synthetic-large": 3},
        "fixture_model_qualities_not_declared",
    )
    revision = view.read("snapshot")["revision"]
    view.select("Mode du décideur", "server", option="Serveur existant · URL, dont Ollama")
    view.select("Connexion du décideur", connection["id"], option=f"{connection['name']} · {connection['url']}")
    view.fill("Identifiant exact du modèle de décision", "synthetic-decider")
    view.switch("J’autorise l’envoi")
    view.select("Modèle de référence", connection["models"][1]["id"], option=f"{connection['name']} / synthetic-large")
    save(view, "decider", revision, lambda c: c["decider"] is not None
         and c["decider"]["model"] == "synthetic-decider"
         and c["decider"]["connection"] == connection["id"]
         and c["decider"]["consent"]
         and c["baseline"] == connection["models"][1]["id"])


def inspect_gui(view):
    view.page("Consommation")
    view.button("Actualiser")
    view.open_details("Détail des tokens et des modèles")
    view.expect_text("synthetic-small")
    view.page("Inspecteur")
    wait_for(
        lambda: view.has(
            "//section[contains(concat(' ',normalize-space(@class),' '),' inspector-day ')]//button[contains(concat(' ',normalize-space(@class),' '),' receipt ')]"
        ),
        "inspector_receipts_missing",
    )
    view.click(
        "(//section[contains(concat(' ',normalize-space(@class),' '),' inspector-day ')]//button[contains(concat(' ',normalize-space(@class),' '),' receipt ')])[1]"
    )
    wait_for(lambda: view.has("//*[@role='dialog']"), "receipt_dialog_missing")
    require(
        not any(
            c in view.text()
            for c in ("SYNTHETIC-REQUEST-CANARY", "SYNTHETIC-RESPONSE-CANARY")
        ),
        "inspector_leaks_transcript",
    )
    view.click("//*[@role='dialog']//button[@aria-label='Fermer']")
    view.button("Exporter tous les reçus")
    view.expect_text("Reçus exportés")


def managed_inference(view, backend):
    view.page("Profils & règles")
    revision = view.read("snapshot")["revision"]
    view.select("Mode du décideur", "managed", option="Modèle ouvert géré par OMR")
    view.switch("J’autorise la classification locale")
    save(view, "managed-decider", revision, lambda c: c["decider"] is not None
         and c["decider"].get("mode") == "managed" and c["decider"]["consent"])
    view.switch("J’autorise le téléchargement")
    view.button("Télécharger et vérifier s1d1")
    wait_for(
        lambda: view.read("snapshot")["managed"]["status"] == "installed",
        "managed_download_failed",
        300,
    )
    view.button("Démarrer le modèle géré")
    wait_for(
        lambda: view.read("snapshot")["managed"]["status"] == "ready",
        "managed_start_failed",
        180,
    )
    checkpoint = view.read("snapshot")["managed"]["checkpoint"]
    credentials = view.read("credentials")
    decisions = []
    for task in (
        "What is the capital of France?",
        "Prove that the set of prime numbers is infinite.",
    ):
        before = len(view.read("snapshot")["receipts"])
        gateway(
            credentials,
            {"model": "omr/economy", "messages": [{"role": "user", "content": task}]},
        )
        wait_for(
            lambda before=before: len(view.read("snapshot")["receipts"]) > before,
            "managed_receipt_missing",
        )
        receipt = view.read("snapshot")["receipts"][-1]
        require(receipt["status"] == "completed", "managed_route_not_completed")
        usage = receipt["decision_usage"]
        require(
            receipt["required_quality"] in (1, 2, 3)
            and usage["input_tokens"] > 0
            and usage["output_tokens"] == 0,
            "real_managed_decision_required",
        )
        decisions.append(
            {"required_quality": receipt["required_quality"], "usage": usage}
        )
    require(
        [row["required_quality"] for row in decisions] == [1, 2],
        "managed_classifier_constant_or_wrong",
    )
    view.button("Arrêter le modèle géré")
    wait_for(
        lambda: not view.read("snapshot")["managed"]["running"], "managed_stop_failed"
    )
    view.button("Démarrer le modèle géré")
    wait_for(
        lambda: view.read("snapshot")["managed"]["status"] == "ready",
        "managed_restart_failed",
        180,
    )
    require(
        backend.models.count("synthetic-decider") == 4, "managed_used_remote_decider"
    )
    return {
        "inference": "real-local-cpu",
        "checkpoint": checkpoint,
        "respondent": "synthetic-loopback-pi-ai",
        "decisions": decisions,
        "stop_restart": "pass",
    }


def port_closed(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return False
    except OSError:
        return True


def lifecycle(view, native, report):
    report["phase"] = "native-close"
    observations = report["lifecycle"] = {}

    def observed(action):
        result = native(action)
        if action == "State":
            observations["last_state"] = result
        expected = observations.get("before_close", {}).get("identity")
        if action != "ExitState" and result.get("alive") and expected is not None:
            require(result.get("identity") == expected, "window_identity_changed")
        return result

    try:
        observations["before_close"] = observed("State")
        require(
            bool(observations["before_close"].get("identity")),
            "window_identity_required",
        )
        _lifecycle(view, observed, report)
    except Exception:  # Diagnostic failure must not mask the gesture.
        try:
            observations["failure_state"] = observed("State")
        except Exception as error:  # noqa: BLE001 -- preserve primary error.
            observations["failure_state_error"] = error_code(error)
        raise


def _lifecycle(view, native, report):
    credentials = view.read("credentials")
    port = urlsplit(credentials["endpoint"]).port
    report["phase"] = "native-close"
    native("Close")
    wait_for(
        lambda: (s := native("State"))["alive"] and not s["visible"],
        "window_not_hidden",
        fatal_errors=(ReplayError,),
    )
    report["lifecycle"]["after_close"] = report["lifecycle"]["last_state"]
    gateway(credentials)
    report["passes"].append("native-close")
    report["phase"] = "tray-reopen"
    native("Reopen")
    wait_for(
        lambda: native("State")["visible"],
        "tray_did_not_reopen",
        fatal_errors=(ReplayError,),
    )
    view.expect_text("Moteur disponible")
    report["passes"].append("tray-reopen")
    report["phase"] = "explicit-quit"
    view.button("Quitter OMR Desktop…")
    view.expect_text("Arrêter le moteur et quitter")
    try:
        view.button("Arrêter le moteur et quitter")
    except RuntimeError:
        # WebDriver may lose its target during this exact user action. Exit and
        # port checks below, not this exception, decide whether shutdown passed.
        pass

    def stopped():
        state = native("ExitState")
        return state if not state["alive"] and not state["processes"] else None

    state = wait_for(
        stopped, "app_or_sidecar_still_running", fatal_errors=(ReplayError,)
    )
    wait_for(lambda: port_closed(port), "gateway_still_listening")
    report["shutdown"] = state
    report["passes"].append("explicit-quit")


def verify_installed(root, row):
    paths = []
    for key, hash_key, names in (
        ("app_path", "app_sha256", ("omr-desktop.exe", "OMR Desktop.exe")),
        ("path", "sha256", ("omr-engine.exe",)),
    ):
        name = row[key]
        require(
            isinstance(name, str) and "\\" not in name and ":" not in name,
            "unsafe_installed_path",
        )
        relative = PurePosixPath(name)
        require(
            not relative.is_absolute()
            and ".." not in relative.parts
            and relative.name in names,
            "unsafe_installed_path",
        )
        path = Path(root).joinpath(*relative.parts)
        require(
            # Only links inside the install root matter: system ancestors may be links
            # (macOS /var -> /private/var) without letting a binary escape the root.
            path.is_file()
            and not any(
                p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)
            ),
            "missing_installed_binary",
        )
        require(
            path.resolve().is_relative_to(Path(root).resolve()), "installed_path_escape"
        )
        require(digest(path) == row[hash_key], "installed_hash_mismatch")
        paths.append(path)
    return tuple(paths)


def inspect_state(folders, forbidden=()):
    rows = []
    models_seen = set()
    model_directory_seen = False
    for folder in map(Path, folders):
        require(
            folder.name == "io.havesomecode.omr"
            and not folder.is_symlink()
            and not folder.is_junction(),
            "unsafe_state_directory",
        )
        for path in sorted(folder.rglob("*")):
            require(not path.is_symlink(), "state_symlink")
            if path.is_dir():
                require(not path.is_junction(), "state_symlink")
                if path.relative_to(folder).parts == ("models", PUBLIC_CHECKPOINT):
                    model_directory_seen = True
                continue
            relative = path.relative_to(folder)
            if relative.parts[0] == "models":
                require(
                    len(relative.parts) == 3
                    and relative.parts[1] == PUBLIC_CHECKPOINT
                    and path.name in PUBLIC_MODEL_FILES
                    and path.name not in models_seen,
                    "unexpected_checkpoint_file",
                )
                require(
                    path.is_file() and 0 < path.stat().st_size <= PUBLIC_MODEL_MAX_SIZE,
                    "invalid_checkpoint_file",
                )
                sha = digest(path)
                require(
                    sha == PUBLIC_MODEL_FILES[path.name], "checkpoint_hash_mismatch"
                )
                models_seen.add(path.name)
                rows.append(
                    {
                        "name": relative.as_posix(),
                        "kind": "verified-public-checkpoint",
                        "size": path.stat().st_size,
                        "sha256": sha,
                    }
                )
                continue
            if not path.is_file() or path.suffix not in (".json", ".jsonl"):
                continue
            require(path.stat().st_size <= 16 * 1024 * 1024, "state_file_too_large")
            content = path.read_text(encoding="utf-8")
            require(
                not any(
                    c in content
                    for c in (
                        "SYNTHETIC-REQUEST-CANARY",
                        "SYNTHETIC-RESPONSE-CANARY",
                        *forbidden,
                    )
                ),
                "persisted_transcript_or_key",
            )
            rows.append(
                {
                    "name": path.relative_to(folder).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": digest(path),
                }
            )
    require(
        not model_directory_seen or models_seen == set(PUBLIC_MODEL_FILES),
        "incomplete_public_checkpoint",
    )
    require(any(r["name"] == "config.json" for r in rows), "missing_config")
    require(
        any(r["name"].startswith("exports/omr-receipts-") for r in rows),
        "missing_export",
    )
    return rows


def validate_environment(env, system):
    required = {
        "GITHUB_ACTIONS": "true",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "RUNNER_OS": "Windows",
        "CI": "true",
    }
    if system != "Windows" or any(env.get(k) != v for k, v in required.items()):
        raise ReplayError("hosted_windows_required")
    if not env.get("RUNNER_TEMP") or not Path(env["RUNNER_TEMP"]).is_dir():
        raise ReplayError("runner_temp_required")


def validate_host(env, system, folders, processes):
    validate_environment(env, system)
    if len(folders) != 2 or any(
        Path(p).name != "io.havesomecode.omr" or Path(p).exists() for p in folders
    ):
        raise ReplayError("fresh_known_folders_required")
    if processes:
        raise ReplayError("preexisting_omr_process")


def child_environment():
    names = (
        "SystemRoot",
        "WINDIR",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "ProgramFiles",
        "ProgramFiles(x86)",
        "ProgramData",
        "COMSPEC",
    )
    env = {k: os.environ[k] for k in names if k in os.environ}
    if env.get("SystemRoot"):
        env["PATH"] = (
            str(Path(env["SystemRoot"]) / "System32") + os.pathsep + env["SystemRoot"]
        )
    return env


def native_action(root, action, app_pid=0, report=None, window_identity=None):
    try:
        result = subprocess.run(
            [
                "pwsh",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(Path(__file__).with_name("windows_native.ps1")),
                "-Action",
                action,
                "-Root",
                str(root),
                "-AppPid",
                str(app_pid),
                *(
                    ["-WindowIdentity", json.dumps(window_identity)]
                    if window_identity
                    else []
                ),
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        if report is not None:
            report.setdefault("native", {})[action] = {"error": "native_action_timeout"}
        raise ReplayError("native_action_timeout") from None
    try:
        data = json.loads(result.stdout.lstrip("\ufeff"))
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if report is not None:
        # Generated by our adapter: no window text, command lines or raw stderr.
        report.setdefault("native", {})[action] = data or {
            "error": "native_report_missing",
            "exit_code": result.returncode,
        }
    codes = (
        "exact_omr_tray_icon_not_exposed",
        "owned_omr_tray_menu_not_exposed",
        "tray_window_not_exposed",
        "tray_click_point_failed",
        "app_process_not_owned",
        "app_process_missing",
        "visible_app_window_missing",
        "native_close_failed",
        "omr_window_missing",
        "omr_window_ambiguous",
        "window_identity_changed",
        "window_identity_required",
        "window_marker_failed",
        "window_inventory_limit",
        "window_inventory_failed",
        "webview2_runtime_not_installed",
    )
    if result.returncode or data.get("error"):
        raise ReplayError(
            next(
                (c for c in codes if c == data.get("error") or c in result.stderr),
                "native_" + action.lower() + "_failed",
            )
        )
    require(bool(data), "native_report_missing")
    return data


def free_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def prepare_driver(root, runtime):
    version = runtime["version"]
    require(
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", version),
        "invalid_runtime_version",
    )
    url = f"https://msedgedriver.microsoft.com/{version}/edgedriver_win64.zip"
    # Only this unauthenticated Microsoft tool download may follow HTTPS redirects.
    download = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with download.open(url, timeout=60) as response:
        destination = urlsplit(response.geturl())
        require(
            destination.scheme == "https"
            and destination.hostname
            in (
                "msedgedriver.microsoft.com",
                "msedgedriver.azureedge.net",
                "msedgewebdriverstorage.blob.core.windows.net",
            ),
            "unexpected_driver_download_origin",
        )
        data = response.read(32 * 1024 * 1024 + 1)
    require(len(data) <= 32 * 1024 * 1024, "driver_archive_too_large")
    archive = root / "edgedriver.zip"
    archive.write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        entry = bundle.getinfo("msedgedriver.exe")
        require(entry.file_size <= 64 * 1024 * 1024, "driver_binary_too_large")
        driver = root / "msedgedriver.exe"
        driver.write_bytes(bundle.read(entry))
    return driver, {
        "version": version,
        "url": url,
        "archive_sha256": digest(archive),
        "driver_sha256": digest(driver),
        "runtime_sha256": digest(Path(runtime["folder"]) / "msedgewebview2.exe"),
    }


def error_code(error):
    code = str(error)
    return (
        code
        if isinstance(error, (ReplayError, AutomationError))
        and re.fullmatch(r"[a-z][a-z0-9_]{0,100}", code)
        else type(error).__name__
    )


def cleanup_step(report, stage, operation):
    """Collect secondary failures without replacing an in-flight primary error."""
    try:
        operation()
    except Exception as error:  # noqa: BLE001 -- each resource must still be handled.
        report.setdefault("cleanup_errors", []).append(
            {"stage": stage, "error": error_code(error)}
        )


def cleanup(native, driver_process, app_process, report):
    def stop_driver():
        if driver_process is not None:
            if driver_process.poll() is None:
                driver_process.terminate()
            driver_process.wait(timeout=10)

    def stop_owned():
        report["cleanup"] = native("Cleanup")
        require(report["cleanup"]["remaining"] == 0, "scoped_cleanup_incomplete")

    cleanup_step(report, "driver", stop_driver)
    cleanup_step(report, "native", stop_owned)
    if app_process is not None:
        cleanup_step(report, "app-wait", lambda: app_process.wait(timeout=10))


def perform(args, report):
    report["phase"] = "hosted-preflight"
    validate_environment(os.environ, platform.system())
    root = Path(
        tempfile.mkdtemp(prefix="omr-windows-replay-", dir=os.environ["RUNNER_TEMP"])
    ).resolve()
    (root / ".omr-replay-owner").write_text(
        f"{os.environ['GITHUB_RUN_ID']}:{os.environ['GITHUB_RUN_ATTEMPT']}",
        encoding="utf-8",
    )
    baseline = native_action(root, "Preflight")
    folders = list(map(Path, baseline["folders"]))
    validate_host(os.environ, platform.system(), folders, baseline["processes"])
    require(baseline["interactive"], "interactive_session_required")
    report["passes"].append("hosted-preflight")
    report["phase"] = "candidate-integrity"
    if args.manifest_sha256 is None or args.installer_sha256 is None:
        # Same-run mode: collection has already hash-verified the package;
        # source pin is GITHUB_SHA, not a claim read from the manifest.
        args.manifest_sha256 = digest(args.directory / "verification.json")
        packages = list(args.directory.glob("OMR-Desktop-*.exe"))
        require(len(packages) == 1, "one_installer_required")
        args.installer_sha256 = digest(packages[0])
    report["candidate"] = verify(
        args.directory, args.manifest_sha256, args.installer_sha256
    )
    manifest = json.loads(
        (args.directory / "verification.json").read_text(encoding="utf-8")
    )
    report["passes"].append("candidate-integrity")
    report["phase"] = "webview2-tooling"
    runtime = native_action(root, "Runtime")
    driver, report["tooling"] = prepare_driver(root, runtime)
    report["passes"].append("webview2-tooling")
    backend = SyntheticBackend()
    backend.start()
    driver_process = None
    app_process = None
    view = None
    installation_started = False
    try:
        report["phase"] = "install"
        installer = (args.directory / report["candidate"]["installer"]).resolve()
        install = root / "install"
        installation_started = True
        subprocess.run(
            [str(installer), "/S", f"/D={install}"],
            check=True,
            timeout=180,
            env=child_environment(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        embedded = manifest["packages"][0]["embedded_sidecar"]
        app, engine = verify_installed(install, embedded)
        report["installed"] = {
            "app_sha256": digest(app),
            "engine_sha256": digest(engine),
        }
        report["passes"].append("install")
        report["phase"] = "launch-real-webview"
        debug_port, driver_port = free_port(), free_port()
        env = child_environment()
        env.update(
            WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=runtime["folder"],
            WEBVIEW2_USER_DATA_FOLDER=str(root / "webview"),
            WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-address=127.0.0.1 --remote-debugging-port={debug_port}",
        )
        app_process = subprocess.Popen(
            [str(app)],
            env=env,
            cwd=install,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        window_identity = None

        def native(action):
            nonlocal window_identity
            result = native_action(
                root,
                action,
                app_process.pid,
                report=report,
                window_identity=window_identity,
            )
            if action != "ExitState" and result.get("alive"):
                require(bool(result.get("identity")), "window_identity_required")
                if window_identity is None:
                    window_identity = result["identity"]
                else:
                    require(
                        result["identity"] == window_identity, "window_identity_changed"
                    )
            return result

        wait_for(
            lambda: request_json(f"http://127.0.0.1:{debug_port}/json/version"),
            "webview_debug_endpoint_unavailable",
            45,
        )
        driver_process = subprocess.Popen(
            [str(driver), f"--port={driver_port}", "--allowed-ips=127.0.0.1"],
            env=child_environment(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wait_for(
            lambda: request_json(f"http://127.0.0.1:{driver_port}/status"),
            "webdriver_unavailable",
        )
        view = WebView(driver_port, debug_port)
        view.expect_text("Moteur disponible")
        args.report.parent.mkdir(parents=True, exist_ok=True)

        def screenshot(name):
            encoded = view.command("/screenshot")
            if isinstance(encoded, str):
                (args.report.parent / f"{name}.png").write_bytes(
                    base64.b64decode(encoded, validate=True)
                )

        screenshot("onboarding")
        ephemeral_key = view.read("credentials")["key"]
        report["initial_processes"] = native("State")
        require(
            report["initial_processes"]["alive"]
            and report["initial_processes"]["visible"],
            "visible_native_app_required",
        )
        require(
            any(
                p["name"] == "omr-engine.exe"
                for p in report["initial_processes"]["processes"]
            ),
            "installed_sidecar_required",
        )
        report["passes"].append("launch-real-webview")
        report["phase"] = "configure-dom"
        configure(view, backend)
        report["passes"].append("configure-dom")
        report["phase"] = "synthetic-gateway-routes"
        report["routing"] = exercise_routes(view, backend, report)
        report["passes"].append("synthetic-gateway-routes")
        report["phase"] = "inspect-dom-and-export"
        inspect_gui(view)
        report["passes"].append("inspect-dom-and-export")
        report["phase"] = "managed-local-inference"
        try:
            report["managed"] = managed_inference(view, backend)
            report["passes"].append("managed-local-inference")
            screenshot("managed-ready")
        except Exception as error:  # noqa: BLE001 - record any scope failure before continuing the replay
            report.setdefault("scope_errors", []).append(
                {"phase": "managed-local-inference", "error": error_code(error)}
            )
            report["managed_snapshot"] = view.read("snapshot")["managed"]
            screenshot("managed-failed")
        lifecycle(view, native, report)
        app_process.wait(timeout=5)
        report["phase"] = "targeted-state-files"
        report["state_files"] = inspect_state(folders, forbidden=(ephemeral_key,))
        report["passes"].append("targeted-state-files")
        require(not report.get("scope_errors"), "one_or_more_scopes_failed")
    except Exception:
        # Synthetic data only: the provider key is never displayed at this point.
        if view is not None and report["phase"] == "configure-dom":
            action = view.last_action
            try:
                screenshot("configure-failed")
            except (RuntimeError, OSError, ValueError):
                pass
            view.last_action = action
        raise
    finally:
        if view is not None:
            report["last_action"] = view.last_action
        cleanup_step(report, "backend", backend.close)
        if installation_started:
            cleanup(
                lambda action: native_action(root, action, report=report),
                driver_process,
                app_process,
                report,
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--installer-sha256")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    report = {
        "schema": 1,
        "gui": "failed",
        "passes": [],
        "phase": "entry",
        "harness_sha": os.environ.get("GITHUB_SHA"),
        "qualification_run": os.environ.get("GITHUB_RUN_ID"),
        "qualification_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
    }
    try:
        perform(args, report)
        require(not report.get("cleanup_errors"), "cleanup_failed")
        report["gui"] = "pass"
        report["phase"] = "complete"
    except Exception as error:  # noqa: BLE001 -- entrypoint always emits a failed, secret-free report.
        report["error"] = error_code(error)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Windows GUI replay: {report['gui']}; phase: {report['phase']}")
    return 0 if report["gui"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
