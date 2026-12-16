---
title: Manage Play workspaces
description: Start and save a contest workspace, follow an image pull, recover an interrupted operation and decide what to delete.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

Want to solve a problem first? [Replay a contest](/nitro-ai-judge-cli/replay/) walks you through your first notebook. Use this guide to manage several contests or get back to a saved project.

## Set up the manager

[Install naij](/nitro-ai-judge-cli/install/) and start a local container engine with Compose, a local API socket and Linux containers. Leave room for image downloads and your data. Play prefers a working Podman installation, then Docker. It keeps the engine it chose on installation. Remote SSH or TCP connections are not supported.

```bash
naij play manager install
naij play manager status
naij play manager open
```

Review the prompt before approving. The manager gets access to the engine socket, so use only a trusted manager image. It runs containers on that engine, not inside a second engine. The default dashboard is at `http://localhost:51123/nitro/`. Each contest has stable notebook and submission proxy URLs under that address. Their own ports stay private.

![Play dashboard with one running workspace, one stopped workspace and one contest with no local image.](/nitro-ai-judge-cli/media/play-manager.png)

*Offline example with fictional contests.* **Running**, **Future** and **Past** follow the contest calendar, not your computer. Contests without usable dates appear under **Schedule unavailable**. Check **Workspace** and **Health** to see whether you can open a notebook. **Refresh** checks both the engine and Judge again.

## Open a workspace and keep your work

Replace `ORG/COMP` throughout with the lowercase reference from `naij contests --all`, for example `algolymp/algolymp-preojia-ix-x`. You can omit it when you have [saved a selection](/nitro-ai-judge-cli/automation/). `naij play ORG/COMP` is short for `naij play play ORG/COMP`.

```bash
naij play ORG/COMP --open
naij play status ORG/COMP
naij play ps ORG/COMP
naij play ls
```

The first command creates or starts the workspace. `--open` opens Jupyter after a successful launch or recreation. Otherwise, use the printed URL or `naij play open ORG/COMP`. If the browser shows **Nitro Contestant Cloud**, sign in there separately. In JupyterLab, **Python 3** runs locally. Check `status` for the images, a running workspace and healthy services. `ps` gives a shorter view; `ls` lists all managed contests.

Save notebooks and data under `/home/jovyan`. Play keeps that directory in a volume, not in the disposable container. Make a separate backup of important work. Kernel memory and unsaved edits do not survive a restart. **Release any remote Colab runtime before stopping or replacing a notebook.**

| If you want to… | Run |
| --- | --- |
| Pause until you choose to resume | `naij play stop ORG/COMP` |
| Resume existing containers | `naij play start ORG/COMP` |
| Restart the services with saved images | `naij play restart ORG/COMP` |
| Replace the containers and keep the workspace | `naij play recreate ORG/COMP` |

## Choose images and hardware

