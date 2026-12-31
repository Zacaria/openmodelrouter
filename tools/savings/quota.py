"""Read the ChatGPT subscription's Codex usage headers with one tiny gpt-6-luna request.

    python3 -I quota.py   # prints the x-codex-* response headers as JSON (no token, no turn state)

Uses ~/.codex/auth.json; nothing is written or logged.
"""

import json
import urllib.request
from pathlib import Path

with open(Path.home() / ".codex" / "auth.json") as auth_file:
    auth = json.load(auth_file)["tokens"]
body = {
    "model": "gpt-6-luna",
    "instructions": "Reply with: ok",
    "input": [{"role": "user", "content": [{"type": "input_text", "text": "ok"}]}],
    "stream": True,
    "store": False,
    "reasoning": {"effort": "low"},
}
req = urllib.request.Request(
    "https://chatgpt.com/backend-api/codex/responses",
    json.dumps(body).encode(),
    method="POST",
    headers={
        "Authorization": "Bearer " + auth["access_token"],
        "chatgpt-account-id": auth["account_id"],
        "Content-Type": "application/json",
        "OpenAI-Beta": "responses=experimental",
        "originator": "codex_cli_rs",
        "Accept": "text/event-stream",
    },
)
with urllib.request.urlopen(req, timeout=60) as r:
    h = {
        k.lower(): v
        for k, v in r.headers.items()
        if k.lower().startswith("x-codex") and k.lower() != "x-codex-turn-state"
    }
    r.read()
print(json.dumps(h, sort_keys=True))
