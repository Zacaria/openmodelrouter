# Testing a router

OMR’s automatic routing is experimental and does not yet reliably beat a well-chosen fixed mid-tier model. A router is useful when it improves the cost–quality trade-off against a fixed model suited to the same work, not just against the most expensive model. This guide separates what the existing sets show from what a stronger test needs. See [issue #20](https://github.com/Zacaria/openmodelrouter/issues/20) to contribute a task, selection method or critique.

## Choose a test set

| Set                                                                 | Use and limitation                                                                                                                                           |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [Short validation tasks](../tools/savings/tasks/validation/)        | Automatically checked, but too easy to test when a strong model is needed: Haiku solved all of them in the published Claude campaign.                        |
| [Tuning tasks](../tools/savings/tasks/tuning/)                      | Used to tune the router. Never use these as independent validation.                                                                                          |
| [SWE-bench conversations](../tools/savings/swebench-chat-tasks.txt) | Seven-message sessions, but the 16 Python tasks were selected from earlier GPT results at two extremes; they are public and could have appeared in training. |
| [Terminal-Bench tasks](../tools/savings/tbench-tasks.txt)           | Broader terminal work, but the same fixed model's solved count moved by five tasks between dates. Infrastructure and sampling add noise.                     |

See the [campaign index](../results/README.md), each campaign's `campaign.json` (`task_set`, `method`, `limits`, `missing` and prices), and the [measurements](savings.md) before comparing. For a better set, fix the selection rule before seeing router results; keep tuning and validation separate. Include small-model successes, cases where only the strong model succeeds, and intermediate cases, multiple languages and multi-message work. Provide an automatic check for each task; verify that it fails on the starting state and passes on a reference solution. Prior model results used for selection can bias the set: disclose them and do not claim it represents the whole benchmark.

## Design the comparison

Run the **same tasks and repetitions** with the router and fixed small, mid-tier and strong models; identify model versions, effort, client, prompt, tools, timeouts, cache, pricing and environment. For example, Haiku, Sonnet and Opus are three fixed controls for the Claude runner below. Record the router's actual model choices too. Fixed controls should match the agent and conditions as closely as possible; report differences rather than assuming equivalence.

Predeclare the number of repetitions, evaluation and exclusion rules. Use multiple independent repetitions per task, alternate or randomize arm order and keep the task/series pairing. Two runs per task are a starting point, not enough to establish a small difference: report uncertainty, per-task outcomes and paired disagreements, and increase repetitions or sample size if a decision requires greater confidence. Count genuine failures; document infrastructure failures, exclusions and replays rather than quietly dropping them. Don't tune on the final validation set.

Report quality and cost together: solved/attempted, total and per-solved cost, failures, latency, request counts and model selection. Include all decision, retry and reviewer costs when available. Specify API-equivalent estimates versus actual billing, pricing and cache assumptions; missing usage is unknown, not zero. A cheap run that fails more tasks is not automatically a saving.

## Inspect published results offline

From the repository root, no credentials or model calls are needed:

```sh
python3 -B tools/results.py list
python3 -B tools/results.py compare swebench-chat/2026-11-26__sol-omr-terra omr-harness terra-harness
python3 -B tools/results.py compare swebench-chat/2026-11-26__sol-omr-terra omr-harness sol
python3 -B tools/results.py check
```

`compare` uses only task/series pairs present in both arms. Default `final` replaces eligible trials with their replays; add `--view first` for the first-pass view or `--json` for machine-readable output. Check unmatched or unjudged trials and missing usage separately in the campaign: a matched comparison is not necessarily a complete campaign, and the published conversation costs omit unmetered requests. `check` validates the public format, privacy patterns and registered published totals; declared gaps are reported, not silently corrected. It does not prove that the experiment or task checks are sound.

## Run a benchmark

**Paid / quota-consuming:** the following calls Claude Code and may consume subscription quota or incur provider charges. It also executes agent-generated commands on the host. Use a disposable isolated environment with no private files or credentials beyond those needed for the provider. Obtain explicit authorization and set a budget before starting. Never run this as an offline check.

As one runnable example, install the dependencies in [`requirements-s1d1.txt`](../requirements-s1d1.txt), have Claude Code installed and authenticated with access to the named models, and provide local s1d1 weights. Replace the two paths with your own private run directory and weights. The runner uses the existing short validation set and runs the four arms for three series:

```sh
python3 -B tools/savings/claude_run.py run /path/to/private-runs --weights /path/to/s1d1-weights --series 3 --arms haiku,sonnet,opus,omr
```

This is a smoke comparison, **not** a sufficient router benchmark: those tasks are too easy, and the runner's fixed Haiku effort is `low` while Sonnet and Opus use `medium`. For a stronger study, control and disclose effort and use the selection protocol above. Versions, provider access, prices and quotas can change. For other harnesses and their setup, see [measurements](savings.md) and [Harbor](harbor.md).

## Submit evidence

A few new tasks with reliable checks or a reasoned criticism are useful even without paid runs. Open a pull request or contribute to [issue #20](https://github.com/Zacaria/openmodelrouter/issues/20), including selection, reproducibility steps, versions, controls, repetitions, results and limitations. For a full campaign, follow the [results format and publication steps](results-format.md): one row per trial or explicitly identified aggregates, `campaign.json`, and an index link. Keep failures and exclusions with reasons; retain unknown fields as `null`. Keep raw traces, prompts, conversations, credentials, personal data and machine paths out of Git. Run `python3 -B tools/results.py check` from the repository root before submission.
