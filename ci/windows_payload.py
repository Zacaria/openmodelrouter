"""Inventory actual frozen Windows native dependencies; no Linux provenance inference."""

import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path
import sys

from PyInstaller.archive.readers import CArchiveReader


def inventory(engine):
    if sys.platform != "win32":
        raise ValueError("native Windows inventory required")
    archive = CArchiveReader(str(engine))
    names = list(archive.toc)
    required = (
        "desktop/provider-runtime/omr-pi.exe",
        "desktop/provider-runtime/runtime-build.json",
        "onnxruntime/capi/onnxruntime_pybind11_state.pyd",
    )
    normalized = {name.replace("\\", "/"): name for name in names}
    if not all(name in normalized for name in required):
        raise ValueError("incomplete frozen Windows runtime")
    natives = [name for name in names if name.endswith((".dll", ".pyd", ".node"))]
    if len([name for name in natives if name.endswith(".node")]) != 1:
        raise ValueError("expected exactly one pi-ai addon")
    if not any("numpy" in name.lower() and name.endswith(".pyd") for name in natives):
        raise ValueError("missing native NumPy")
    return {
        "schema": 1,
        "engine_sha256": hashlib.file_digest(engine.open("rb"), "sha256").hexdigest(),
        "packages": {
            name: metadata.version(name)
            for name in ("numpy", "tokenizers", "onnxruntime", "pyinstaller")
        },
        "runtime_build": json.loads(
            archive.extract(normalized["desktop/provider-runtime/runtime-build.json"])
        ),
        "native_files": [
            {
                "path": name.replace("\\", "/"),
                "sha256": hashlib.sha256(archive.extract(name)).hexdigest(),
            }
            for name in sorted(natives)
        ],
        "license_files": sorted(
            name.replace("\\", "/")
            for name in names
            if "license" in name.lower()
            or "copyright" in name.lower()
            or "notice" in name.lower()
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = inventory(args.engine)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Inventoried {len(result['native_files'])} Windows native dependencies")


if __name__ == "__main__":
    main()
