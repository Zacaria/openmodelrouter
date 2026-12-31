"""Bench-only loopback Fusion proxy in front of a headless OMR engine (never on by default).

Workflows follow GitHub Copilot Fusion and the tier of fusion_policy.json (desktop_fusion.workflow_for). Only a turn
that edited code and ends with a final message enters one; the draft answer is held:
  Cascade   a read-only judge (no tools) may ask for one allowlisted test command, which the proxy hands to Codex as a
            shell call; it then scores 1-5. Score >= OMR_FUSION_ACCEPT (3) releases the draft. Below, the strong model
            repairs the draft from a short fresh input (task, request, patches, outputs, reason), not the conversation.
  Critique  2-3 Claude reviewers (claude -p, no tools) flag issues; with issues the draft's model revises once.
Judge, repair and revision requests carry Codex's session, so the engine prices them; reviewer costs are logged.
fusion.jsonl holds one row per judged turn: workflow, scores, counts, costs, timings; no prompt, code or review text.
"""

import hashlib
import http.client
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from run import LADDER  # bench ladder: name, quality, ...

from desktop_fusion import load_policy, workflow_for

TOOL_CALLS = ("function_call", "custom_tool_call", "local_shell_call")
LIMITS = {"task": 4000, "call": 4000, "output": 1500, "final": 2000, "total": 24000}


def text_of(item):
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def user_messages(items):
    """Indexes of real user messages: Codex also sends AGENTS.md and environment context as user messages."""
    found = []
    for i, item in enumerate(items):
        if item.get("type", "message") == "message" and item.get("role") == "user":
            text = text_of(item).lstrip()
            if not text.startswith(("<environment_context>", "<user_instructions>", "# AGENTS.md")):
                found.append(i)
    return found


def call_text(item):
    if item.get("type") == "custom_tool_call":
        return f"{item.get('name')}: {item.get('input', '')}"
    if item.get("type") == "local_shell_call":
        return f"shell: {json.dumps(item.get('action', {}))}"
    return f"{item.get('name')}: {item.get('arguments', '')}"


def output_text(item):
    output = item.get("output", "")
    if isinstance(output, list):
        output = "\n".join(p.get("text", "") for p in output if isinstance(p, dict))
    return output if isinstance(output, str) else json.dumps(output)


def edits(items):
    """True when the current turn (after the latest user message) wrote code: apply_patch, freeform or via the shell."""
    users = user_messages(items)
    for item in items[users[-1] + 1 if users else 0 :]:
        if item.get("type") in TOOL_CALLS:
            text = call_text(item)
            if "apply_patch" in text or "*** Begin Patch" in text:
                return True
    return False


def clip(text, limit, tail=False):
    if len(text) <= limit:
        return text
    return ("…" + text[-limit:]) if tail else (text[:limit] + "…")


def transcript(items, final_items):
    """The judge's view of the turn, bounded: task, latest request, patches and command outputs, final message."""
    users = user_messages(items)
    if not users:
        return None
    task, start = text_of(items[users[0]]), users[-1]
    parts = [f"## Task\n{clip(task, LIMITS['task'])}"]
    if start != users[0]:
        parts.append(f"## Latest request\n{clip(text_of(items[start]), LIMITS['task'])}")
    actions = []
    for item in items[start + 1 :]:
        kind = item.get("type")
        if kind in TOOL_CALLS:
            actions.append(f"### Call\n{clip(call_text(item), LIMITS['call'])}")
        elif kind and kind.endswith("_call_output"):
            actions.append(f"### Output\n{clip(output_text(item), LIMITS['output'], tail=True)}")
    final = "\n".join(text_of(i) for i in final_items if i.get("type") == "message")
    tail = f"## Final message\n{clip(final, LIMITS['final'])}"
    budget = LIMITS["total"] - sum(len(p) for p in parts) - len(tail)
    kept = []
    for action in reversed(actions):  # the latest commands (the tests) matter most
        if budget - len(action) < 0:
            kept.append("### (earlier actions omitted)")
            break
        kept.append(action)
        budget -= len(action)
    return "\n\n".join(parts + ["## Actions of this turn"] + list(reversed(kept)) + [tail])


def sse_events(body):
    """(event name, parsed data) for each SSE frame with JSON data."""
    for frame in body.replace(b"\r\n", b"\n").split(b"\n\n"):
        data = b"\n".join(line[5:].removeprefix(b" ") for line in frame.split(b"\n") if line.startswith(b"data:"))
        if data and data.strip() != b"[DONE]":
            try:
                yield json.loads(data)
            except ValueError:
                continue


