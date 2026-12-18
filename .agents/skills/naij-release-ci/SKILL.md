---
name: naij-release-ci
description: Work on NAIJ's GitHub Actions, Python setuptools packaging, multi-architecture manager Docker builds, GHCR runtime digest updates, immutable version tags, PyPI trusted publishing, and release validation. Use for CI failures, release preparation, version changes, and workflow reviews.
---

# NAIJ release and CI

Read the release checklist in `CONTRIBUTING.md`, `.github/workflows/publish.yml`, `scripts/release_policy.py`, `pyproject.toml` and `src/nitro_ai_judge_cli/play_protocol.py` before proposing changes.

## Keep release invariants

- Main pushes publish manager `edge` only after CI gates; stable releases require a new matching `vX.Y.Z` tag and nonempty `docs/release-notes-X.Y.Z.md`. Never reuse an immutable version or PyPI filename.
- When preparing a new CLI version, check the package version, manager version and default exact manager image together, plus release tests and generated OpenAPI metadata. Keep API compatibility fields independent of release version; do not bump protocol compatibility without a breaking contract change.
- Preserve Python 3.10/3.12 checks across Linux, macOS and Windows. Keep package license metadata, bundled fonts, README assets, both entrypoints and manager import/Compose checks intact.
- Keep the manager's AMD64 and ARM64 build/verification, serialized stable promotion, rollback prevention and trusted PyPI publishing. Scope job permissions and do not interpolate untrusted issue/PR text into shell scripts.
- Runtime fallback updates are a separate pipeline: `scripts/update_runtime_pins.py` validates the upstream stable image pair and archives old digests, then `.github/workflows/update-runtime-pins.yml` opens/updates a PR. Do not turn it into a release or auto-merge path. Upstream main commits are not a published runtime.
- Keep package publishing, registry promotion, release/tag creation, and repository settings changes out of ordinary development and testing. Prepare or review a PR unless the user explicitly authorizes publication.

## Validate

Use a clean virtual environment and the same dependency versions as CI. Check the release policy and updater without publishing:

```sh
python -m unittest discover -s tests -p test_release.py -v
python -m unittest discover -s tests -p test_runtime_pins.py -v
python -m unittest discover -s tests -v
python -m pip install build twine
python -m build
python -m twine check dist/*
NAIJ_VERIFY_DIST=1 python -m unittest discover -s tests -p test_packaging.py -v
```

Run distribution checks against a clean `dist/` containing only artifacts from this checkout. For a deliberate release candidate run the validation subcommand of `scripts/release_policy.py` with its exact candidate tag/version, not a publish command. Inspect CI logs and preserve unrelated jobs; keep Docker integration isolated as described in `naij-play-runtime`. Report unresolved checks and any checks skipped due to missing engines or infrastructure.
