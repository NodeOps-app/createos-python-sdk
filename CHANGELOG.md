# Changelog

All notable changes to `createos-sandbox` are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [Semantic Versioning](https://semver.org/).

## 0.3.0 (unreleased)

- Add HTTPS TAR/ZIP archive sources with stdin-only URLs, bounded extraction,
  and initialization cleanup.
- Add Git branch, tag, and full-commit revisions with detached checkouts.

## Deprecation policy

- Anything re-exported from `src/createos/__init__.py` is part of the public
  API.
- We are pre-1.0, so the API is allowed to break in MINOR bumps. PATCH releases
  normally contain bug fixes; 0.1.2 also changes the API key environment
  variable.
- Where possible, breaking changes are announced one minor before removal: the
  old surface keeps working, gains a `DeprecationWarning`, and this file points
  at the replacement.

## [Unreleased]

### Added

- Default source-created handles to `/workspace/repo` for buffered commands,
  streams, and managed processes; add SDK-side per-command directory overrides.
- Add create-time Git sources with credential-safe cloning and cleanup on initialization
  failure. Prepare the `0.2.0` minor release.
- Optional sandbox expiry through `CreateSandboxRequest.timeout_minutes`, with
  `expires_at` response fields and an optional final-minute SIGTERM warning.
- Reusable disk and full snapshot create, get, list, and delete operations,
  plus sandbox restoration through `CreateSandboxRequest.snapshot_id`.
- Checkpoint create, list, restore, and delete operations scoped to
  a running sandbox through `SandboxInstance.checkpoints`.
- Sandbox labels on create and response models, AND-matched label filtering in
  `list_sandboxes()`, and label merging through `SandboxInstance.set_labels()`.

### Fixed

- Redact plaintext sandbox access tokens from response representations to
  prevent accidental disclosure in logs.

### Changed

- Set the next package version to `0.2.0` on the minor release line.

### Added

- Sandbox access token creation, inspection, rotation, disabling, and a
  separate delegated credential handle.

### Fixed

- Remove credentials inherited from supplied HTTP clients on public requests.
- Bound error-response inspection to 4 MiB before buffering the response.

## [0.1.2] — 2026-09-16

### Changed

- `Client()` now reads its default API key from `CREATEOS_API_KEY`. Update
  environments that rely on the previous variable name.

## [0.1.1] — 2026-09-11

### Added

- Optional per-operation timeouts for file uploads and downloads.

### Fixed

- Repository-only artwork is excluded from source distributions.

## [0.1.0] — 2026-09-11

Initial release.

- `Client` with sandbox lifecycle (create, pause, resume, fork, destroy),
  command execution and NDJSON streaming, file transfer and snapshots,
  managed processes, networks, ingress previews, and custom templates.
- Typed wire-contract models, typed errors, and `py.typed`.

[Unreleased]: https://github.com/NodeOps-app/createos-python-sdk/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/NodeOps-app/createos-python-sdk/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/NodeOps-app/createos-python-sdk/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/NodeOps-app/createos-python-sdk/releases/tag/v0.1.0
