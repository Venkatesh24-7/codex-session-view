---
name: codex-session-view
description: Explicitly save the current Codex thread into a minimal local visual reader. Use only when the user invokes $codex-session-view or explicitly asks to open, inspect, diagnose, list, or remove a saved Codex View thread. Activation marks only the current thread as tracked; the local reader then uses Codex App Server as the source of truth for conversation history and on-demand structured summaries.
---

# Codex Session View

Treat this as an explicit opt-in reader. Never turn it into an automatic dashboard.

## Explicit activation

When invoked as `$codex-session-view` inside a Codex thread:

1. Let lifecycle hook identify and mark exact current Codex thread as tracked.
2. Do not run shell scripts, write summary JSON, parse transcript files, or open browser yourself.
3. Reply briefly that Codex Session View is preparing thread and will open when initial context summary is ready.

After activation turn completes, trusted local hook launches reader worker. Worker reads conversation
through `codex app-server`, generates structured summary on an ephemeral summary thread/fork, saves
only local metadata, and opens reader.

## Boundaries

- Codex App Server `thread/read(includeTurns=true)` is conversation source of truth.
- Activation turn must not appear in reader or influence summary.
- Never open browser or store state for ordinary unselected chats.
- Summary refresh is manual after initial activation.
- Prefer `gpt-5.6-terra` with `medium` effort only when `model/list` reports availability.
- Never modify original conversation for summary generation.
- Never expose hidden reasoning or tool activity.
- Keep file changes inside response turn that produced them.
- Render safe Markdown; never trust model HTML.
- Keep metadata under `~/.local/share/codex-session-view/`.
- Removing reader metadata must not delete underlying Codex thread.
- Do not install network dependencies.

## Manual controls

```bash
codex-session-view status
codex-session-view doctor
codex-session-view open
codex-session-view summary
codex-session-view update --source /path/to/release
codex-session-view rollback [version]
codex-session-view list
codex-session-view delete <thread-id>
codex-session-view version
codex-session-view uninstall
```
