<div align="center">

<img src="docs/images/readme/banner.png" alt="Open Model Router: local model routing and consumption dashboard" width="100%">

<h1>Open Model Router</h1>
<p><strong>Choose the right model. See what ran.</strong></p>
<p>A local gateway and desktop app for routing requests across your models, subscriptions and APIs.</p>
<p><img src="https://img.shields.io/badge/desktop-0.3.6-245642" alt="Desktop 0.3.6"> <img src="https://img.shields.io/badge/platform-macOS%20Apple%20Silicon%20%7C%20Windows%20%7C%20Linux-245642" alt="macOS Apple Silicon, Windows and Linux"> <img src="https://img.shields.io/badge/gateway-loopback-245642" alt="Loopback gateway"></p>
<p><a href="#install">Install</a> · <a href="#features">Features</a> · <a href="docs/savings.md">Measurements</a> · <a href="GATEWAY-GUIDE.md">Gateway guide</a> · <a href="docs/STATE.md">Project state</a></p>

</div>

## Install

[Download OMR Desktop 0.3.6](https://open-model-router.vercel.app/). The macOS Apple Silicon build is signed and notarized; Windows and Linux packages are unsigned. There is no Intel Mac package. Connect a provider and optionally configure a decision model to use automatic profiles; direct routes remain available without one. See the [Desktop guide](desktop/README.md) for setup and platform details.

For the standalone gateway, Python 3.11+ is enough for a fixed route. Set up a backend and configuration, then run:

```sh
python3 omr.py serve --config /path/to/local.json --port 8765
```

[Gateway setup, session continuity and security](GATEWAY-GUIDE.md) · [Protocol and limits](GATEWAY-SPEC.md)

## Features

![A scripted Desktop request using a routing profile and showing its response and receipt](docs/images/readme/flow.gif)

<sub>The animation uses the real local gateway with a synthetic decision service and provider; the response is scripted, not model inference. Other screens show fictional providers, receipts and usage data. Visualized costs are not benchmark results.</sub>

### See the path of a request

The overview shows the local catalog, routing profiles and recent activity. OMR listens on loopback; it is not a public-facing server.

![Desktop overview and request topology](docs/images/readme/etat.png)

### Connect your models

Bring a subscription, API or local model and configure the models you want available. Provider credentials are not forwarded by default; forwarding requires an explicitly authorized route and TLS outside loopback testing.

![Desktop provider configuration](docs/images/readme/fournisseurs.png)

### Pick a routing policy

Choose economy, balanced or quality, or select a direct route. A consented decision model classifies requests against your configured policy.

![Desktop routing profiles and decision model](docs/images/readme/profils.png)

### Understand consumption

Explore requests, tokens and estimated costs by model and period. Comparisons depend on available usage and prices; they are not a guarantee of savings.

![Desktop consumption charts and estimates](docs/images/readme/consommation.png)

### Inspect what happened

Receipts show routing decisions, observed model information when available, usage and errors without storing prompts or responses. A missing measurement remains unknown.

![Desktop request inspector](docs/images/readme/inspecteur.png)

## Measured results

On 20 short Claude Code tasks over two runs, Opus, OMR and the Haiku-only control each solved all tasks. Mean estimated API-price cost per run was $2.42, $1.19 and $0.08 respectively; OMR always chose Sonnet. These results do not establish an advantage over a smaller fixed model. [Method, other benchmarks and results](docs/savings.md).

## Use with an agent

[Codex CLI](docs/codex-desktop.md) · [Hermes](USE-WITH-HERMES.md) · [Claude Code](docs/claude-code.md) · [OpenCode and Goose](docs/harbor.md) · [Decision-only Hermes integration](integrations/hermes-omr-decide/)

The gateway supports `/v1/chat/completions`, `/v1/responses` and `/v1/messages`; the backend must support the requested protocol. There is no silent fallback or automatic retry. See [the gateway guide](GATEWAY-GUIDE.md) for setup, receipt semantics, cost reporting and offline checks, and [public history](PUBLIC-HISTORY.md) for the repository's origin.
