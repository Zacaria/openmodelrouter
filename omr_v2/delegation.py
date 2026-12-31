import json
import re
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RouteSpec:
    name: str
    description: str
    model: str
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    reasoning_effort: str | None = None
    instructions: str | None = None
    toolsets: list | None = None


@dataclass
class RouteDecision:
    route: str
    mode: str
    reason: str
    spec: RouteSpec


def parse_routes(raw_list):
    routes = []
    if not isinstance(raw_list, list):
        return routes
    fields = RouteSpec.__dataclass_fields__
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("name", "description", "model")):
            continue
        if not any(isinstance(item.get(k), str) and item[k].strip() for k in ("provider", "base_url")):
            continue
        if any(route.name == item["name"] for route in routes):
            continue
        routes.append(RouteSpec(**{k: v for k, v in item.items() if k in fields}))
    return routes


class DelegationRouter:
    def __init__(self, routes: list[RouteSpec], default_route: str = "auto", telemetry_path: Path | None = None):
        self.routes = routes
        self.default_route = default_route
        self.telemetry_path = telemetry_path

    def classify(self, goal: str, context: str = "") -> tuple[str, str]:
        text = (goal + " " + context).lower()
        names = {r.name for r in self.routes}
        patterns = (
            ("deep", r"architecture|multi[- ]file refactor|security audit|complex debug|escalat"),
            ("fast", r"\b(edit|patch|fix|update|rename|format)\b|refactor small"),
            (
                "scout",
                r"\b(search|find|locate|read|inspect|summariz\w*|check|list|run|diagnos\w*|tests?|triage|audit|grep|explor\w*|compare)\b",
            ),
        )
        for name, pattern in patterns:
            if name in names and re.search(pattern, text):
                return name, f"{name} task cues"
        if not self.routes:
            raise ValueError("No routes configured")
        return self.routes[0].name, "first configured route"

    def route(self, goal: str, context: str = "", requested_route: str | None = None) -> RouteDecision:
        names = {r.name: r for r in self.routes}
        if requested_route and requested_route != "auto":
            name, mode, reason = requested_route, "explicit", "explicit request"
        elif self.default_route != "auto":
            name, mode, reason = self.default_route, "auto", "configured default"
        else:
            name, reason = self.classify(goal, context)
            mode = "auto"
        if name not in names:
            raise ValueError("Unknown route; valid routes: auto, " + ", ".join(names))
        decision = RouteDecision(name, mode, reason, names[name])
        if self.telemetry_path:
            self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            with self.telemetry_path.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": time.time(),
                            "route": name,
                            "mode": mode,
                            "reason": reason,
                            "model": decision.spec.model,
                            "provider": decision.spec.provider,
                        }
                    )
                    + "\n"
                )
        return decision

    def to_hermes_route(self, decision: RouteDecision) -> dict:
        spec = decision.spec
        values = {
            k: getattr(spec, k)
            for k in ("model", "provider", "base_url", "api_key", "reasoning_effort", "instructions", "toolsets")
        }
        values["label"] = spec.name
        return {k: v for k, v in values.items() if v}

    def tool_description(self) -> str:
        return "Choose auto or a configured route: " + ", ".join(r.name for r in self.routes) + "."


def build_system_guidance(
    routes: list[RouteSpec],
    buffer_enabled: bool = True,
    delegation_enabled: bool = True,
    is_child: bool = False,
    delegation_policy: str = "balanced",
) -> str:
    buffer = "For OMR buffer summaries, use signal and tail lines first; call omr_buffer_query only when more lines are needed. When omr_buffer_query is not in the tool list, call it through tool_call."
    if is_child:
        return buffer if buffer_enabled else "Complete the delegated task concisely." if delegation_enabled else ""
    parts = []
    if delegation_enabled:
        if delegation_policy == "proactive":
            parts.append(
                'Keep the main conversation on the frontier model to keep its prefix cache warm. Always use delegate_task with route="scout" for read-only codebase lookups, file/rule exploration, diagnostic runs, log triage, and isolated verification checks (even for a single command or file read) so raw tool output stays in cheap subagent context and only concise facts enter the main thread. Answer directly without tools when facts are already in context; perform core code edits directly once facts are gathered.'
            )
        else:
            parts.append(
                'Keep the main conversation on the frontier model to keep its prefix cache warm. Delegate bounded read-only exploration, file and document lookups, verbose logs, diagnostics, triage and isolated checks to delegate_task with route="scout" or "auto", keeping raw output out of the main context. Answer directly when the answer is already in context; perform core multi-constraint code fixes directly once facts are gathered.'
            )
    if buffer_enabled:
        parts.append(buffer)
    return " ".join(parts)
