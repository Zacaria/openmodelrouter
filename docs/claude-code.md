# Claude Code with OMR

Two setups. They differ by which models answer.

| Setup                | Models that answer                                                       | Login used                 |
| -------------------- | ------------------------------------------------------------------------ | -------------------------- |
| OMR Desktop          | the ones you connected in the app, for example your ChatGPT subscription | OMR's local key            |
| Command-line gateway | Claude Haiku, Sonnet and Opus                                            | your own Claude Code login |

## OMR Desktop

1. In the app, connect a provider, enable at least one model with compatible tools, and set up the decider.
2. On **État**, open **Brancher un client API**. Note the base URL, then click **Afficher la clé locale**.
3. Start Claude Code with the base URL **without its final `/v1`**:

```sh
export ANTHROPIC_BASE_URL="http://127.0.0.1:PORT"
export ANTHROPIC_AUTH_TOKEN="LOCAL_KEY"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="omr/economy"
claude --model omr/economy
```

`ANTHROPIC_DEFAULT_HAIKU_MODEL` matters: without it, sub-agents ask for a Haiku model that OMR Desktop does not know, and they fail with `model_unavailable`. The port and the key change when OMR restarts.

Each new session shows up to two `unsupported_pi_ai_option` receipts in the inspector. OMR refuses options the connected provider does not support; Claude Code drops them and sends the request again.

Adding an Anthropic API key to OMR Desktop as a provider has not been tested. To have Claude models answer, use the gateway below.

## Command-line gateway, with Claude models

Put this in `claude.json`. `forward_auth` passes Claude Code's own login to Anthropic, over TLS, and OMR neither stores nor logs it.

```json
{
  "routes": {
    "haiku": {
      "url": "https://api.anthropic.com/v1",
      "protocol": "anthropic",
      "model": "claude-haiku-5-5",
      "effort": "low",
      "forward_auth": true
    },
    "sonnet": {
      "url": "https://api.anthropic.com/v1",
      "protocol": "anthropic",
      "model": "claude-sonnet-5-6",
      "effort": "medium",
      "forward_auth": true
    },
    "opus": {
      "url": "https://api.anthropic.com/v1",
      "protocol": "anthropic",
      "model": "claude-opus-5-6",
      "effort": "medium",
      "forward_auth": true
    }
  },
  "default_route": "haiku",
  "decision": {
    "type": "s1d1",
    "weights": "PATH_TO_S1D1_WEIGHTS",
    "bands": [[0.2, "haiku"], [0.625, "sonnet"]],
    "high_route": "opus"
  },
  "receipts": "receipts.jsonl",
  "timeout_seconds": 300
}
```

```sh
python3 omr.py serve --config claude.json --port 8765
```

In another terminal, with no other `ANTHROPIC_*` variable set:

```sh
export ANTHROPIC_BASE_URL="http://127.0.0.1:8765"
claude --model open-model-router
```

The s1d1 decider needs the packages in `requirements-s1d1.txt`.

## Checked on 22 December 2026

Claude Code 2.1.354 on Linux.

- Desktop engine 0.3.6, run without its window, with a ChatGPT subscription: the four lines above, a task that writes and reads a file, and a task that uses a sub-agent. Both passed.
- Gateway, with a Claude subscription: every short coding task in `docs/savings.md` passed. OMR always picked Sonnet on those tasks, so the Haiku and Opus routes have not been seen in use there.

Not checked: Claude Code on Windows, and Claude Code against the packaged app window.
