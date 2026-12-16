---
title: Troubleshooting
description: Check your setup without changing it, recover a login, browse offline and get a stalled Play workspace running again.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

## Start with a read-only check

```bash
naij doctor
```

Look for the first failed check. The report covers versions, configuration sources, permissions, credential expiry, API reachability without signing in, Compose and container settings, and the installed manager’s identity, health and compatibility. A failed check gives a nonzero exit status, even with a complete `naij doctor --json` report.

This command does not log you in, refresh tokens, migrate files, change permissions, repair anything or start containers. If only Play checks fail, you can still [browse contests and tasks](/nitro-ai-judge-cli/contest/) without an engine.

## Login expired or access denied?

- **Expired login:** The CLI tries to refresh your access token. If it can’t, run `naij login` and try `naij contests --all` again. The [TUI](/nitro-ai-judge-cli/terminal/) retries once and then opens the login form if necessary.
- **Still getting `403` after refresh:** Judge denied access. Check that you chose the right account and contest and have permission to use those files. Ask the organizer if you’re unsure. Repeated logins and fallback images won’t change access rights.
- **CLI works but Play is disconnected:** Check `naij play manager status`, then use `naij play manager sync-credentials` to send your saved Nitro credentials again. A separate **Nitro Contestant Cloud** login in the browser is normal. See [which session is which](/nitro-ai-judge-cli/safety/).
- **Unreadable credentials or the wrong selection:** Follow the [state recovery steps](/nitro-ai-judge-cli/safety/). Use `naij use` to see the current selection before changing it.

## The network is down or the list looks old

```bash
naij cache status
naij ls --offline
naij show --offline
```

`ls` lists records under the saved selection; `show` displays the selected item. Offline mode uses only cached data, without authentication. The cache may be incomplete, and its freshness is unknown. The TUI also keeps cached contests, tasks and submissions visible when a refresh fails.

Don’t clear your only offline copy. Once connected, run the usual online command again. If one category is stale, use `naij cache clear tasks`, replacing `tasks` with `contests` or `submissions` as needed, then fetch it again. Clearing the cache preserves credentials and selection.

## Play can’t find the engine or Compose

1. Start the engine used at installation. Check that it supports Linux containers and Compose, and that your user can access its local API socket. Remote SSH and TCP contexts won’t work. A different engine may not see your existing volumes.
2. Run `naij doctor` again. If the manager is missing, follow [manager setup](/nitro-ai-judge-cli/play/). If it’s installed but stopped, run `naij play manager start`, then `naij play manager status`.
3. If another program owns the default port, leave it alone. For a new installation, choose an unused loopback port, for example `naij play manager install --bind 127.0.0.1 --port 51124`. Open the configured address with `naij play manager open`.

If an update fails its health check, the CLI tries to restore the previous configuration. Check status before trying again. Do not purge manager state or delete a workspace to fix a connection. See [manager recovery and 2.x migration](/nitro-ai-judge-cli/play/).

## Image pull failed or the notebook won’t open

Replace `ORG/COMP` with your contest reference. Check where startup stopped:

```bash
naij play status ORG/COMP
naij play operations --competition ORG/COMP --limit 5
naij play logs ORG/COMP --tail 50
```

- **Downloading:** Large images can take time. Pulls have no fixed deadline. `--wait-timeout` only limits service startup after the pull. Check disk space and network access to the registry.
- **Registry error:** Missing or denied contest images trigger alternate names and then a fallback for that service. Explicit authentication failures, rate limits and connection errors stop the pull. Fix registry access or wait for the limit to reset, then retry `naij play pull ORG/COMP`. `--pull never` cannot fetch a missing image.
- **GPU required but unavailable:** If CPU is acceptable, save your work and use `naij play recreate ORG/COMP --no-gpu`. Read the [GPU and SELinux trade-off](/nitro-ai-judge-cli/play/) before changing isolation settings.
- **Healthy manager, notebook unavailable:** Manager health is not notebook health. Start a stopped workspace with `naij play start ORG/COMP`. If containers are missing, use `naij play ORG/COMP`. Once the workspace is running and services are healthy, use `naij play open ORG/COMP` instead of an old bookmark.

## Python (Google Colab) is missing

Check the **notebook** image in `naij play status ORG/COMP --json` under `data.images.notebook.name`. A fallback proxy alone can set `image_fallback`. A contest-specific notebook or a LAN manager does not offer this integration. Use **Python 3** locally. `--no-gpu` does not enable Colab.

For an existing local fallback after a CLI upgrade, run `naij play manager update --yes`. Save your work and release any remote runtime. Use `naij play restart ORG/COMP` if running or `naij play start ORG/COMP` if stopped, then reload JupyterLab. For an older cached image, see [how to refresh images](/nitro-ai-judge-cli/play/) and [check Colab availability](/nitro-ai-judge-cli/colab/).

## The terminal closed or an operation was interrupted

Losing the terminal does not tell you whether the manager finished. Find the exact operation with `naij play operations --competition ORG/COMP`. Replace `ID` with its identifier:

- `queued` or `running`: use `naij play operation ID --wait`. If you want to stop that operation, request `naij play operation ID --cancel` and check its status again. A conflicting request can return `competition_busy`.
- `interrupted`, `failed` or `cancelled`: inspect `naij play operation ID` and `naij play status ORG/COMP`. The manager checks the actual containers after a restart. Correct the reported problem and repeat only the unfinished action.
- `complete`: check workspace status before launching again. If it’s healthy, reopen it with `naij play open ORG/COMP`.

Still stuck? [Report a reproducible problem](/nitro-ai-judge-cli/contribute/) with your version, operating system, engine and failed step. Remove personal data and secrets first. [Report vulnerabilities privately](/nitro-ai-judge-cli/safety/).
