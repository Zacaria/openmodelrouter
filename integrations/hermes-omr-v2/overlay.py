#!/usr/bin/env python3
import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def build(
    out: Path,
    mode: str,
    threshold: int,
    local_base_url: str | None,
    local_model: str | None,
    delegation_policy: str = "balanced",
):
    if bool(local_base_url) != bool(local_model):
        raise ValueError("Specify both --local-base-url and --local-model")
    if threshold < 1:
        raise ValueError("Threshold must be positive")
    source = (ROOT / "bench/hermes-mirror/home/config.yaml").read_text(encoding="utf-8")
    enabled = mode != "delegation-only"
    delegation = mode != "buffer-only"
    if source.count("    - bench-usage") != 1 or source.count("  cli: [") != 1:
        raise ValueError("Baseline plugin or CLI toolset format changed")
    settings = {
        "buffer_enabled": enabled,
        "delegation_enabled": delegation,
        "threshold_chars": threshold,
        "delegation_policy": delegation_policy,
    }
    source = source.replace(
        "    - bench-usage",
        "    - bench-usage\n    - omr-v2\n  entries:\n    omr-v2:\n      settings: " + json.dumps(settings),
    )
    if enabled:
        source = source.replace("  cli: [", "  cli: [omr_v2, ")
    if delegation:
        child_toolsets = ["file", "terminal", "omr_v2"] if enabled else ["file", "terminal"]
        specs = (
            (
                "scout",
                "Read-only code search, reading files/rules, diagnostic and log triage, isolated checks (cheap and fast).",
                "Read-only scout. Never edit files. Inspect the requested files or run read-only commands, then return a concise factual answer with exact filenames, function names, IDs and numbers.",
            ),
            (
                "fast",
                "Bounded small edits, targeted test runs, quick formatting (cheap and fast).",
                "Perform only the requested bounded edit or check, verify it, and report the exact result concisely.",
            ),
            ("deep", "Complex multi-file analysis or escalation when scout/fast is insufficient.", None),
        )
        routes = []
        for name, desc, instructions in specs:
            local = bool(local_base_url and name != "deep")
            route = {
                "name": name,
                "description": desc,
                "model": local_model
                if local
                else ("claude-sonnet-5-6[1m]" if name == "deep" else "claude-haiku-5-5[1m]"),
                "reasoning_effort": "medium" if name == "deep" else "low",
                "toolsets": child_toolsets,
            }
            if instructions:
                route["instructions"] = instructions
            route["base_url" if local else "provider"] = (
                local_base_url if local else "claude-subscription-directsdk-experimental"
            )
            routes.append(route)
        source += (
            "\ndelegation: "
            + json.dumps({"backend": "omr_v2", "backends": {"omr_v2": {"routes": routes, "default_route": "auto"}}})
            + "\n"
        )
    target = out / "plugins" / "omr-v2"
    if target.exists() or (out / "config.yaml").exists():
        raise FileExistsError("Overlay target already exists")
    target.mkdir(parents=True)
    for name in ("__init__.py", "plugin.yaml"):
        shutil.copy2(Path(__file__).parent / name, target / name)
    shutil.copytree(ROOT / "omr_v2", target / "omr_v2", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (out / "config.yaml").write_text(source, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Build a Hermes mirror overlay")
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--mode", choices=("full", "buffer-only", "delegation-only"), default="full")
    parser.add_argument("--threshold", type=int, default=2500)
    parser.add_argument("--delegation-policy", choices=("balanced", "proactive"), default="balanced")
    parser.add_argument("--local-base-url")
    parser.add_argument("--local-model")
    args = parser.parse_args()
    try:
        build(args.out_dir, args.mode, args.threshold, args.local_base_url, args.local_model, args.delegation_policy)
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
