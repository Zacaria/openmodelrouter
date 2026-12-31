"""One JSON line per model call: who asked, which model, token usage. Never the text."""  # noqa: N999 - Hermes loads this plugin by its hyphenated name

import json
import os


def register(ctx):
    def record(kind):
        def hook(**call):
            row = {
                "kind": kind,
                **{
                    k: call.get(k)
                    for k in (
                        "session_id",
                        "aux_task",
                        "model",
                        "response_model",
                        "provider",
                        "started_at",
                        "ended_at",
                        "api_duration",
                        "finish_reason",
                        "error_type",
                        "usage",
                    )
                },
            }
            with open(os.environ.get("OMR_BENCH_CALLS", "/out/calls.jsonl"), "a", encoding="utf-8") as out:
                out.write(json.dumps(row) + "\n")

        return hook

    ctx.register_hook("post_api_request", record("main"))
    ctx.register_hook("post_auxiliary_call", record("aux"))