Use `naij play pull ORG/COMP` to download images ahead of time. For **each service separately** (notebook and judge proxy), Play tries Nitro’s `org_comp_service` name, then `org-comp-service` if the first is missing or pull access is denied. Only if both fail that way does it use a [pinned shared image](https://github.com/MihneaTeodorStoica/contestant-jupyter-server) for that service. Network errors, explicit authentication failures and rate limits stop the pull.

The fallback notebook includes PyTorch, scikit-learn, CatBoost, XGBoost and LightGBM. It may differ from the original contest. A fallback proxy does not unlock protected data or tell you which notebook you have. Only the current local fallback notebook offers [Google Colab](/nitro-ai-judge-cli/colab/). You cannot force that choice.

- `--pull missing` reuses valid cached images, including old fallbacks. `--pull never` requires a local copy. Both `start` and `restart` keep your saved images.
- To check for new images and replace the containers, save first, then run `naij play recreate ORG/COMP --pull always`. The `--pull` policies also work with `play` and `pull`.
- Play tries a local NVIDIA GPU, then uses the CPU if unavailable. On launch or recreation, `--gpu` requires a GPU; `--no-gpu` skips detection. Neither selects remote hardware. Start and restart recheck devices and can recreate containers while keeping your files. Explicit choices saved since 3.3.2 persist; older notebooks use automatic detection.

**SELinux:** After confirming that device permissions block GPU access and that disabling labels resolves it, Play can disable labeling for that GPU notebook alone. This reduces isolation. It does not change host policy, CPU notebooks or proxies. To require labels, run the following in a POSIX shell and restart the notebooks:

```bash
NAIJ_GPU_ALLOW_UNLABELED=0 naij play manager update --yes
```

Set `0` again when upgrading from a version that did not remember this choice. Use `1` to restore automatic selection.

## Operation history

For a long download, queue the launch with `--detach` instead of `--open`. Play prints an operation ID. Copy that exact ID in place of `ID` below.

```bash
naij play ORG/COMP --detach
naij play operations --competition ORG/COMP
naij play operation ID
naij play operation ID --wait
```

History needs no selected contest. For example, `naij play operations --status failed --action pull --limit 20 --offset 0 --json` lists recent failed pulls with timing, redacted failure summaries and `next_offset`. The limit is 1–200. Pulls have no fixed deadline; `--wait-timeout` on launch or recreation limits service startup **after** the pull.

- Inspect service output with `naij play logs ORG/COMP --tail 50`. Add `--follow` for live lines. Review even redacted logs before sharing.
- To request cancellation of one operation, use `naij play operation ID --cancel`. `naij play cancel ORG/COMP` targets the latest queued or running operation for that contest.
- Identical concurrent requests share an operation. For `competition_busy`, wait for the conflicting operation or cancel it first. After a manager restart, unfinished work is marked `interrupted`. Check `naij play status ORG/COMP` before repeating only the action still needed. A deliberate stop stays in effect.

## Update or recover the manager

Check `naij play manager status` first. Use `naij play manager stop`, `naij play manager start` or `naij play manager restart` for the manager itself. Use the contest commands above for individual notebooks. `naij play manager sync-credentials` sends your saved Nitro credentials to the manager again.

Run `naij play manager update --yes` to approve an update. Older official managers with exact version tags also update automatically before Play use, TUI launch, installation, start or restart. This preserves the endpoint, TLS, state and workspaces. Automatic updates leave current, newer, local, custom and digest-pinned images alone. If the replacement fails its health check, the CLI restores the previous image and configuration and restarts it. Check status and [diagnostics](/nitro-ai-judge-cli/troubleshooting/) before retrying.

**Moving from 2.x?** Installation only inspects recognized generated state and matching Compose labels. The first action on a verified old workspace stops the old container. Play reuses a named volume or copies container files into a new volume. It checks both new routes before removing the old container and network. If the switch fails, it removes newly managed objects and restarts the old container. Keep the old files and volumes intact during recovery.

## Remove only what you mean to remove

Back up your files first. These actions have different scopes:

- `naij play delete-container ORG/COMP` removes containers and the private network, keeping `/home/jovyan`. Run `naij play ORG/COMP` to rebuild.
- After removing containers, `naij play delete-image ORG/COMP` removes contest image tags and clears the saved fallback selection. Shared fallback images and workspace files remain.
- **`naij play delete-workspace ORG/COMP` permanently deletes workspace data.** Type the full reference when prompted. Automation requires `--force`, which skips that check. This does not erase the [shared Google credential](/nitro-ai-judge-cli/safety/).
- `naij play manager uninstall` removes the manager container and network, keeping configuration, private state, competition metadata, images and workspaces. **`naij play manager purge --force` deletes only the manager’s private SQLite state**, including its saved credentials and operation history. It is not a workspace cleanup command.

## LAN access and TLS

Keep the default loopback address for personal practice. For a trusted network, replace these example paths and address with your TLS certificate, private key and matching public HTTPS URL. Binding to `0.0.0.0` exposes the manager on all interfaces. A non-loopback install requires all three TLS options.

```bash
naij play manager install --bind 0.0.0.0 --port 51123 \
  --tls-cert /absolute/path/cert.pem \
  --tls-key /absolute/path/key.pem \
  --public-url https://play.example.test:51123
```

Use the separate dashboard token in `~/.naij/play-manager/dashboard-login-token`, never the CLI token. LAN managers do not provide the Colab integration. For a class, give each student the contest reference, not a shared manager login. See [account safety](/nitro-ai-judge-cli/safety/) and the [manager architecture and recovery notes](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/play-manager.md).
