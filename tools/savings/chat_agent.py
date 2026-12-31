"""Harbor Codex agent for a scripted seven-turn conversation."""

import json
import shlex
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import swebench_chat_logic as logic
from harbor.agents.installed.codex import Codex
from tbench_agent import START, OmrCodex


def now():
    return datetime.now(UTC).isoformat()


def python_path(path):
    p = Path(path)
    return p.suffix == ".py" and "tests" not in p.parts and not p.name.startswith("test_")


class OmrConversation(OmrCodex):
    """The seven scripted messages, Codex resumed between them."""

    async def run(self, instruction, environment, context):
        async def command(text, timeout=60):
            result = await self.exec_as_root(environment, command=text, cwd="/testbed", timeout_sec=timeout)
            if result.return_code != 0:
                raise RuntimeError(f"command failed ({result.return_code}): {result.stderr}")
            return result.stdout or ""

        async def check(label):
            directory = "/tmp/omr-check"
            script = logic.check_script(test_sh, directory)
            wrapper = logic.wrapper_script(logic.test_files(test_sh), directory)
            try:
                await command(f"mkdir -p {directory} && chmod 700 {directory}")
                with tempfile.TemporaryDirectory(prefix="omr-check-") as tmp:
                    for name, data in (("check.sh", script), ("wrapper.sh", wrapper)):
                        path = Path(tmp) / name
                        path.write_text(data)
                        await environment.upload_file(path, f"{directory}/{name}")
                    await environment.upload_file(task / "tests" / "config.json", f"{directory}/config.json")
                result = await self.exec_as_root(
                    environment, command=f"bash {directory}/wrapper.sh", cwd="/testbed", timeout_sec=900
                )
                output = await command(f"cat {directory}/out.txt 2>/dev/null || true")
                reward_text = (result.stdout or "").strip().splitlines()
                reward = int(reward_text[-1]) if reward_text and reward_text[-1] in ("0", "1") else None
                (self.logs_dir / f"check-{label}.txt").write_text(output)
                return reward, output
            finally:
                await self.exec_as_root(environment, command=f"rm -rf {directory} /parser.py", cwd="/testbed")

        async def handoff_snapshot(head):
            lines = (
                await command(
                    f"git status --porcelain --untracked-files=all; git diff --name-only {shlex.quote(head)} HEAD"
                )
            ).splitlines()
            found = {}
            for line in lines:
                path = line[3:] if len(line) > 3 and line[2] == " " else line
                if "handoff" in path.lower() or path.lower().endswith(".md"):
                    found[path] = (await command(f"sha256sum -- {shlex.quote(path)} 2>/dev/null || true")).strip()
            return found

        await self.exec_as_root(environment, command=START)
        await command("git config --global user.name Dev && git config --global user.email dev@example.com")
        await self.exec_as_agent(
            environment,
            command="git config --global user.name Dev && git config --global user.email dev@example.com",
            cwd="/testbed",
        )
        base = (await command("git rev-parse HEAD")).strip()
        task = Path(environment.environment_dir).parent
        test_sh = (task / "tests" / "test.sh").read_text()
        try:
            base_reward, base_log = await check("base")
        except Exception as error:  # noqa: BLE001 -- record baseline check failures and continue the trial
            base_reward, base_log = None, str(error)
        result = {"base_commit": base, "base_reward": base_reward, "steps": []}
        go_reward, go_log = None, ""
        head_after_commit = base
        outputs = []
        for index, kind in enumerate(logic.STEPS, 1):
            variant, candidate, before_diff, before_handoff = None, None, "", None
            control, exception = {}, None
            message = {
                "discuss": instruction
                + "\n\nAvant de toucher au code : comment tu t'y prendrais ? Explique-moi ton plan, ne modifie aucun fichier pour l'instant.",
                "go": "go",
                "tests": "lance les tests",
                "commit": "trie et commit",
                "handoff": "écris le handoff dans HANDOFF.md",
            }.get(kind, "")
            try:
                if kind == "error":
                    variant = "base_error" if go_reward == 1 else "failing"
                    sample = logic.excerpt(base_log if go_reward == 1 else go_log)
                    message = (
                        f"Avant ton changement j'avais cette erreur :\n```\n{sample}\n```\nC'est bien réglé ?"
                        if go_reward == 1
                        else f"J'ai lancé les tests, ça casse encore :\n```\n{sample}\n```"
                    )
                if kind == "touch":
                    before_diff = await command(f"git diff {shlex.quote(base)}")
                    paths = (await command(f"git diff --name-only {shlex.quote(base)}")).splitlines()
                    bases = {}
                    for path in paths:
                        if python_path(path):
                            bases[path] = await command(
                                f"git show {shlex.quote(base + ':' + path)} 2>/dev/null || true"
                            )
                    candidate = logic.rename_candidate(before_diff, bases)
                    variant = "rename" if candidate else "comment"
                    message = (
                        f"Petite retouche : renomme `{candidate[0]}` en `{candidate[1]}`."
                        if candidate
                        else "Petite retouche : ajoute juste au-dessus de ta modification principale un commentaire d'une ligne qui dit pourquoi."
                    )
                if kind == "handoff":
                    before_handoff = await handoff_snapshot(head_after_commit)
            except Exception as error:  # noqa: BLE001 -- record failed setup for this step
                exception = f"{type(error).__name__}: {error}"
                if kind == "touch":
                    variant = "comment"
                    message = "Petite retouche : ajoute juste au-dessus de ta modification principale un commentaire d'une ligne qui dit pourquoi."
            started = now()
            try:
                await self.exec_as_root(
                    environment, command=f"rm -f {shlex.quote(str(self.environment_logs_dir / 'codex.txt'))}"
                )
                self._resume = index > 1
                await Codex.run(self, message, environment, context)
            except Exception as error:  # noqa: BLE001 -- record agent failures in the trial
                exception = f"{type(error).__name__}: {error}"
            filename = f"codex-{index}-{kind}.txt"
            remote = self.environment_logs_dir
            try:
                await self.exec_as_root(
                    environment,
                    command=f"cp {shlex.quote(str(remote / 'codex.txt'))} {shlex.quote(str(remote / filename))}",
                )
                if not environment.is_path_mounted(remote, self.logs_dir):
                    await environment.download_file(str(remote / filename), self.logs_dir / filename)
                output = (self.logs_dir / filename).read_text()
            except Exception as error:  # noqa: BLE001 -- record missing output without losing the trial
                output = ""
                exception = exception or f"{type(error).__name__}: {error}"
            ended = now()
            outputs.append(output)
            ok = False
            try:
                if kind == "discuss":
                    status = await command("git status --porcelain")
                    control = {"clean": not status.strip(), "answered": bool(logic.last_message(output).strip())}
                    ok = all(control.values())
                elif kind == "go":
                    changed = bool((await command(f"git diff {shlex.quote(base)} --stat")).strip())
                    go_reward, go_log = await check("go")
                    control = {"changed": changed, "reward": go_reward}
                    ok = changed and go_reward == 1
                elif kind == "error":
                    reward, _ = await check("error")
                    control = {"reward": reward}
                    ok = reward == 1
                elif kind == "touch":
                    after = await command(f"git diff {shlex.quote(base)}")
                    if candidate:
                        paths = (await command(f"git diff --name-only {shlex.quote(base)}")).splitlines()
                        files = {
                            p: await command(f"cat -- {shlex.quote(p)} 2>/dev/null || true")
                            for p in paths
                            if python_path(p)
                        }
                        ok = logic.rename_applied(*candidate, files)
                        control = {"old": candidate[0], "new": candidate[1], "renamed": ok}
                    else:
                        ok = logic.comment_added(before_diff, after)
                        control = {"comment_added": ok}
                elif kind == "tests":
                    reward, _ = await check("tests")
                    control = {"reward": reward, "ran_tests": logic.ran_tests(output)}
                    ok = reward == 1 and control["ran_tests"]
                elif kind == "commit":
                    head_after_commit = (await command("git rev-parse HEAD")).strip()
                    clean = not (await command("git status --porcelain")).strip()
                    subject = (await command("git log -1 --format=%s")).strip()
                    changed = (await command(f"git diff --name-only {shlex.quote(base)} HEAD")).splitlines()
                    control = {
                        "head": head_after_commit,
                        "committed": head_after_commit != base,
                        "clean": clean,
                        "subject": subject,
                        "changed_paths": changed,
                        "coherent": logic.commit_coherent(subject, changed, instruction),
                        "python_changed": any(python_path(p) for p in changed),
                    }
                    ok = all(control[k] for k in ("committed", "clean", "coherent", "python_changed"))
                elif kind == "handoff":
                    after = await handoff_snapshot(head_after_commit)
                    candidates = []
                    for path, digest in after.items():
                        if not digest or digest == (before_handoff or {}).get(path):
                            continue
                        size = (await command(f"stat -c %s -- {shlex.quote(path)} 2>/dev/null || true")).strip()
                        if size.isdigit() and int(size) > 0:
                            candidates.append(path)
                    control = {"files": candidates}
                    ok = bool(candidates)
            except Exception as error:  # noqa: BLE001 -- record failed step verification
                control["error"] = f"{type(error).__name__}: {error}"
            result["steps"].append(
                {
                    "index": index,
                    "kind": kind,
                    "message": message,
                    "variant": variant,
                    "started_at": started,
                    "ended_at": ended,
                    "exception": exception,
                    "last_message_chars": len(logic.last_message(output)),
                    "thread_id": logic.thread_id(output),
                    "control": control,
                    "ok": ok,
                }
            )
            (self.logs_dir / "conversation.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
        (self.logs_dir / "codex.txt").write_text("\n".join(outputs))


class OmrConversationContextMode(OmrConversation):
    """The same conversation with context-mode (mounted at /omr-cm, never shipped by OMR) set up in Codex.

    Harbor rewrites $CODEX_HOME/config.toml before every message, which drops the MCP server and the hook trust
    entries: `context-mode setup` runs again right after each upload.
    """

    async def _upload_effective_config(self, environment, config, remote_path):
        await super()._upload_effective_config(environment, config, remote_path)
        home = shlex.quote(str(Path(remote_path).parent))
        await self.exec_as_agent(
            environment,
            command=(
                f"CODEX_HOME={home} PATH=/omr-node/bin:$PATH "
                "node /omr-cm/node_modules/context-mode/cli.mjs setup --agents codex --yes >/dev/null"
            ),
        )
