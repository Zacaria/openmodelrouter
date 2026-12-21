"""Check independently pinned Windows candidate bytes; does not install or launch."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

TARGET = "x86_64-pc-windows-msvc"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(directory, manifest_sha256, installer_sha256, source_sha=None):
    source_sha = (
        source_sha
        or os.environ.get("OMR_CANDIDATE_SOURCE")
        or os.environ.get("GITHUB_SHA", "")
    )
    require(bool(re.fullmatch(r"[0-9a-f]{40}", source_sha)), "missing exact source pin")
    directory = Path(directory)
    require(
        all(
            re.fullmatch(r"[0-9a-f]{64}", h)
            for h in (manifest_sha256, installer_sha256)
        ),
        "invalid hash",
    )
    manifest = directory / "verification.json"
    require(manifest.is_file() and not manifest.is_symlink(), "missing manifest")
    require(digest(manifest) == manifest_sha256, "manifest hash mismatch")
    report = json.loads(manifest.read_text(encoding="utf-8"))
    require(
        report["schema"] == 1
        and report["source_sha"] == source_sha
        and report["target"] == TARGET,
        "wrong source or target",
    )
    version = report["version"]
    require(
        isinstance(version, str)
        and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version),
        "invalid version",
    )
    rows = report["packages"]
    require(isinstance(rows, list) and len(rows) == 1, "expected exactly one installer")
    row = rows[0]
    name = f"OMR-Desktop-{version}-{TARGET}.exe"
    require(row["name"] == name, "unexpected installer name")
    require(
        row["sha256"] == installer_sha256, "installer hash differs from independent pin"
    )
    sums = directory / "SHA256SUMS"
    require(sums.is_file() and not sums.is_symlink(), "missing checksum index")
    require(
        sums.read_text(encoding="utf-8") == f"{installer_sha256}  {name}\n",
        "checksum index mismatch",
    )
    package = directory / name
    require(package.is_file() and not package.is_symlink(), "missing installer")
    require(
        type(row["size"]) is int
        and package.stat().st_size == row["size"]
        and digest(package) == installer_sha256,
        "installer size or hash mismatch",
    )
    require(row["embedded_sidecar"]["ipc"] == "pass", "sidecar IPC not verified")
    return {
        "source_sha": source_sha,
        "target": TARGET,
        "manifest_sha256": manifest_sha256,
        "installer_sha256": installer_sha256,
        "installer": name,
        "gui": "not-tested",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--installer-sha256", required=True)
    args = parser.parse_args()
    try:
        result = verify(args.directory, args.manifest_sha256, args.installer_sha256)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(1, f"Candidate verification failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
