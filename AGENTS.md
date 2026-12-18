# Agent guide

Read [CONTRIBUTING.md](CONTRIBUTING.md) and the existing implementation/tests before changing behavior. Treat this checkout, not a generic framework example, as the source of truth.

## Project skills

Load the matching skill in `.agents/skills/` when working in these areas. If your client does not discover project skills automatically, read the linked `SKILL.md` directly. Use multiple skills for cross-layer changes.

| Skill | Use for |
| --- | --- |
| [naij-python-cli](.agents/skills/naij-python-cli/SKILL.md) | Python CLI, Nitro API, state, selection, JSON, downloads, submissions |
| [naij-textual](.agents/skills/naij-textual/SKILL.md) | Textual TUI, keyboard navigation, async workers, Pilot tests |
| [naij-manager-api](.agents/skills/naij-manager-api/SKILL.md) | aiohttp manager, SQLite operations, dashboard, reverse proxy, OpenAPI |
| [naij-play-runtime](.agents/skills/naij-play-runtime/SKILL.md) | Docker/Podman lifecycle, image pins, GPU, JupyterLab, Colab |
| [naij-docs-site](.agents/skills/naij-docs-site/SKILL.md) | Astro/Starlight documentation, English/Romanian translations, media |
| [naij-release-ci](.agents/skills/naij-release-ci/SKILL.md) | GitHub Actions, packaging, versioning, GHCR/PyPI releases |
| [find-skills](.agents/skills/find-skills/SKILL.md) | Discover other agent skills when asked |

The six `naij-*` skills are maintained in this repository. Leave the skills CLI-managed `skills-lock.json` unchanged when editing them.

## Non-negotiable boundaries

- Preserve Python 3.10+ and the canonical `naij` entrypoint; retain documented legacy compatibility.
- Host competition commands and the TUI use the shared manager client. Only the manager lifecycle layer controls the host engine to manage the manager itself.
- Use temporary state, fake services and synthetic data for routine tests. Never make a real Nitro submission, use someone else's credentials, delete a workspace, or publish a release as a side effect of testing.
- Do not expose secrets in URLs, logs, Compose values, screenshots, diagnostics, or fixtures.
- Report which tests actually ran; do not claim a mocked test proves a real container, GPU or remote Colab workflow.
