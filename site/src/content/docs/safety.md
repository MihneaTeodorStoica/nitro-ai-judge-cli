---
title: Accounts and safety
description: Know what logout removes, where naij stores credentials and what other Play notebooks can read.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

Sharing a contest with your class? Send the contest reference, not a login, notebook URL or copy of your state directory. Each student should use their own account, local engine and workspace.

## Which account did I disconnect?

`naij login` saves Nitro access and refresh tokens. When possible, the CLI refreshes an expired access token. Installation, login and token refresh can synchronize credentials to the Play manager through its authenticated API. The browser may still ask for a separate **Nitro Contestant Cloud** login before opening JupyterLab.

| Action | What changes |
| --- | --- |
| `naij logout` | Removes the CLI credentials only. The manager’s copy, selection, cache, history and workspaces remain. |
| **Disconnect Nitro** in the dashboard | Deletes the Nitro credentials stored by the manager. It does not sign out the CLI or delete files. |
| Sign out of the LAN dashboard | Ends that browser session only. Other browsers and the manager’s Nitro connection stay active. |
| `naij play manager sync-credentials` | Sends the saved CLI credentials to the manager again. Use it to reconnect, not to sign out. |

To remove both saved Nitro connections, choose **Disconnect Nitro** and run `naij logout`. End any separate browser sessions too. Neither action removes Google credentials. To forget a saved selection, use `naij use --clear`; to remove cached Judge records, use `naij cache clear all`. Neither clears shell history.

## Trust every notebook on the engine

The manager controls containers through the local engine socket. Use a trusted manager image and keep the default loopback address. For [LAN access](/nitro-ai-judge-cli/play/), use TLS and the separate dashboard token. The dashboard checks the host and origin, protects browser actions against forged requests and limits LAN login attempts. Never put credentials in a URL or share your CLI token.

**Every Play notebook can read, replace or delete the shared Google credential**, including a contest-specific notebook without a Colab launcher. Only run code you trust. Play mounts the engine volume `naij-play-colab-account` at `/home/jovyan/.config/jupyterlab-colab` in notebooks, not submission proxies. It starts empty and does not import desktop credentials. Project files, remote runtime assignments and sync history remain separate per workspace. Changing `--state-dir` does not isolate engine volumes.

Check contest rules before using [Colab](/nitro-ai-judge-cli/colab/). Files you select can go to Google, and remote changes can overwrite local files. Back up your work and release remote runtimes before stopping Play. Stopping a container does not guarantee billing stops.

Deleting one workspace does **not** clear the shared credential. To reset it for **all** notebooks on this engine:

1. Save your work, release remote runtimes and use `naij play ls` to find affected workspaces.
2. For each one, replace `ORG/COMP` with its reference and run `naij play delete-container ORG/COMP`. This keeps workspace files. Stopping alone does not detach a volume.
3. `naij` has no command to remove the shared account volume. In your container engine, remove **only** `naij-play-colab-account`. The next notebook gets a new empty volume.

## Protect local files

The default directory is `~/.naij/`. On systems with Unix permissions, the directory is private (`0700`); credentials, context and history files are owner-only (`0600`). Keep these files out of repositories, notebooks and support attachments.

| Path under `~/.naij/` | Contents |
| --- | --- |
| `state.json` | CLI credentials |
| `context.json`, `history` | Saved selection and interactive shell history |
| `play-manager/manager.json`, `play-manager/compose.json` | Manager endpoint, image and generated configuration |
| `play-manager/cli-api-token` | Private CLI bearer token (`0600`) |
| `play-manager/dashboard-login-token` | Separate LAN dashboard token (`0600`, LAN only) |
| `contestant-cloud/` | Read-only migration source for 2.x environments |

The manager keeps its own credentials, operation history and workspace metadata in the private SQLite volume `naij-play-manager-state`. This is not your notebook volume. [Removing the manager](/nitro-ai-judge-cli/play/) does not erase it.

The CLI writes private state through a temporary file in the same directory, flushes it to disk and atomically replaces the old file. If it reports unreadable credentials, it leaves them in place. Move the reported file to a private backup, then run `naij login`. Corrupt context is ignored with a warning; `naij use --clear` resets it.

## Move from older versions

- Use `naij` in new scripts. The deprecated `nitro-cli` executable delegates to the same entry point until 4.0.0. Generated completions register both names; there is no legacy Python import package.
- State path priority is `--state-dir`, `NAIJ_STATE_DIR`, `NITRO_STATE_DIR`, then `~/.naij/`. For example, `naij --state-dir /private/path login` selects a directory for that invocation. Use the same root for later commands.
- With default paths, if only `~/.nitro-cli/` exists, the CLI renames it to `~/.naij/`. If both exist, it uses the new directory, leaves the old one alone and warns once per process. If the rename fails, it uses the old path for that run and prints manual migration instructions. Setting either state-directory variable disables automatic migration.
- Replace `NITRO_API_BASE_URL` and `NITRO_SUBMISSION_PROXY` with `NAIJ_API_BASE_URL` and `NAIJ_SUBMISSION_PROXY`. The old names have lower priority in 3.x. See [backend and proxy precedence](/nitro-ai-judge-cli/automation/).
- Replace `naij play up ORG/COMP` with `naij play ORG/COMP` and `naij play down ORG/COMP` with `naij play delete-container ORG/COMP`. The old names are deprecated aliases. The per-contest `--port`, `--proxy-port` and `--bind` flags are retired. Set `--bind` and `--port` on `naij play manager install` instead. Keep old workspace volumes until [Play migration](/nitro-ai-judge-cli/play/) finishes.

## Report a security problem privately

Security fixes target the latest release. [Send a private vulnerability report](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/security/advisories/new), not a public issue. Include the affected version, steps, impact and any suggested mitigation. Omit real credentials and personal data. See the [security policy](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/SECURITY.md).
