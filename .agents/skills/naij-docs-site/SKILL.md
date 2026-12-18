---
name: naij-docs-site
description: Maintain NAIJ's Astro/Starlight GitHub Pages site and bilingual documentation. Use for Markdown or MDX guides, Astro components, localized navigation, CSS, accessibility, social cards, offline TUI/dashboard captures, README media, and documentation build or visual checks.
---

# NAIJ documentation site

Read `site/astro.config.mjs`, `site/package.json`, `site/prepare.mjs`, and the relevant repository guide before editing.

## Content and implementation

- Keep English pages in `site/src/content/docs/` and matching Romanian pages under `site/src/content/docs/ro/` with corresponding paths. The build rejects missing or extra translations. For a new page also review the Starlight sidebar.
- Use natural Romanian for prose, but keep CLI syntax, flags, command output, API identifiers, labels visible in the product and file paths literal. Verify commands against the implementation or `naij --help`; do not invent commands.
- Preserve static GitHub Pages deployment under `/nitro-ai-judge-cli/` with trailing slashes. Check locale-specific navigation, links and social metadata. Use the existing Starlight theme and components instead of bringing in another frontend framework.
- Make the advice actionable: distinguish offline browsing, actual Play, local Python, Colab and real submissions. Do not imply the fallback reproduces the original contest or grants protected data.
- Edit original assets in `docs/assets/` or the manager assets. `site/prepare.mjs` stages media, fonts and licenses into generated `site/public/media/`; do not manually edit generated media or `site/dist/`.
- Use the project's capture runbook `docs/assets/README.md` and offline synthetic fixtures in `scripts/capture-assets.py` for TUI/dashboard media. Never record accounts, auth, personal state, real submissions or private paths. Do not represent an offline capture as a real container test.

## Validate

Use Node 24+ and the checked-in package lock:

```sh
npm --prefix site ci
npm --prefix site run build
npm --prefix site run preview
```

Review the preview under the configured base path in both languages: links, sidebar, language switcher, keyboard navigation, focus visibility, search, responsive narrow view, readable text and images. For changed captures, inspect the actual rendered image/video before committing. If a browser or Node/lock install is unavailable, state which checks remain unverified instead of claiming visual/build success.
