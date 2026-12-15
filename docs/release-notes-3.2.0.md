# 3.2.0 — contest workflow improvements

Manager API v1 and minimum CLI compatibility remain unchanged.

## Added

- Read-only `naij doctor` with configuration provenance, expiry/permission hints,
  bounded connectivity checks, and aggregate status.
- Schema-versioned `--json` for read-only entity, context, and Play commands.
- `naij play ls`, filtered/paginated operation history, exact-ID operation
  inspection/wait/cancellation, and detached mutations with `--detach`.
- Replayable streaming uploads, disk-spooled atomic downloads, raw stdout task
  downloads, response-size limits, and safe dynamic category completion.
- Checked-in and served OpenAPI 3.1 contract with schema/route parity tests.
- Play dashboard competition groups for Running, Future, and Past, sorted by
  Judge schedule without changing workspace status or actions.
- TUI filesystem suggestions, Overview match navigation, contextual footer/help,
  Play progress/cancellation, and follow/pause logs with bounded retention.
- A dismissible welcome on the first interactive TUI run. Set
  `NAIJ_NO_GREETING=1` to skip it.
- Seeded real-UI screenshots and a ten-second keyboard GIF.

## Fixed

- Native path/tilde handling, proxy source validation, archive warnings,
  compact Help/Download dialogs, offline rows, selection/detail consistency,
  and selected pending-submission polling.
- Submission cache query identity and scoring-mode preservation.
- Confirmed set/unset-final controls with stale-selection guards.
- SPDX metadata, bundled font licenses, and development image publication branch.
- Background refreshes no longer override queued TUI tab selections.
- Windows multipart replay now checks file metadata consistently.
- NVIDIA GPU detection now supports CDI for Podman and native Docker GPU
  requests, while keeping CPU-only launches and explicit GPU requirements.
- New fallback workspaces use Nitro's pinned December template images.
  Both official underscore and older hyphenated contest tags are supported.

## Release tooling and remaining gates

- Stable publication requires the host matrix, verified wheel and sdist,
  ARM64 manager smoke under QEMU, and native Docker integration.
- Arch chroot and AUR maintainer verification remain open. No runtime
  walkthrough video is included.
- Judge and Contestant Cloud behavior was checked against pinned contracts and
  disposable fixtures. Live staging verification remains open.
