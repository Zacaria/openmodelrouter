# Open Model Router

Local model router: loopback gateway (`omr.py`, protocol in `GATEWAY-SPEC.md`) and OMR Desktop (Tauri app in `desktop/` with the gateway embedded as a sidecar). `site/` is the landing, deployed at https://open-model-router.vercel.app/. Start with `docs/STATE.md`: what works, what the measurements say, what is left.

## Public repository

This is the working repository, and it is public: every commit, branch, pull request and CI log can be read by anyone, for good.

- Never commit secrets, machine paths, LAN or tailnet hosts, personal data, client names, private conversations or task-tracker ids. Use `127.0.0.1` or a placeholder in examples. Read the diff, binaries included, before each push.
- Never import objects from the private history that preceded this repository (`PUBLIC-HISTORY.md`): no merge, no cherry-pick with ancestry, no push of an old branch. Port old work as a new commit.
- GitHub-hosted runners only. Never attach a self-hosted runner: a pull request could run code on it.
- Workflows stay read-only and without secrets. No `pull_request_target`.
- Raw run logs and host evidence stay out of Git. Commit the summary and the aggregated results.

## Checks

`uv run --no-project -p 3.13 --with pyinstaller --with packaging --with-requirements requirements-s1d1.txt python -B -m unittest discover` runs all root tests (PyInstaller packages the Desktop sidecar; `test_pi_ai*` read its archives; `test_desktop_chat` also needs Node). `python3 -B tests/test_landing.py` checks the landing. `tests.yml` runs the offline checks on every push to `main` and every pull request.

Desktop builds: `desktop/README.md` and `ci/DESKTOP-CI.md`. `desktop-build.yml` builds Linux and Windows by hand, for a release candidate only. macOS builds and signing run on a Mac with `desktop/scripts/sign_macos.sh`, never in GitHub Actions. `python3 omr.py serve --config PATH --port 8765` starts the gateway.

## Boundaries that stay

Loopback only. No prompts, credentials or private conversations in receipts or logs. Credentials are not forwarded unless the route says so explicitly, over TLS. Refuse explicitly instead of falling back silently. Command decisions need explicit public-prompt consent; a command is not a sandbox. No social posting, no extra billing, no export of private data.

## Lessons
