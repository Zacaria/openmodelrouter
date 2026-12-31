# Contributing

Use Conventional Commits for commit messages and pull request titles:
`type(scope)!: description`. Use a lowercase type (such as `feat` or `fix`); the scope and breaking-change `!` are optional. A scope uses letters, digits, `.`, `_`, `/` or `-`. Include a nonempty description after the colon and space.

Examples:
- `feat(gateway): add route selection`
- `fix!: change the default configuration`

Run the relevant checks in `AGENTS.md` before submitting a pull request.

For benchmark tasks, controls, comparisons and submissions, see [Testing a router](docs/testing-a-router.md). Contributions can be a task with a reliable automatic check, a test-set critique or a complete campaign; publish failures and limitations too. Keep raw traces, prompts, credentials and private data out of Git. Follow the [results format](docs/results-format.md) and run its offline check before submitting.
