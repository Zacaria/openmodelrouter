<div align="center">

<img src="docs/images/readme/banner.png" alt="Open Model Router: local model routing and consumption dashboard" width="100%">

<h1>Open Model Router</h1>
<p><strong>Choose the right model. See what ran.</strong></p>
<p>A local gateway and desktop app for routing requests across your models, subscriptions and APIs.</p>
<p><img src="https://img.shields.io/badge/desktop-0.3.6-245642" alt="Desktop 0.3.6"> <img src="https://img.shields.io/badge/platform-macOS%20Apple%20Silicon%20%7C%20Windows%20%7C%20Linux-245642" alt="macOS Apple Silicon, Windows and Linux"> <img src="https://img.shields.io/badge/gateway-loopback-245642" alt="Loopback gateway"></p>
<p><a href="#install">Install</a> · <a href="#features">Features</a> · <a href="docs/savings.md">Measurements</a> · <a href="GATEWAY-GUIDE.md">Gateway guide</a> · <a href="docs/STATE.md">Project state</a></p>

</div>

Routing can reduce cost compared with always using the strongest model, but **it does not yet reliably beat one well-chosen fixed model**. On 16 SWE-bench Verified tasks in seven-message conversations (two trials each), OMR solved 27/32 for an estimated $1.79, versus fixed Terra's 26/32 for $2.90; fixed Sol solved 31/32 for $8.78. One trial's difference is not a reliable quality gain, and 28 requests across the campaign lacked usage counts, so the costs are incomplete API-price estimates, not subscription bills. Other benchmarks have not shown a similarly clear cost advantage over a suitable fixed model. [Methods and limitations](docs/savings.md) · [Test a router](docs/testing-a-router.md).

Help improve the evidence: [fixed-model baseline #14](https://github.com/Zacaria/openmodelrouter/issues/14) · [difficulty scoring #15](https://github.com/Zacaria/openmodelrouter/issues/15) · [short follow-ups #16](https://github.com/Zacaria/openmodelrouter/issues/16) · [Claude reminders #17](https://github.com/Zacaria/openmodelrouter/issues/17) · [escalation #18](https://github.com/Zacaria/openmodelrouter/issues/18) · [Sonnet control #19](https://github.com/Zacaria/openmodelrouter/issues/19) · [better test set #20](https://github.com/Zacaria/openmodelrouter/issues/20).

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

## Use with an agent

[Codex CLI](docs/codex-desktop.md) · [Hermes](USE-WITH-HERMES.md) · [Claude Code](docs/claude-code.md) · [OpenCode and Goose](docs/harbor.md) · [Decision-only Hermes integration](integrations/hermes-omr-decide/)

The gateway supports `/v1/chat/completions`, `/v1/responses` and `/v1/messages`; the backend must support the requested protocol. There is no silent fallback or automatic retry. See [the gateway guide](GATEWAY-GUIDE.md) for setup, receipt semantics, cost reporting and offline checks, and [public history](PUBLIC-HISTORY.md) for the repository's origin.

## Contributors

<!-- contributors:start -->

<a href="https://github.com/Zacaria"><img src="https://avatars.githubusercontent.com/u/5860751?v=4&s=96" width="48" height="48" alt="Zacaria"></a>
<a href="https://github.com/sunxiuguo"><img src="https://avatars.githubusercontent.com/u/32354149?v=4&s=96" width="48" height="48" alt="sunxiuguo"></a>
<a href="https://github.com/Phoenix0531-sudo"><img src="https://avatars.githubusercontent.com/u/102298876?v=4&s=96" width="48" height="48" alt="Phoenix0531-sudo"></a>
<a href="https://github.com/Sumit-tech01"><img src="https://avatars.githubusercontent.com/u/227530714?v=4&s=96" width="48" height="48" alt="Sumit-tech01"></a>
<a href="https://github.com/resassance"><img src="https://avatars.githubusercontent.com/u/100444014?v=4&s=96" width="48" height="48" alt="resassance"></a>

<!-- contributors:end -->

## Releases

Publish GitHub releases with generated release notes:

```sh
gh release create <tag> --generate-notes
```
