# Architecture

```text
$codex-session-view
  -> UserPromptSubmit hook marks exact session/thread
  -> activation turn completes
  -> Stop hook launches background worker
  -> thread/read(includeTurns=true)
  -> thread/fork(ephemeral=true)
  -> model/list selects Terra/medium when available
  -> structured summary turn (no approvals, read-only, no tools)
  -> atomic local metadata write
  -> loopback reader opens
```

The App Server is authoritative for turns, messages, timestamps, and completed per-turn file
changes. Codex Session View stores only tracked-thread metadata, summaries, timestamps, and local
service metadata.

The activation turn is excluded by exact turn id. A migration alias supports older
`tracking_turn_id` metadata.
