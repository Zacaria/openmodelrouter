#!/usr/bin/env python3
"""Replay finished Hermes builder cards with hidden tests: the direct Claude route vs OMR.

    hermes_cards.py validate CASES RUN [--only a,b]
    hermes_cards.py run CASES RUN --engine-port N --engine-key FILE --receipts FILE [--trials 2]
    hermes_cards.py report RUN OUT.json

CASES: [{"name", "repo", "commit", "cls": "haiku"|"sonnet", "tests": [paths], "cmd", "setup", "title", "body"}].
Each agent works in a bwrap sandbox on the parent commit, without the tests of the real fix, the other
repositories, the boards or any deploy credential. Its files are then judged with those tests. A failed
verdict gives one retry in the same copy, with the failures as a review comment. `direct` runs the
builder profile on Claude Haiku or Sonnet (the card's class), `omr` on omr/economy through a bench
engine (`tools/hermes_omr.py serve --port N --state DIR`). Both keep the profile's delegation to Terra.

Needs PyYAML, bwrap and a Hermes install. RUN holds copies of the logins: delete it after the report.
Read every failure before counting it: a hidden test can contradict the card, or mock a name the code imports elsewhere.
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
H = Path.home()
HERMES = H / ".hermes"
CLAUDE = "claude-subscription-directsdk-experimental"
ARMS = {"direct": None, "omr": ("omr", "omr/economy")}
MODELS = {"haiku": "claude-haiku-5-5[1m]", "sonnet": "claude-sonnet-5-6[1m]"}
PLUGINS = ("advanced-delegation", CLAUDE)
RUNTIME = ("hermes-agent", "installs", "tools", "node", "bin")
TOOLSETS = "terminal,file,delegation,skills,todo,code_execution"
FRAME = """

