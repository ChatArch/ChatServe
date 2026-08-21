# Changelog

## 0.1.1 - 2026-08-22

### Added

- Top-level `--version`, `--tree`, and `--tree-brief` options backed by the shared ChatStyle Click registry.
- Bilingual CLI-tree documentation and direct tests for the reusable greeting function.

### Changed

- Explicitly named the public Click root `chatserve`.
- Required `chatstyle>=0.2.0,<0.3.0`, bounded package tooling dependencies, and removed the unused ChatEnv runtime dependency.
- Moved greeting generation behind `chatserve.operations.format_greeting()`.
- Changed publishing to a guarded default-branch tag workflow and expanded CI release gates.
