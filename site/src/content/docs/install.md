---
title: "Install naij"
description: "Install Nitro AI Judge CLI with pipx, check your version and get ready for local practice."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
---

You need Python 3.10 or later and [pipx](https://pipx.pypa.io/stable/installation/). Start here even if you only want the keyboard interface. **Only Play needs containers.**

```sh
pipx install nitro-ai-judge-cli
naij --version
naij tui
```

You should see a version, then the contest browser or a sign-in prompt. Press `q` to quit the browser. If your shell cannot find `naij`, run `pipx ensurepath` and open a new terminal.

## Upgrade or install from source

For an existing pipx install, run `pipx upgrade nitro-ai-judge-cli`. Check `naij --version` again. On Arch Linux, compare the [community AUR package](https://aur.archlinux.org/packages/nitro-ai-judge-cli) with [the latest release](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/releases/latest) before choosing it.

For a source install, activate a fresh Python virtual environment and run:

```sh
git clone https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli.git
cd nitro-ai-judge-cli
python -m pip install .
```

## Connect your own account

Use `naij login` and enter your credentials at the prompts. For automation, `--username USER --password-stdin` reads one line from a pipe, not an interactive terminal. Never paste passwords into command arguments. The CLI refreshes access when possible. If the refresh token has expired, log in again.

`naij logout` clears only the CLI credentials. The manager, your cache, selection, history and workspaces are separate. See [account boundaries](/nitro-ai-judge-cli/safety/).

## Before you replay

Start a local Podman or Docker engine in Linux-container mode with Compose. Allow disk space and time for image downloads. Play needs access to its socket; use a machine you control. No local GPU or host Jupyter install is required. Run `naij doctor` if setup fails.

[Replay a contest](/nitro-ai-judge-cli/replay/) or [try the terminal without containers](/nitro-ai-judge-cli/terminal/).
