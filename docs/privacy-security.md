# Privacy and security

## Invariants

- HTTP listener is fixed to `127.0.0.1`.
- No telemetry is emitted by Codex Session View.
- No API keys or authentication tokens are stored.
- Summary threads use `approvalPolicy: never` and read-only sandboxing.
- Unexpected App Server requests are rejected; no command or tool is auto-approved.
- HTML content is escaped before rendering. Model-provided HTML is not trusted.
- State updates use same-directory temporary files, `fsync`, and atomic replacement.
- Thread deletion removes only Codex Session View metadata.
- Uninstall preserves summaries/history unless explicit data purge is separately requested.

Detailed RPC errors are written to local logs and exposed through `doctor`; normal reader pages use
short retryable messages.
