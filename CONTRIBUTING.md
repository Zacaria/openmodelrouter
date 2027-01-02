# Contributing

By taking part, you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).

Use Conventional Commits for commit messages and pull request titles:
`type(scope)!: description`. Use a lowercase type (such as `feat` or `fix`); the scope and breaking-change `!` are optional. A scope uses letters, digits, `.`, `_`, `/` or `-`. Include a nonempty description after the colon and space.

Examples:

- `feat(gateway): add route selection`
- `fix!: change the default configuration`

For benchmark tasks, controls, comparisons and submissions, see [Testing a router](docs/testing-a-router.md). Contributions can be a task with a reliable automatic check, a test-set critique or a complete campaign; publish failures and limitations too. Keep raw traces, prompts, credentials and private data out of Git. Follow the [results format](docs/results-format.md) and run its offline check before submitting.

Pull requests check the title, every commit message, formatting, lint, TypeScript types and the workflow files; everything but the title is checked again on `main`. A lint warning fails the check. Run the relevant checks in `AGENTS.md` and the commands below before submitting. The first two format the code, the others check it:

```sh
uvx ruff@0.17.8 format .
npx --yes @biomejs/biome@2.6.12 format --write .
uvx ruff@0.17.8 check .
npx --yes @biomejs/biome@2.6.12 ci --error-on-warnings .
npm ci --prefix desktop && npm run check --prefix desktop
npm ci --prefix site && npm run check --prefix site
npm ci --prefix desktop/provider-runtime && npm run check --prefix desktop/provider-runtime
python3 -B tools/results.py check
uvx --from actionlint-py==1.7.12.25 actionlint
cargo +1.91.1 fmt --manifest-path desktop/src-tauri/Cargo.toml --all -- --check
TAURI_CONFIG='{"bundle":{"externalBin":[],"resources":null}}' cargo +1.91.1 clippy --manifest-path desktop/src-tauri/Cargo.toml --all-targets --locked -- -D warnings
```

The Rust checks require Rust 1.91.1 with rustfmt and Clippy, and the Linux native libraries listed in `.github/workflows/desktop-build.yml` (or the equivalent platform dependencies). Optionally run `lefthook install` once to run the same checks locally: on the staged files and commit messages at commit time, and on the whole repository on push. The hooks run the Rust checks only on Linux when the pinned toolchain, compiler and native libraries are available; otherwise run them separately in a suitable environment. CI always runs them.

The contributor avatars in `README.md` are written by `.github/workflows/contributors.yml` after each push to `main`: do not edit between its two markers. It is the only workflow with write access (`contents: write` on its one job) and never runs on a pull request.

## Releases

1. Update the version in `desktop/package.json`, `desktop/package-lock.json`, `desktop/src-tauri/Cargo.toml`, `desktop/src-tauri/Cargo.lock` and `desktop/src-tauri/tauri.conf.json`.
2. Add the new version to `CHANGELOG.md`, then move `# Changelog` back to the first line:

   ```sh
   git fetch --tags
   npx --yes --package conventional-changelog@8.1.3 --package conventional-changelog-conventionalcommits@10.4.3 \
     conventional-changelog -p conventionalcommits -k desktop/package.json
   ```

3. Merge, then run `gh release create v<version> --generate-notes`. Desktop packages are published on the [website](https://open-model-router.vercel.app/), not on the release.
