# Codex Session View

Codex Session View is a local, explicitly opt-in reader that makes long Codex responses and their
turn-level code changes easier to read. Normal Codex threads do nothing. Typing
`$codex-session-view` in one thread tracks only that thread and immediately opens a loopback-only
rich reader backed by Codex App Server. An optional structured context summary is generated in the
background on an ephemeral fork and never blocks the conversation from opening.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/Venkatesh24-7/codex-session-view/main/release/install.sh | bash
```

Installer downloads release assets from GitHub, verifies SHA-256, installs atomically, preserves
prior versions for rollback, and runs local health checks.

## Product guarantees

- Conversation source of truth: Codex App Server `thread/read(includeTurns=true)`.
- Local state contains tracking metadata and generated summaries, not transcript copies.
- Reader binds to `127.0.0.1`; never `0.0.0.0` by default.
- Summary generation uses `approvalPolicy: never`, read-only sandboxing, and rejects tool requests.
- Original conversation is never modified to create summaries.
- No telemetry, API-key storage, or network dependencies.
- Removing a saved thread never deletes its underlying Codex thread.

## Development

```bash
python3 -m unittest discover -s tests -v
PYTHONPATH=app python3 -m codex_session_view.cli version
PYTHONPATH=app python3 -m codex_session_view.cli doctor
```

Repository code is developed and tested independently from the installed Skill. Use the local
installer only after checks pass.

## Local installation

```bash
./scripts/install-local.sh
~/.local/bin/codex-session-view doctor
```

Installer stages `~/.local/share/codex-session-view/releases/1.0.5`, atomically switches `current`,
backs up discovered older Skill copies outside Skill discovery, preserves unrelated hooks, migrates
only explicitly tracked metadata, and restarts loopback reader. Existing summaries remain intact.

Uninstall removes integration while preserving data:

```bash
codex-session-view uninstall
```

## CLI

```text
codex-session-view version
codex-session-view status
codex-session-view doctor
codex-session-view open [thread-id]
codex-session-view list
codex-session-view summary [thread-id]
codex-session-view delete <thread-id>
codex-session-view update --source /path/to/extracted-release
codex-session-view rollback [version]
codex-session-view uninstall [--yes]
```

## Release

```bash
./scripts/build-release.sh
```

Produces deterministic `release/out/codex-session-view-1.0.5.tar.gz` and `SHA256SUMS`. Office
bootstrap lives at `release/install.sh` and defaults to GitHub Release assets. Mirrors can set
`CODEX_SESSION_VIEW_BASE_URL` to another HTTPS release directory.

## Layout

- `app/codex_session_view/` — reader service, App Server client, worker, CLI, diagnostics.
- `web/` — source reader UI.
- `skill/` — installed Skill guidance and hook entry point.
- `scripts/` — installation, release, upgrade, and uninstall operations.
- `tests/` — unit and protocol-contract tests using sanitized fixtures.
- `docs/` — architecture, compatibility, privacy, and operations.

The supported Codex Desktop direction and its privacy gates are documented as a deliberately
separate [proof of concept](docs/desktop-poc.md); it is not part of the 1.0 local core.
