"""Pure helpers for the scripted SWE-bench conversation."""

import json
import re
import shlex
from datetime import datetime, timedelta
from pathlib import PurePosixPath

STEPS = ("discuss", "go", "error", "touch", "tests", "commit", "handoff")


def check_script(test_sh, check_dir):
    lines = []
    for line in test_sh.splitlines():
        s = line.strip()
        if s == "git clean -fd" or re.match(r"^(?:python(?:3)? -m )?pip install -e \.(?:\s|$)", s):
            continue
        if s == "cd ..":
            line = "cd " + shlex.quote(check_dir)
        lines.append(
            line.replace("/tests/config.json", check_dir + "/config.json")
            .replace("/logs/verifier", check_dir)
            .replace("/tmp/test_patch.diff", check_dir + "/test_patch.diff")
        )
    return "\n".join(lines) + "\n"


def test_files(test_sh):
    paths = set()
    for line in test_sh.splitlines():
        match = re.match(r"\s*git checkout [0-9a-f]{40}\s+(.+)", line)
        if match:
            paths.update(shlex.split(match.group(1)))
        match = re.match(r"diff --git a/(\S+) b/(\S+)", line)
        if match and match.group(1) == match.group(2):
            paths.add(match.group(1))
    return sorted(paths)


def wrapper_script(files, check_dir):
    q = shlex.quote
    names = " ".join(q(f) for f in files)
    d = q(check_dir)
    return f"""#!/bin/bash
cd /testbed || exit 1
files=({names})
existing=()
for f in "${{files[@]}}"; do [ -e "$f" ] || [ -L "$f" ] || continue; existing+=("$f"); done
tar -cf {d}/backup.tar --files-from /dev/null "${{existing[@]}}" || exit 1
index=$(git rev-parse --git-path index) || exit 1
if [ -f "$index" ]; then cp -p "$index" {d}/index.backup || exit 1; fi
restore() {{
  for f in "${{files[@]}}"; do rm -f -- "$f"; done
  tar -xf {d}/backup.tar -C /testbed
  if [ -f {d}/index.backup ]; then cp -p {d}/index.backup "$index"; else rm -f -- "$index"; fi
}}
trap restore EXIT
bash {d}/check.sh > {d}/out.txt 2>&1
cat {d}/reward.txt 2>/dev/null || true
"""


def excerpt(log, limit_lines=80, limit_chars=4000):
    lines = log.splitlines()
    for i, line in enumerate(lines):
        if (
            "parser.py" in line
            or "SWEBench results starts here" in line
            or "SWEBench results ends here" in line
            or "END_TEST_OUTPUT" in line
        ):
            lines = lines[:i]
            break
    for i, line in enumerate(lines):
        if re.search(r"^(?:FAIL|ERROR):|^_{3,} .* _{3,}$|Traceback|^E\s|^FAILED", line):
            lines = lines[i:]
            break
    else:
        lines = lines[-60:]
    return "\n".join(lines[:limit_lines])[:limit_chars]


def rename_candidate(diff_text, base_files):
    candidates = [[], []]
    path = None
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and path:
            p = PurePosixPath(path)
            if p.suffix != ".py" or "tests" in p.parts or p.name.startswith("test_"):
                continue
            for i, pattern in enumerate((r"^\+\s*(?:async\s+)?def\s+(\w+)\s*\(", r"^\+\s*(\w+)\s*=(?!=)")):
                m = re.match(pattern, line)
                if m:
                    name = m.group(1)
                    if (
                        len(name) >= 3
                        and not (name.startswith("__") and name.endswith("__"))
                        and name != "self"
                        and not re.search(r"\b" + re.escape(name) + r"\b", base_files.get(path, ""))
                    ):
                        candidates[i].append(name)
    if candidates[0]:
        name = candidates[0][0]
        return name, ("_" + name if not name.startswith("_") else name.lstrip("_") + "_impl")
    if candidates[1]:
        name = candidates[1][0]
        return name, name + "_value"
    return None


def rename_applied(old, new, files_now):
    """The new name is used and the old one survives only as an alias to it (`old = new`), e.g. a framework hook."""
    word = lambda name, text: bool(re.search(r"\b" + re.escape(name) + r"\b", text))
    alias = re.compile(r"\s*" + re.escape(old) + r"\s*=\s*" + re.escape(new) + r"\s*(#.*)?$")
    leftover = any(
        word(old, line) and not alias.fullmatch(line) and not line.strip().startswith("#")
        for s in files_now.values()
        for line in s.splitlines()
    )
    return not leftover and any(word(new, s) for s in files_now.values())


def comment_added(before, after):
    """A line added to the diff by the touch-up carries a comment (own line or inline)."""
    added = lambda diff: {l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")}
    return any("#" in line for line in added(after) - added(before))


def commit_coherent(subject, changed_paths, problem):
    subject = subject.strip()
    if len(subject) < 10 or subject.lower() in {
        "wip",
        "update",
        "fix",
        "fixes",
        "changes",
        "commit",
        "misc",
        "tmp",
        "test",
    }:
        return False
    # Stems, so `visibility` matches `set_visible()` and `axes` matches `axes3d.py`.
    words = lambda s: {w[:5] for w in re.findall(r"[a-z]+", s.lower()) if len(w) >= 4}
    return bool(words(subject) & words(problem + " " + " ".join(PurePosixPath(p).name for p in changed_paths)))


def events(jsonl):
    for line in jsonl.splitlines():
        try:
            event = json.loads(line)
            if isinstance(event, dict):
                yield event
        except (ValueError, TypeError):
            pass


def ran_tests(jsonl):
    return any(
        e.get("type") == "item.completed"
        and e.get("item", {}).get("type") == "command_execution"
        and re.search(
            r"pytest|runtests|unittest|tox|bin/test|manage\.py\s+test|sympy.*test|make\s+test",
            e["item"].get("command", ""),
            re.IGNORECASE,
        )
        for e in events(jsonl)
    )


def last_message(jsonl):
    return next(
        (
            e["item"].get("text", "")
            for e in reversed(list(events(jsonl)))
            if e.get("type") == "item.completed" and e.get("item", {}).get("type") == "agent_message"
        ),
        "",
    )


def thread_id(jsonl):
    return next((e.get("thread_id") for e in events(jsonl) if e.get("type") == "thread.started"), None)


def attribute(receipts, steps):
    parse = lambda s: datetime.fromisoformat(s)
    result = [[] for _ in steps]
    for receipt in receipts:
        try:
            start = parse(receipt["ts"]) - timedelta(milliseconds=receipt.get("elapsed_ms") or 0)
            for i, step in enumerate(steps):
                if parse(step["started_at"]) <= start <= parse(step["ended_at"]):
                    result[i].append(receipt)
                    break
        except (KeyError, ValueError, TypeError):
            continue
    return result