def completed(body):
    for event in sse_events(body):
        if isinstance(event, dict) and event.get("type") == "response.completed":
            return event.get("response") or {}
    return None


def completed_output(body):
    response = completed(body)
    return None if response is None else response.get("output") or []


def turn_key(session, items):
    users = user_messages(items)
    last = text_of(items[users[-1]]) if users else ""
    return hashlib.sha256(f"{session}\0{len(users)}\0{last}".encode()).hexdigest()


JUDGE_INSTRUCTIONS = (
    "You review a coding agent turn. Read only; do not edit. If no test ran after the last edit "
    "and you have not run one yet, first ask for the most targeted test command of the repository "
    "(the test file or test module of the changed code, run with pytest, python -m pytest, "
    'python -m unittest or the repository test runner) with JSON {"run":"command"}. Otherwise '
    "score whether the turn does what the user asked, correctly and without breaking anything, "
    'with JSON {"score":1-5,"reason":"one sentence"}: 5 correct and complete, 3 acceptable, '
    "2 or 1 wrong, incomplete or failing tests. Return JSON only."
)


def parse_verdict(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("invalid judge JSON")
    value = json.loads(text[start : end + 1])
    if isinstance(value.get("run"), str) and value["run"]:
        return value
    score = value.get("score")
    if type(score) is not int or not 1 <= score <= 5:
        raise ValueError("invalid judge score")
    return {"score": score, "reason": value.get("reason") if isinstance(value.get("reason"), str) else ""}


def test_command_allowed(command):
    if not isinstance(command, str) or re.search(r"[;&|><`\n\r$\\]", command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or any(not re.fullmatch(r"[A-Za-z0-9_./:=,+@%~-]+", w) for w in words):
        return False
    return (
        words[0] == "pytest"
        or words[:3]
        in (
            ["python", "-m", "pytest"],
            ["python", "-m", "unittest"],
            ["python3", "-m", "pytest"],
            ["python3", "-m", "unittest"],
        )
        or words[:2] in (["python", "tests/runtests.py"], ["python3", "tests/runtests.py"])
        or words[0] in ("./tests/runtests.py", "bin/test", "./bin/test")
        or words[:2] in (["python", "bin/test"], ["python3", "bin/test"])
        or (len(words) >= 3 and words[:2] == ["tox", "-e"])
    )


def test_call(data, command):
    """Use a declared Codex function tool and its actual parameter schema."""
    tools = data.get("tools") or []
    for tool in tools:
        if tool.get("type") != "function" or tool.get("name") not in ("shell", "exec_command"):
            continue
        props = (tool.get("parameters") or {}).get("properties") or {}
        field = "cmd" if "cmd" in props else "command" if "command" in props else None
        if field:
            args = {field: command}
            if "workdir" in props:
                for previous in reversed(data.get("input") or []):
                    if previous.get("type") == "function_call" and previous.get("name") == tool["name"]:
                        try:
                            workdir = json.loads(previous.get("arguments", "{}")).get("workdir")
                            if isinstance(workdir, str):
                                args["workdir"] = workdir
                        except (ValueError, AttributeError):
                            pass
                        break
            return {
                "type": "function_call",
                "id": "fc_" + uuid.uuid4().hex,
                "status": "completed",
                "name": tool["name"],
                "arguments": json.dumps(args),
                "call_id": "call_fusion_" + uuid.uuid4().hex,
            }
    return None


def tool_sse(item):
    response_id = "resp_fusion_" + uuid.uuid4().hex
    added = dict(item, status="in_progress", arguments="")
    events = [
        {
            "type": "response.created",
            "response": {"id": response_id, "object": "response", "status": "in_progress", "output": []},
        },
        {"type": "response.output_item.added", "output_index": 0, "item": added},
        {
            "type": "response.function_call_arguments.delta",
            "item_id": item["id"],
            "output_index": 0,
            "delta": item["arguments"],
        },
        {
            "type": "response.function_call_arguments.done",
            "item_id": item["id"],
            "output_index": 0,
            "arguments": item["arguments"],
        },
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {
            "type": "response.completed",
            "response": {"id": response_id, "object": "response", "status": "completed", "output": [item]},
        },
    ]
    return b"".join(("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n").encode() for e in events)


def claude_reviewer(model, prompt):
    cost = 0
    prompt = prompt.replace("\0", "\\0")  # argv cannot hold the NUL bytes of binary command output
    try:
        with tempfile.TemporaryDirectory(prefix="omr-fusion-", dir=os.environ.get("TMPDIR")) as directory:
            result = subprocess.run(
                ["claude", "-p", prompt, "--model", model, "--output-format", "json", "--tools", ""],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=300,
                check=True,
            )
        data = json.loads(result.stdout)
        cost = float(data.get("total_cost_usd") or 0)
        text = data["result"]
        begin, end = text.find("{"), text.rfind("}")
        issues = json.loads(text[begin : end + 1]).get("issues", [])
        if not isinstance(issues, list) or not all(isinstance(i, str) for i in issues):
            raise ValueError("invalid issues")
        return {"issues": issues, "cost_usd": cost, "error": None}
    except Exception as error:  # noqa: BLE001 -- report reviewer failures in the result
        return {"issues": [], "cost_usd": cost, "error": type(error).__name__}


class Fusion:
    def __init__(self, port, log_path, tier, reviewer_runner=None):
        self.engine_port, self.log_path, self.tier = port, log_path, tier
        self.policy = load_policy()
        self.accept = int(os.environ.get("OMR_FUSION_ACCEPT", "3"))
        if not 1 <= self.accept <= 5:
            raise ValueError("OMR_FUSION_ACCEPT must be 1..5")
        self.reviewer = reviewer_runner or claude_reviewer
        self.lock, self.turns, self.ids = threading.Lock(), {}, {}

    def engine(self, method, path, body, headers, timeout=900):
        connection = http.client.HTTPConnection("127.0.0.1", self.engine_port, timeout=timeout)
        connection.request(method, path, body, {**headers, "Host": f"127.0.0.1:{self.engine_port}"})
        response = connection.getresponse()
        return response.status, response, response.read() if method == "GET" else None

    def resolve(self, key):
        status, _, body = self.engine("GET", "/v1/models", None, {"Authorization": "Bearer " + key})
        if status != 200:
            raise RuntimeError("model catalogue unavailable")
        names = {m["name"]: m["id"] for m in json.loads(body)["data"]}
        for name, quality, *_ in LADDER:
            self.ids[quality] = next(i for n, i in names.items() if n.endswith("· " + name))

    def model_quality(self, response, raw):
        model = (completed(raw) or {}).get("model")
        route = response.getheader("X-OMR-Route")
        for candidate in (model, route):
            for name, quality, *_ in LADDER:
                direct = self.ids[quality]
                if candidate in (name, direct, direct.rsplit("/", 1)[-1]):
                    return quality
        return None

    def log(self, row):
        with self.lock, open(self.log_path, "a") as f:
            f.write(json.dumps({"ts": time.time(), **row}) + "\n")

    def judge(self, headers, text, quality):
        data = {
            "model": self.ids[quality],
            "stream": True,
            "store": False,
            "instructions": JUDGE_INSTRUCTIONS,
            "input": [{"role": "user", "content": [{"type": "input_text", "text": text}]}],
        }
        status, response, _ = self.engine("POST", "/v1/responses", json.dumps(data).encode(), headers, timeout=300)
        body = response.read()
        result = completed(body)
        if status != 200 or result is None:
            raise RuntimeError("judge failed")
        return parse_verdict("\n".join(text_of(i) for i in result.get("output", []) if i.get("type") == "message"))

    def direct(self, data, headers):
        status, response, _ = self.engine("POST", "/v1/responses", json.dumps(data).encode(), headers)
        return status, response, response.read()

    def finish_judge(self, state, headers, test_output="", verdict=None):
        row = state["row"]
        if verdict is None:
            verdict = self.judge(
                headers,
                state["view"]
                + "\n\nTest result or refusal:\n"
                + clip(test_output, 6000, True)
                + "\nScore now; do not request another command.",
                state["judge_quality"],
            )
        if "run" in verdict:
            raise ValueError("judge requested more than one test")
        row["judge_score"] = verdict["score"]
        row["accepted"] = verdict["score"] >= self.accept
        row["timings"]["judge_seconds"] = round(time.monotonic() - state["started"], 3)
        if row["accepted"]:
            self.log(row)
            state["phase"] = "done"
            return state["draft"]
        # A fresh prompt deliberately excludes intermediate conversation messages.
        original = state["items"]
        users = user_messages(original)
        turn_items = original[users[-1] + 1 :]
        patches = "\n".join(
            call_text(i)
            for i in turn_items
            if i.get("type") in TOOL_CALLS and ("apply_patch" in call_text(i) or "*** Begin Patch" in call_text(i))
        )
        earlier_outputs = "\n".join(output_text(i) for i in turn_items if i.get("type", "").endswith("_call_output"))
        prompt = (
            "Task:\n"
            + clip(text_of(original[users[0]]), 4000)
            + "\nLatest request:\n"
            + clip(text_of(original[users[-1]]), 4000)
            + "\nPatches:\n"
            + clip(patches, 12000)
            + "\nTurn command output:\n"
            + clip(earlier_outputs, 6000, True)
            + "\nTest output:\n"
            + clip(test_output, 6000, True)
            + "\nReview reason:\n"
            + verdict["reason"]
            + "\nFix the work if needed, test it, and answer the user."
        )
        state["repair_input"] = [{"role": "user", "content": [{"type": "input_text", "text": prompt}]}]
        state["phase"] = "repair"
        return self.repair(state, headers)

    def repair(self, state, headers, outputs=()):
        data = dict(state["data"], model=self.ids[state["repair_quality"]], input=state["repair_input"] + list(outputs))
        data.pop("previous_response_id", None)  # repair must not inherit server-side conversation
        status, _response, body = self.direct(data, headers)
        if status != 200:
            raise RuntimeError("repair failed")
        out = completed_output(body)
        if out is None:
            raise RuntimeError("repair incomplete")
        state["repair_input"] += list(outputs) + out
        state["pending_calls"] = {i.get("call_id") for i in out if i.get("type") in TOOL_CALLS}
        state["row"]["repair_steps"] += 1
        if not any(i.get("type") in TOOL_CALLS for i in out):
            state["phase"] = "done"
            self.log(state["row"])
        return body

    def critique(self, state, headers):
        reviewers = self.policy["tiers"][self.tier]["critique"]["reviewers"]
        prompt = state["view"] + '\nFlag founded issues only; do not edit. JSON only: {"issues":["..."]}.'

        def run(name):
            model = name.split(":", 1)[1]
            try:
                result = self.reviewer(model, prompt)
                return model, result
            except Exception as error:  # noqa: BLE001 -- isolate reviewer failures
                return model, {"issues": [], "cost_usd": 0, "error": type(error).__name__}

        with ThreadPoolExecutor(max_workers=len(reviewers)) as pool:
            results = list(pool.map(run, reviewers))
        issues = [i for _, result in results for i in result.get("issues", [])]
        state["row"]["reviewers"] = [
            {
                "model": model,
                "issues": len(result.get("issues", [])),
                "cost_usd": result.get("cost_usd", 0),
                "error": result.get("error"),
            }
            for model, result in results
        ]
        state["row"]["timings"]["review_seconds"] = round(time.monotonic() - state["started"], 3)
        if not issues:
            state["row"]["accepted"] = True
            state["phase"] = "done"
            self.log(state["row"])
            return state["draft"]
        note = {
            "type": "message",
            "role": "developer",
            "content": [
                {
                    "type": "input_text",
                    "text": "Reviewers flagged the following. Revise only if founded:\n" + "\n".join(issues),
                }
            ],
        }
        state["revision_note"] = note
        data = dict(state["data"], model=self.ids[state["draft_quality"]], input=state["items"] + [note])
        status, _response, body = self.direct(data, headers)
        if status != 200:
            raise RuntimeError("revision failed")
        state["row"]["accepted"] = False
        state["phase"] = "revision"
        if not any(i.get("type") in TOOL_CALLS for i in (completed_output(body) or [])):
            state["phase"] = "done"
            self.log(state["row"])
        return body


def make_handler(fusion):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def headers_for_engine(self):
            return {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")}

        def send_bytes(self, status, response, body):
            self.send_response(status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def do_GET(self):
            status, response, body = fusion.engine("GET", self.path, None, self.headers_for_engine())
            self.send_bytes(status, response, body)

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            headers = self.headers_for_engine()
            try:
                data = json.loads(raw)
                items = data.get("input")
            except (ValueError, AttributeError):
                data, items = {}, None
            if self.path != "/v1/responses" or not isinstance(items, list) or not data.get("stream"):
                status, response, _ = fusion.engine("POST", self.path, raw, headers)
                return self.send_bytes(status, response, response.read())
            session = next(
                (
                    self.headers[n]
                    for n in ("X-OMR-Session", "session_id", "session-id", "agent-session-id")
                    if self.headers.get(n)
                ),
                "",
            )
            key = turn_key(session, items)
            with fusion.lock:
                state = fusion.turns.get(key)
            if state and state["phase"] in ("test", "repair", "revision"):
                try:
                    if state["phase"] == "test":
                        matches = [
                            i
                            for i in items
                            if i.get("call_id") == state["call_id"] and i.get("type", "").endswith("_call_output")
                        ]
                        if not matches:
                            raise ValueError("missing injected test output")
                        body = fusion.finish_judge(state, headers, output_text(matches[-1]))
                    elif state["phase"] == "repair":
                        previous = state["pending_calls"]
                        outputs = [
                            i
                            for i in items
                            if i.get("call_id") in previous and i.get("type", "").endswith("_call_output")
                        ]
                        body = fusion.repair(state, headers, outputs)
                    else:
                        data["model"] = fusion.ids[state["draft_quality"]]
                        at = len(state["items"])
                        data["input"] = items[:at] + [state["revision_note"]] + items[at:]
                        status, response, body = fusion.direct(data, headers)
                        if not any(i.get("type") in TOOL_CALLS for i in (completed_output(body) or [])):
                            state["phase"] = "done"
                            fusion.log(state["row"])
                        return self.send_bytes(status, response, body)
                    return self.send_bytes(200, state["response"], body)
                except Exception as error:  # noqa: BLE001 -- log failed refinement and return the draft
                    state["row"]["error"] = type(error).__name__
                    state["phase"] = "done"
                    fusion.log(state["row"])
                    return self.send_bytes(200, state["response"], state["draft"])
            status, response, _ = fusion.engine("POST", self.path, raw, headers)
            body = response.read()
            out = completed_output(body)
            if (
                status != 200
                or out is None
                or any(i.get("type") in TOOL_CALLS for i in out)
                or not edits(items)
                or state
            ):
                return self.send_bytes(status, response, body)
            quality = fusion.model_quality(response, body)
            if quality is None:
                return self.send_bytes(status, response, body)
            workflow = workflow_for(fusion.policy, fusion.tier, quality)
            if workflow == "single":
                return self.send_bytes(status, response, body)
            tier = fusion.policy["tiers"][fusion.tier]
            row = {
                "session": hashlib.sha256(session.encode()).hexdigest()[:16] if session else None,
                "turn": len(user_messages(items)),
                "tier": fusion.tier,
                "workflow": workflow,
                "draft_model": LADDER[quality - 1][0],
                "judge_score": None,
                "accepted": None,
                "test_run": {"requested": False, "refused": False},
                "repair_steps": 0,
                "reviewers": [],
                "timings": {},
            }
            state = {
                "phase": "judging",
                "row": row,
                "started": time.monotonic(),
                "data": data,
                "items": items,
                "draft": body,
                "response": response,
                "view": transcript(items, out),
                "draft_quality": quality,
            }
            if tier["cascade"]:
                state["judge_quality"] = tier["cascade"]["judge_quality"]
                state["repair_quality"] = tier["cascade"]["repair_quality"]
            with fusion.lock:
                fusion.turns[key] = state
            try:
                if workflow == "critique":
                    result = fusion.critique(state, headers)
                else:
                    verdict = fusion.judge(headers, state["view"], state["judge_quality"])
                    if "run" in verdict:
                        command = verdict["run"]
                        row["test_run"]["requested"] = True
                        call = test_call(data, command) if test_command_allowed(command) else None
                        if call:
                            state["phase"] = "test"
                            state["call_id"] = call["call_id"]
                            result = tool_sse(call)
                        else:
                            row["test_run"]["refused"] = True
                            result = fusion.finish_judge(
                                state, headers, "The requested test command was refused; score without it."
                            )
                    else:
                        result = fusion.finish_judge(state, headers, verdict=verdict)
                return self.send_bytes(200, response, result)
            except Exception as error:  # noqa: BLE001 -- log judge failures and return the original response
                row["error"] = type(error).__name__
                state["phase"] = "done"
                fusion.log(row)
                return self.send_bytes(status, response, body)

    return Handler


def serve(engine_port, key, log_path, tier, reviewer_runner=None):
    proxy = Fusion(engine_port, log_path, tier, reviewer_runner)
    proxy.resolve(key)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(proxy))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
