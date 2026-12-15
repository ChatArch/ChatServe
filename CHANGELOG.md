# Changelog

## 0.3.0 - 2026-12-15

- Discover authorized worker entries and preview or save new tasks and additional targets from the CLI or standalone console. Registry updates are serialized, backed up and audited.
- Compare live candidates, review resource and route limitations, and recheck placement before selecting a stopped target. Selection never starts a service.
- Validate optional node-local runtime requirements and report GPU capacity. Legacy adapters continue to work with reduced diagnostics.

## 0.2.2 - 2026-12-15

This release includes the registered service console and storage views from the 0.2.0 and 0.2.1 development builds.

- Added a read-only FastAPI mount for the Glance workbench with per-operator access, host sessions, resource and task views, logs and a link to the standalone controller.
- Serialized changes to placement and lifecycle state across controller processes sharing a local ChatServe directory.

## 0.2.1 - 2026-12-13

- Restored drive summaries, block devices and mount sources from ChatGlance snapshots, including unmounted disks and last successful observations.
- Added raw disk counts and capacities, hardware search and mobile resource views. Missing GPU memory readings are explicitly marked.

## 0.2.0 - 2026-12-13

- Added the ChatLogin console, read-only ChatGlance server dashboard, typed ChatEnv provider and JSON status CLI.
- Added explicit SSH registrations, systemd user and tmux adapters, audited placement changes and lifecycle checks.

## 0.1.1 - 2026-08-22

### Added

- Top-level `--version`, `--tree`, and `--tree-brief` options backed by the shared ChatStyle Click registry.
- Bilingual CLI-tree documentation and direct tests for the reusable greeting function.

### Changed

- Explicitly named the public Click root `chatserve`.
- Required `chatstyle>=0.2.0,<0.3.0`, bounded package tooling dependencies, and removed the unused ChatEnv runtime dependency.
- Moved greeting generation behind `chatserve.operations.format_greeting()`.
- Changed publishing to a guarded default-branch tag workflow and expanded CI release gates.
