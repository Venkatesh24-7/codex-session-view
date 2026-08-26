# Changelog

All notable changes follow Semantic Versioning.

## [1.0.5] - Unreleased

### Changed

- Saved threads now live in a searchable, independently scrolling sidebar instead of a modal.
- Reader uses a warm, Medium-inspired dark palette and reading-focused typography.
- Expanded turns safely render user request Markdown alongside the Codex response.
- Activation opens the readable conversation immediately while optional initial summary generation
  continues in the background.
- Summary is now a compact, collapsible supporting panel; rich responses and turn-level code changes
  are presented as the primary product surface.

### Fixed

- Summary update action stays compact instead of stretching with summary content.
- Activation acknowledgements are excluded even when Desktop reports a hook turn ID that differs
  from the App Server conversation turn ID.
- Hook workers now inherit installed application path, allowing activation summaries and browser
  opening from lifecycle hooks.
- Ephemeral summary forks request paginated responses required by current App Server schemas.

## [1.0.0] - 2026-08-17

### Added

- Production repository extracted from installed v9 prototype.
- App Server compatibility adapter for legacy kebab-case and current camelCase sandbox schemas.
- Structured diagnostics, atomic metadata storage, and contract tests.

### Changed

- Unified product version across CLI, App Server client, service health response, and release files.
- Reader errors use stable user-facing codes; internal details stay in logs and `doctor` output.
