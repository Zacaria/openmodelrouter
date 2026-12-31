"""Codex Stop hook: show the model and effort OMR chose, when the choice changes.

Reads OMR's local receipts only (no network, no transcript) and stays silent on any error,
so a stopped OMR never blocks Codex. Usage: omr_model_label.py [receipts.jsonl]
"""

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if not event.get("model", "").startswith("omr/"):
        return
    session = hashlib.sha256(event["session_id"].encode("utf-8")).hexdigest()[:16]
    if len(sys.argv) > 1:
        receipts = Path(sys.argv[1])
    elif sys.platform == "darwin":
        receipts = Path.home() / "Library" / "Application Support" / "io.havesomecode.omr" / "receipts.jsonl"
    else:
        receipts = (
            Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
            / "io.havesomecode.omr"
            / "receipts.jsonl"
        )
    if not receipts.is_file():
        return
    state_path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "omr-model-label.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or any(not isinstance(v, list) or len(v) != 2 for v in state.values()):
            state = {}
    except (OSError, ValueError, UnicodeError):
        state = {}
    previous = state.get(session, [None, None])
    deadline = time.monotonic() + 1.0
    # The engine may atomically publish this turn's receipt just after Stop fires.
    time.sleep(0.1)
    while time.monotonic() < deadline:
        with receipts.open("rb") as f:
            size = f.seek(0, 2)
            offset = max(0, size - 2 * 1024 * 1024)
            f.seek(offset)
            if offset:
                f.readline()
            lines = f.read().splitlines()
        row = None
        for line in reversed(lines):
            if session.encode("ascii") not in line:
                continue
            try:
                candidate = json.loads(line.decode("utf-8"))
                if candidate.get("session") == session and candidate.get("status") == "completed":
                    row = candidate
                    break
            except (ValueError, UnicodeError, AttributeError):
                continue
        if row and row.get("request_id") and row["request_id"] != previous[0]:
            model, effort = row["model_requested"], row.get("effort_transmitted")
            label = model if effort is None else model + " · " + effort
            state.pop(session, None)
            state[session] = [row["request_id"], label]
            state = dict(list(state.items())[-200:])
            try:
                state_path.parent.mkdir(parents=True, exist_ok=True)
                name = None
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="w", encoding="utf-8", dir=str(state_path.parent), delete=False
                    ) as f:
                        name = f.name
                        json.dump(state, f)
                    os.replace(name, state_path)
                    name = None
                finally:
                    if name is not None:
                        os.unlink(name)
            except Exception:  # noqa: BLE001, S110 - state persistence must not prevent the label
                pass
            if label != previous[1]:
                print(json.dumps({"systemMessage": label}))
            return
        time.sleep(min(0.05, max(0, deadline - time.monotonic())))


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # noqa: BLE001, S110 - this stop hook must never block Codex
        pass
