# Contributing

Thanks for helping improve Nitro AI Judge CLI.

## Before You Start

- Use GitHub Issues for reproducible bugs and focused feature requests.
- Report vulnerabilities privately as described in [SECURITY.md](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/SECURITY.md).
- Follow the [Code of Conduct](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/CODE_OF_CONDUCT.md).

## Development Setup

Use Python 3.10 or newer. The editable install includes Textual and aiohttp.

```bash
git clone https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli.git
cd nitro-ai-judge-cli
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --editable .
```

Run the test suite with:

```bash
python -m unittest discover -s tests -v
```

Build the manager and run the opt-in Linux Docker check with:

```bash
docker build -f manager/Dockerfile -t naij-play-manager:dev .
NAIJ_DOCKER_INTEGRATION=1 NAIJ_PLAY_MANAGER_IMAGE=naij-play-manager:dev \
  python -m unittest discover -s tests/integration -v
```

Do not run Docker integration against a machine with an existing Play manager;
the test skips rather than replacing one. Windows and macOS host unit tests run
in CI, but Docker Desktop behavior needs a real Desktop smoke before it can be
claimed as verified.

## Edit the English and Romanian guides

Use Node 24 and npm from the repository root:

```sh
npm --prefix site ci
npm --prefix site run dev
npm --prefix site run build
npm --prefix site run preview
```

Open the printed URL under `/nitro-ai-judge-cli/`. Edit `site/src/content/docs/`
and the matching files under `ro/` together. Keep commands and kernel labels
literal. Check both versions with the language selector, keyboard, search and
a narrow viewport. The build rejects missing translations and stages selected
media and licensed fonts. Edit originals, not `site/public/media/` or `site/dist/`.
See the [capture guide](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/assets/README.md).

## Release checklist for maintainers

The [publication workflow](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/.github/workflows/publish.yml)
runs host tests, package checks, manager builds and Linux integration. Main
updates only the `edge` manager tag. For a release, choose a **new** version
in `pyproject.toml` and add matching `docs/release-notes-VERSION.md`.
Run the tests and isolated Docker check above, then in a clean checkout:

```sh
python -m pip install --upgrade build twine
python -m build
python -m twine check dist/*
NAIJ_VERIFY_DIST=1 python -m unittest discover -s tests -p test_packaging.py -v
```

Review the rendered description, including the versioned media. After review,
push only the matching new `vVERSION` tag. The workflow publishes the immutable
amd64/arm64 GHCR version and promotes the minor and `stable` tags before PyPI
trusted publishing in the `pypi` environment and the GitHub release. Never
reuse a version or upload an existing PyPI filename.

## Shared runtime digest updates

The [runtime pin updater](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/actions/workflows/update-runtime-pins.yml)
checks GHCR's public `stable` notebook and proxy tags once an hour. It can also
be run manually from Actions. The tags must identify the same published runtime
version and revision and match both exact release tags. It opens or updates a
single pull request with immutable digest pins and preserves the previous pins
for existing workspaces. Review and merge it like any other change; a new CLI
release is still required to distribute the manager update to stable users.

Enable **Allow GitHub Actions to create and approve pull requests** in
Settings > Actions > General > Workflow permissions for the repository.
The updater uses its scoped `GITHUB_TOKEN`, never approves or merges its own
PRs, and requires no cross-repository secret. Approve the automated PR's CI
runs if GitHub requires approval.

Changes to the runtime's main branch do not update the stable images. Publish
a new tested runtime release upstream before running the updater.

## Pull Requests

- Keep each change focused and avoid unrelated refactors.
- Add or update tests when behavior changes.
- Preserve the canonical `naij` command and the deprecated `nitro-cli`
  compatibility entry point.
- Keep competition Docker calls inside the manager backend. Host Play commands
  and the TUI must use the shared manager client.
- Never expose credentials in Compose values, URLs, logs, dashboard HTML, or
  test fixtures.
- Run the complete test suite before submitting.
- Explain the problem, the chosen fix, and any user-visible changes in the
  pull request.

By contributing, you agree that your contributions will be licensed under the
repository's [MIT License](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/LICENSE).
