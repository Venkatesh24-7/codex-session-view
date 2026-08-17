# Changelog

All notable changes follow Semantic Versioning.

## [1.0.0] - Unreleased

### Added

- Production repository extracted from installed v9 prototype.
- App Server compatibility adapter for legacy kebab-case and current camelCase sandbox schemas.
- Structured diagnostics, atomic metadata storage, and contract tests.

### Changed

- Unified product version across CLI, App Server client, service health response, and release files.
- Reader errors use stable user-facing codes; internal details stay in logs and `doctor` output.