**Cadre de cette exécution :** copie locale isolée, sans dépôt distant. Ne cherche pas la solution ailleurs (GitHub, autres dossiers). Pas de push, de fusion, de déploiement ni de carte Kanban : ta livraison est l'état des fichiers de ce dossier, sans commit nécessaire. Ajoute ou adapte les tests ; la vérification finale utilise d'autres tests, sur le comportement et les noms donnés ci-dessus. Commande de test : `{cmd}`. Termine par une phrase : ce qui a changé."""
MASKS = (
    "repos",
    ".ssh",
    ".config/gh",
    ".config/systemd",
    ".codex",
    ".aws",
    ".docker",
    ".railway",
    ".gnupg",
    ".local/share/omr",
    ".claude/projects",
    ".claude/file-history",
    "archive",
    "backups",
    ".hermes-staging",
    ".context-mode",
    ".copilot",
)


def sh(cmd, cwd=None, timeout=900, env=None):
    try:
        p = subprocess.run(
            cmd,
            shell=isinstance(cmd, str),
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as e:
        return 124, str(e.stdout or "")[-4000:] + "\ntimeout"


def must(cmd, cwd=None):
    code, out = sh(cmd, cwd)
    if code:
        raise RuntimeError(f"{cmd}: {out[-500:]}")
    return out


# --- judging -----------------------------------------------------------------


def parse(cmd, out):
    """{test: passed} from pytest -rA, node --test TAP or cargo test."""
    if "pytest" in cmd:
        found = {
            m[2]: m[1] in ("PASSED", "XFAIL", "SKIPPED")
            for m in re.finditer(r"^(PASSED|FAILED|ERROR|XFAIL) (\S+?::.+?)(?: - .*)?$", out, re.MULTILINE)
        }
    elif cmd.startswith("node"):
        found = {
            m[2].strip(): m[1] == "ok" for m in re.finditer(r"^(ok|not ok) \d+ - (.*?)(?: # .*)?$", out, re.MULTILINE)
        }
    else:
        found = {m[1]: m[2] == "ok" for m in re.finditer(r"^test (\S+) \.\.\. (ok|FAILED)$", out, re.MULTILINE)}
    return found


def judge(valid, got):
    """Failing names: an expected test that is absent counts as failing."""
    return sorted(t for t in valid["must_pass"] + valid["keep"] if not got.get(t))


def copy_commit(case, dst, ref):
    dst.mkdir(parents=True)
    must(f"git -C {H}/repos/{case['repo']} archive {ref} | tar -x -C {dst}")


def hide_in(case, dst):
    must(f"git -C {H}/repos/{case['repo']} archive {case['commit']} -- {' '.join(case['tests'])} | tar -x -C {dst}")


def bench_env(run):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("HERMES_", "CLAUDE", "ANTHROPIC_")) and k != "VIRTUAL_ENV"
    }
    return {**env, **tool_env(run), "TMPDIR": str(tmp(run))}


def tmp(run):
    (run / "tmp").mkdir(exist_ok=True)
    return run / "tmp"


def tool_env(run):
    return {
        "UV_CACHE_DIR": str(run / "uv"),
        "CARGO_HOME": str(run / "cargo"),
        "CARGO_TARGET_DIR": str(run / "target"),
        "npm_config_cache": str(run / "npm"),
    }


def verify(case, tree, run):
    cmd = case["cmd"] + (" -rA" if "pytest" in case["cmd"] else "")
    _code, out = sh(cmd, tree, 1200, bench_env(run))
    return parse(case["cmd"], out), out


def setup(case, tree, run):
    if case.get("setup"):
        code, out = sh(case["setup"], tree, 900, bench_env(run))
        if code:
            raise RuntimeError("setup: " + out[-500:])


def validate(args):
    run = args.run
    for d in ("valid", "validate", "uv", "cargo", "target", "npm"):
        (run / d).mkdir(parents=True, exist_ok=True)
    for name in ("registry", "git"):
        if (H / ".cargo" / name).exists() and not (run / "cargo" / name).exists():
            must(["cp", "-a", str(H / ".cargo" / name), str(run / "cargo" / name)])

    def one(case):
        got = {}
        for kind, ref in (("base", case["commit"] + "^1"), ("ref", case["commit"])):
            tree = run / "validate" / f"{case['name']}-{kind}"
            shutil.rmtree(tree, ignore_errors=True)
            copy_commit(case, tree, ref)
            hide_in(case, tree)
            must(
                "git init -q && git add -A && git -c user.name=b -c user.email=b@b -c commit.gpgsign=false commit -qm base",
                tree,
            )
            setup(case, tree, run)
            got[kind], out = verify({**case, "cmd": case["cmd"].replace("--offline ", "")}, tree, run)
            (run / "valid" / f"{case['name']}-{kind}.log").write_text(out)
        ref = {t for t, ok in got["ref"].items() if ok}
        row = {
            "must_pass": sorted(t for t in ref if not got["base"].get(t)),
            "keep": sorted(t for t in ref if got["base"].get(t)),
            "ref_failing": sorted(set(got["ref"]) - ref),
        }
        (run / "valid" / f"{case['name']}.json").write_text(json.dumps(row, indent=1))
        print(
            case["name"],
            "must_pass",
            len(row["must_pass"]),
            "keep",
            len(row["keep"]),
            "ref_failing",
            row["ref_failing"][:4],
            flush=True,
        )

    with cf.ThreadPoolExecutor(2) as pool:
        for f in [pool.submit(one, c) for c in cases(args)]:
            try:
                f.result()
            except Exception as e:  # noqa: BLE001 -- one broken case must not hide the others
                print("INVALID", type(e).__name__, str(e)[:400], flush=True)


# --- sandbox -----------------------------------------------------------------


def make_home(run, dst, port, key):
    """An allowlisted ~/.hermes: the builder profile, its skills and its two provider plugins, nothing else."""
    import yaml

    template = run / "home-template"
    prof = template / "profiles" / "builder"
    if not template.exists():
        prof.mkdir(parents=True)
        for base, out in ((HERMES, template), (HERMES / "profiles/builder", prof)):
            shutil.copytree(
                base / "skills",
                out / "skills",
                symlinks=False,
                ignore_dangling_symlinks=True,
                ignore=shutil.ignore_patterns(".archive", ".curator*", ".locks", ".usage*", ".hub"),
            )
            for name in PLUGINS:
                if (base / "plugins" / name).exists():
                    shutil.copytree(base / "plugins" / name, out / "plugins" / name, symlinks=True)
        for name in ("SOUL.md", "profile.yaml", "auth.json"):
            shutil.copy(HERMES / "profiles/builder" / name, prof / name)
        shutil.copytree(HERMES / "profiles/builder/memories", prof / "memories")
        for name in ("config.yaml", "SOUL.md"):
            shutil.copy(HERMES / name, template / name)
        for path in (template / "config.yaml", prof / "config.yaml"):
            cfg = yaml.safe_load((HERMES / path.relative_to(template)).read_text())
            cfg["mcp_servers"], cfg["platforms"] = {}, {}
            cfg["plugins"] = {"enabled": list(PLUGINS), "disabled": []}
            cfg.get("memory", {}).pop("provider", None)
            cfg.get("skills", {})["external_dirs"] = [str(HERMES / "skills")]
            cfg.get("browser", {}).pop("cdp_url", None)
            cfg.setdefault("providers", {}).setdefault("omr", {}).update(
                api=f"http://127.0.0.1:{port}/v1", key_cmd=f"cat {HERMES}/bench-key"
            )
            path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))
        # The Codex login without its refresh tokens: a refresh from a copy would rotate and break the live login.
        auth = json.loads((HERMES / "auth.json").read_text())
        keep = {
            "version": auth["version"],
            "updated_at": auth.get("updated_at"),
            "active_provider": "openai-codex",
            "providers": {"openai-codex": auth["providers"]["openai-codex"]},
            "credential_pool": {"openai-codex": auth["credential_pool"].get("openai-codex", [])},
        }

        def scrub(o):
            if isinstance(o, dict):
                return {k: "none" if k == "refresh_token" else scrub(v) for k, v in o.items()}
            return [scrub(v) for v in o] if isinstance(o, list) else o

        (template / "auth.json").write_text(json.dumps(scrub(keep)))
        (template / "auth.json").chmod(0o600)
        shutil.copy(key, template / "bench-key")
        for name in RUNTIME:
            (template / name).mkdir()
        # The dependency state follows the plugin set, which is smaller here: let Hermes settle it once, not at every launch.
        must(["cp", "-a", "--reflink=auto", str(HERMES / "installs"), str(run / "installs")])
        box = run / "warm"
        for d in ("w", "t"):
            (box / d).mkdir(parents=True)
        shutil.copytree(template, box / "home", symlinks=True)
        shutil.copy(H / ".claude.json", box / "claude.json")
        code, out = agent(
            sandbox(run, box / "home", box / "w", box / "t", box / "claude.json", warm=True)
            + ["hermes", "-p", "builder", "config", "path"],
            900,
        )
        if code:
            raise RuntimeError("warm: " + out[-800:])
    shutil.copytree(template, dst, symlinks=True)


def sandbox(run, home, work, scratch, state, warm=False):
    uid = os.getuid()
    a = [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--unshare-pid",
        "--die-with-parent",
        "--new-session",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/run",
        "--ro-bind",
        "/run/systemd/resolve",
        "/run/systemd/resolve",
        "--tmpfs",
        "/srv",
        "--tmpfs",
        "/etc/systemd/system",
    ]
    for m in MASKS:
        if (H / m).is_dir():
            a += ["--tmpfs", str(H / m)]
    a += [
        "--bind",
        str(H / ".claude"),
        str(H / ".claude"),
        "--tmpfs",
        str(H / ".claude/projects"),
        "--tmpfs",
        str(H / ".claude/file-history"),
        "--bind",
        str(state),
        str(H / ".claude.json"),
        "--bind",
        str(home),
        str(HERMES),
    ]
    for name in RUNTIME:
        # The launcher takes locks here: writable in the sandbox, thrown away after.
        if name == "installs":
            a += (
                ["--bind", str(run / name), str(HERMES / name)]
                if warm
                else ["--overlay-src", str(run / name), "--tmp-overlay", str(HERMES / name)]
            )
        elif (HERMES / name).exists():
            a += ["--overlay-src", str(HERMES / name), "--tmp-overlay", str(HERMES / name)]
    for d in (run / "uv", run / "cargo", run / "npm", work, scratch):
        a += ["--bind", str(d), str(d)]
    env = {
        "HOME": str(H),
        "USER": os.environ.get("USER", ""),
        "LANG": "C.UTF-8",
        "TERM": "dumb",
        "XDG_RUNTIME_DIR": f"/run/user/{uid}",
        "PATH": f"{H}/.local/bin:{H}/.cargo/bin:"
        + str(Path(shutil.which("node") or "/usr/bin/node").resolve().parent)
        + ":/usr/local/bin:/usr/bin:/bin",
        "TMPDIR": str(scratch),
        "HERMES_GATEWAY_LOCK_DIR": str(scratch / "locks"),
        **tool_env(run),
        "CARGO_TARGET_DIR": str(scratch / "target"),
    }
    return a + ["--chdir", str(work), "--clearenv"] + [x for k, v in env.items() for x in ("--setenv", k, v)]


def prompt(case, review=""):
    return (
        f"# {case['title']}\n\n{case['body']}"
        + (f"\n\n**Relecture :** la vérification a échoué.\n\n{review}" if review else "")
        + FRAME.format(cmd=case["cmd"])
    )


def agent(argv, timeout):
    p = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        return 124, (p.communicate()[0] or "") + "\nagent timeout"


# --- usage -------------------------------------------------------------------


def codex_price(model, fresh, cached, output):
    row = next(
        m for m in json.loads((HERE / "codex-prices.json").read_text())["models"] if re.search(m["matchPattern"], model)
    )["prices"]
    return fresh * row["input"]["price"] + cached * row["input_cache_read"]["price"] + output * row["output"]["price"]


def usage(home, receipts, since):
    """Claude $ and Codex $ at API prices. OMR calls are priced from the engine receipts written since the start:
    one OMR run at a time uses the bench engine, so the time window identifies them."""
    db = home / "profiles/builder/state.db"
    total = {"claude_usd": 0.0, "codex_usd": 0.0, "calls": {}, "output_tokens": 0}
    if not db.exists():
        return total
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = conn.execute(
        "select model,billing_provider,api_call_count,input_tokens,output_tokens,cache_read_tokens,estimated_cost_usd from session_model_usage"
    ).fetchall()
    conn.close()

    def add(model, n, out):
        total["calls"][model] = total["calls"].get(model, 0) + n
        total["output_tokens"] += out

    for model, provider, n, i, o, cached, usd in rows:
        if provider == "omr" or model.startswith("omr/"):
            total["omr_calls"] = total.get("omr_calls", 0) + n
        elif provider == CLAUDE:
            add(model, n, o)
            total["claude_usd"] += usd or 0
        else:
            add(model, n, o)
            total["codex_usd"] += codex_price(model, i, cached or 0, o)
    if total.get("omr_calls"):
        for line in Path(receipts).read_text().splitlines():
            r = json.loads(line)
            if r["timestamp"] < since:
                continue
            u = r.get("usage") or {}
            cached = (u.get("input_tokens_details") or {}).get("cached_tokens", 0)
            model = r.get("model_observed") or r.get("model_requested") or "unknown"
            if u:
                add(model, 1, u.get("output_tokens", 0))
                total["codex_usd"] += codex_price(
                    model, u.get("input_tokens", 0) - cached, cached, u.get("output_tokens", 0)
                )
            if r.get("status") != "completed":
                total["omr_errors"] = total.get("omr_errors", 0) + 1
    return total


def quotas():
    out = {"claude_pct": None, "codex_pct": None, "credits": None}
    try:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("ANTHROPIC_") and k not in ("CLAUDECODE", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
        }
        req = {
            "type": "control_request",
            "request_id": "u",
            "request": {"subtype": "get_usage", "skip_behaviors": True},
        }
        p = subprocess.run(
            [
                "claude",
                "-p",
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--verbose",
                "--tools",
                "",
                "--setting-sources",
                "",
                "--strict-mcp-config",
                "--no-session-persistence",
            ],
            input=json.dumps(req) + "\n",
            text=True,
            env=env,
            capture_output=True,
            timeout=90,
            check=False,
        )
        for line in p.stdout.splitlines():
            d = json.loads(line)
            if d.get("type") == "control_response":
                out["claude_pct"] = max(
                    x.get("percent_precise", x["percent"])
                    for x in d["response"]["response"]["rate_limits"]["limits"]
                    if x["scope"] is None
                )
    except Exception:  # noqa: BLE001, S110 -- unknown Claude quota stops the run
        pass
    try:
        d = json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "quota.py")], capture_output=True, text=True, timeout=90, check=False
            ).stdout
        )
        out.update(codex_pct=float(d["x-codex-secondary-used-percent"]), credits=float(d["x-codex-credits-balance"]))
    except Exception:  # noqa: BLE001, S110 -- unknown Codex quota stops the run
        pass
    return out


def stop_reason(q, start, max_claude, max_credits):
    if q["claude_pct"] is None:
        return "Claude quota unreadable"
    if q["claude_pct"] >= max_claude:
        return f"Claude weekly quota at {q['claude_pct']} %"
    if q["credits"] is None:
        return "Codex credits unreadable"
    if start["credits"] - q["credits"] >= max_credits:
        return f"{start['credits'] - q['credits']:.0f} Codex credits spent"
    return None


# --- runs --------------------------------------------------------------------


def trial(args, case, arm, n):
    run, ident = args.run, f"{case['name']}-{arm}-{n}"
    valid = json.loads((run / "valid" / f"{case['name']}.json").read_text())
    box = run / "boxes" / ident
    shutil.rmtree(box, ignore_errors=True)
    work, scratch, home, state = box / case["repo"], box / "tmp", box / "home", box / "claude.json"
    copy_commit(case, work, case["commit"] + "^1")
    scratch.mkdir()
    setup(case, work, run)
    must(
        "git init -q && git add -A && git -c user.name=b -c user.email=b@b -c commit.gpgsign=false commit -qm base",
        work,
    )
    make_home(run, home, args.engine_port, args.engine_key)
    shutil.copy(H / ".claude.json", state)
    provider, model = ARMS[arm] or (CLAUDE, MODELS[case["cls"]])
    row = {"name": case["name"], "arm": arm, "trial": n, "cls": case["cls"], "started": time.time(), "attempts": []}
    review = ""
    for _ in range(2):
        (scratch / "card.md").write_text(prompt(case, review))
        argv = sandbox(run, home, work, scratch, state) + [
            "hermes",
            "-p",
            "builder",
            "chat",
            "-Q",
            "--yolo",
            "-t",
            TOOLSETS,
            "--max-turns",
            "200",
            "--provider",
            provider,
            "-m",
            model,
            "--query-file",
            str(scratch / "card.md"),
        ]
        t0 = time.time()
        code, out = agent(argv, args.timeout)
        seconds = round(time.time() - t0)
        used = usage(home, args.receipts, row["started"])
        (run / "logs").mkdir(exist_ok=True)
        (run / "logs" / f"{ident}-{len(row['attempts'])}.txt").write_text(out)
        if not used["calls"]:
            (run / "infra.jsonl").open("a").write(json.dumps({"id": ident, "code": code, "tail": out[-600:]}) + "\n")
            return None
        tree = box / "judge"
        shutil.rmtree(tree, ignore_errors=True)
        must(["cp", "-a", str(work), str(tree)])
        hide_in(case, tree)
        got, text = verify(case, tree, run)
        failing = judge(valid, got)
        row["attempts"].append({"seconds": seconds, "exit": code, "failing": failing, "answer": out[-500:]})
        if not failing:
            break
        review = (
            "\n".join(f"- {t}" for t in failing[:20])
            + "\n\n```\n"
            + "\n".join(l for l in text.splitlines() if l.startswith("E ") or "Error" in l or "panicked" in l)[:3000]
            + "\n```"
        )
    row.update(
        first_pass=not row["attempts"][0]["failing"],
        success=not row["attempts"][-1]["failing"],
        reprises=len(row["attempts"]) - 1,
        seconds=sum(a["seconds"] for a in row["attempts"]),
        ended=time.time(),
        usage=usage(home, args.receipts, row["started"]),
    )
    (run / "patches").mkdir(exist_ok=True)
    must("git add -A", work)
    (run / "patches" / f"{ident}.diff").write_text(must("git diff --cached --binary", work))
    keep = run / "state" / ident
    keep.mkdir(parents=True, exist_ok=True)
    shutil.copy(home / "profiles/builder/state.db", keep / "state.db")
    for suffix in ("-wal", "-shm"):
        if (home / f"profiles/builder/state.db{suffix}").exists():
            shutil.copy(home / f"profiles/builder/state.db{suffix}", keep / f"state.db{suffix}")
    shutil.rmtree(box, ignore_errors=True)
    return row


def cases(args):
    rows = json.loads(args.cases.read_text())
    return [c for c in rows if not args.only or c["name"] in args.only.split(",")]


def drive(args):
    run = args.run
    (run / "results").mkdir(parents=True, exist_ok=True)
    start = run / "start.json"
    if not start.exists():
        start.write_text(json.dumps({**quotas(), "at": time.time()}))
    make_home(run, run / "boxes" / "first", args.engine_port, args.engine_key)
    shutil.rmtree(run / "boxes" / "first")
    begin, stop, lock = json.loads(start.read_text()), threading.Event(), threading.Lock()
    pairs = [(c, n) for n in range(1, args.trials + 1) for c in cases(args)]

    def one(job):
        case, arm, n = job
        path = run / "results" / f"{case['name']}-{arm}-{n}.json"
        if path.exists() or stop.is_set():
            return
        q = quotas()
        why = stop_reason(q, begin, args.max_claude_pct, args.max_codex_credits)
        if why:
            stop.set()
            print("STOP", why, flush=True)
            return
        try:
            row = trial(args, case, arm, n)
        except Exception as e:  # noqa: BLE001 -- isolate and report failures for each trial
            print("ERROR", path.stem, type(e).__name__, str(e)[:300], flush=True)
            return
        if row is None:
            print("INFRA", path.stem, flush=True)
            return
        row["quota_before"], row["quota_after"] = q, quotas()
        path.write_text(json.dumps(row, indent=1, ensure_ascii=False))
        with lock:
            print(
                path.stem,
                "ok" if row["success"] else "FAILED",
                "reprises",
                row["reprises"],
                row["seconds"],
                "s",
                {k: round(v, 3) for k, v in row["usage"].items() if k.endswith("usd")},
                row["usage"]["calls"],
                q,
                flush=True,
            )

    # Both arms of a card run side by side, so they see the same machine load, and one OMR run at a time.
    with cf.ThreadPoolExecutor(2) as pool:
        for case, n in pairs:
            work = [(case, arm, n) for arm in args.arms.split(",")]
            [one(j) for j in work] if args.one_at_a_time else list(pool.map(one, work))


def aggregate(rows):
    def block(rs):
        return {
            "runs": len(rs),
            "first_pass": sum(r["first_pass"] for r in rs),
            "success": sum(r["success"] for r in rs),
            "reprises": sum(r["reprises"] for r in rs),
            "minutes": round(sum(r["seconds"] for r in rs) / 60, 1),
            "median_minutes": round(statistics.median(r["seconds"] for r in rs) / 60, 1),
            "claude_usd": round(sum(r["usage"]["claude_usd"] for r in rs), 2),
            "codex_usd": round(sum(r["usage"]["codex_usd"] for r in rs), 2),
        }

    # Only trials that finished on every arm are compared.
    arms = sorted({r["arm"] for r in rows})
    seen = {}
    for r in rows:
        seen.setdefault((r["name"], r["trial"]), set()).add(r["arm"])
    paired = [r for r in rows if len(seen[r["name"], r["trial"]]) == len(arms)]
    calls = {a: {} for a in arms}
    for r in paired:
        for m, n in r["usage"]["calls"].items():
            calls[r["arm"]][m] = calls[r["arm"]].get(m, 0) + n
    return {
        "arms": {a: {**block([r for r in paired if r["arm"] == a]), "calls": calls[a]} for a in arms},
        "by_class": {
            c: {a: block([r for r in paired if r["arm"] == a and r["cls"] == c]) for a in arms}
            for c in sorted({r["cls"] for r in paired})
        },
        "cases": {
            c: {a: block([r for r in paired if r["arm"] == a and r["name"] == c]) for a in arms}
            for c in sorted({r["name"] for r in paired})
        },
        "unpaired_runs": len(rows) - len(paired),
    }


def report(args):
    out = aggregate([json.loads(p.read_text()) for p in sorted((args.run / "results").glob("*.json"))])
    args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(out["arms"], indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("validate", "run"):
        p = sub.add_parser(name)
        p.add_argument("cases", type=Path)
        p.add_argument("run", type=Path)
        p.add_argument("--only", default="")
    p.add_argument("--engine-port", type=int, required=True)
    p.add_argument("--engine-key", type=Path, required=True)
    p.add_argument("--receipts", type=Path, required=True)
    p.add_argument("--arms", default="direct,omr")
    p.add_argument("--trials", type=int, default=2)
    p.add_argument(
        "--one-at-a-time", action="store_true", help="arms in turn, for a card whose tests hold a fixed port"
    )
    p.add_argument("--timeout", type=int, default=2400)
    p.add_argument("--max-claude-pct", type=float, default=90)
    p.add_argument("--max-codex-credits", type=float, default=1000)
    r = sub.add_parser("report")
    r.add_argument("run", type=Path)
    r.add_argument("out", type=Path)
    args = ap.parse_args()
    args.run = args.run.resolve()
    {"validate": validate, "run": drive, "report": report}[args.command](args)


if __name__ == "__main__":
    main()
