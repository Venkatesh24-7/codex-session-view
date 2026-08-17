# Operations

`codex-session-view doctor` checks CLI discovery, App Server handshake, model selection, Skill
installation, duplicate Skills, hook registration, loopback port ownership, daemon PID, and storage
writability.

Logs live under `~/.local/share/codex-session-view/logs/`. Tracked metadata lives under
`~/.local/share/codex-session-view/tracked/`. Skill backups live under
`~/.local/share/codex-session-view/backups/skills/`, outside Skill discovery.
