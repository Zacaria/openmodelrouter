# Contributing

Use Conventional Commits for commit messages and pull request titles:
`type(scope)!: description`. Use a lowercase type (such as `feat` or `fix`); the scope and breaking-change `!` are optional. A scope uses letters, digits, `.`, `_`, `/` or `-`. Include a nonempty description after the colon and space.

Examples:
- `feat(gateway): add route selection`
- `fix!: change the default configuration`

Pull requests check the title, every commit message and code lint. Run the relevant checks in `AGENTS.md` and the lint commands below before submitting:

```sh
uvx ruff@0.17.8 check .
npx --yes @biomejs/biome@2.6.12 lint .
TAURI_CONFIG='{"bundle":{"externalBin":[],"resources":null}}' cargo +1.91.1 clippy --manifest-path desktop/src-tauri/Cargo.toml --all-targets --locked -- -D warnings
```

Rust lint requires Rust 1.91.1 with Clippy and the Linux native libraries listed in `.github/workflows/desktop-build.yml` (or the equivalent platform dependencies). Optionally run `lefthook install` once to check staged files and commit messages on commit, and lint on push. The pre-push hook runs Clippy only on Linux when the pinned toolchain, compiler and native libraries are available; otherwise run it separately in a suitable environment. CI always checks Clippy.
