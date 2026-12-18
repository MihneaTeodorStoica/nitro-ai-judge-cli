---
name: naij-python-cli
description: Develop and test the Nitro AI Judge CLI Python stack. Use for naij commands, argument parsing, interactive shell, completions, Nitro API access, cached/offline state, JSON output, data downloads, submission feedback, authentication, and cross-platform Python changes.
---

# NAIJ Python CLI

## Find the owning layer

Resolve paths from the repository root, not from this skill directory.

- Start at `src/nitro_ai_judge_cli/cli.py` for argparse, selection resolution, and command dispatch; `shell.py` and `completion.py` for interactive command behavior.
- Read `api.py` for authentication and Judge requests, `state.py` for scoped storage and selection, `contests.py` for tasks/downloads, and `submissions.py` for upload and feedback.
- Read `json_output.py`, `docs/json-output.schema.json`, and the automation guide at `site/src/content/docs/automation.md` for machine-readable behavior.
- Route competition Play changes through `play.py` and `play_manager_client.py`; load `naij-play-runtime` or `naij-manager-api` as appropriate.

## Preserve contracts

- Keep Python 3.10 compatibility: avoid stdlib APIs and syntax introduced later unless guarded. Use the existing setuptools/argparse setup and avoid adding new dependencies by default.
- Keep `naij`, `python -m nitro_ai_judge_cli`, and the deprecated `nitro-cli` alias consistent. The legacy warning belongs on stderr.
- Distinguish a display task number from its backend ID. Preserve submission mode alongside IDs. Explicit targets win for an invocation without silently changing the saved selection.
- Keep JSON output separate from human rendering: one versioned document on stdout, diagnostics/progress on stderr, no partial JSON on failure. Preserve the documented complete-report exception for `doctor --json`.
- Treat offline snapshots as cached, never fresh. Preserve the state-root precedence and atomic private-file writes; do not overwrite unreadable credentials.
- Mock authentication and requests in tests. On expired credentials, preserve the bounded refresh/retry behavior; do not turn an access denial into a retry loop.
- Treat submissions, final selection, downloads and account changes as explicit user actions. Resume a wait by submission ID instead of uploading again after a timeout; never submit during testing.

## Verify

From a virtual environment at the repo root, install the same test dependencies as `.github/workflows/publish.yml`:

```sh
python -m pip install -e . "jsonschema>=4,<5" "openapi-spec-validator>=0.7,<1" "PyYAML>=6,<7"
python -m unittest discover -s tests -p test_cli.py -v
python -m unittest discover -s tests -p test_api.py -v
python -m unittest discover -s tests -v
```

Select neighboring tests based on the changed code. Use `unittest` and the existing subprocess/request mocks, redirect stdout/stderr separately, and use temporary state directories. Cover explicit and inherited targets, offline/denied/timeout behavior, exit status, and alias parity when relevant. Update matching English and Romanian guides when user-facing behavior changes.
