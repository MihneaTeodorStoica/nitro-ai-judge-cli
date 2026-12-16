# Nitro AI Judge CLI

[Română](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/ro/) · [English guides](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/)

![naij](docs/assets/naij.png)

**Replay past Nitro AI contests. No local GPU required.**  
Run locally on CPU, or choose Google Colab in a compatible local fallback notebook.

![naij starts a local workspace and prints its URL. JupyterLab shows Python 3 and Python (Google Colab).](docs/assets/replay.gif)

Fictional contest, real local fallback, setup time condensed. [Launcher still](docs/assets/colab-launcher.png) · [Replay a contest](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/replay/) · [When Colab is available](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/colab/)

## Try the terminal

With [Python 3.10+ and pipx](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/install/):

```sh
pipx install nitro-ai-judge-cli
naij tui
```

Press `/` to filter, `Enter` to open a contest or task, `?` for help and `q` to quit. You can start before login. No containers needed for browsing.

## Open a notebook

Play needs local Podman or Docker with Compose, disk space and time for image downloads. Sign in, choose a past contest you can access, then **replace the example reference** with yours.

```sh
naij login
naij contests --all
naij play algolymp/algolymp-preojia-ix-x --open
```

Review the first-run manager prompt: it needs access to your container engine. Follow the printed URL if the browser doesn't open. The notebook may ask you to sign in separately. Choose **Python 3** for local work. Opening a workspace does not fetch protected data or submit anything.

- **[Practise again](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/replay/):** save a notebook, stop Play and return to it later. Share the contest reference with your club, not your account.
- **[Get data and check feedback](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/contest/):** list the available files, download the ones you need and check a submission without sending it twice.
- **[Automate with JSON](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/automation/):** feed `naij contests --all --json` into a script.

## Navigate by keyboard

![Filtering tasks, opening Data and checking keyboard help in a fictional offline contest](docs/assets/tui-keyboard.gif)

[Keyboard guide](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/terminal/) · [TUI overview](docs/assets/tui-overview.png) · [Play dashboard](docs/assets/play-manager.png) · [How we captured these demos](docs/assets/README.md)

[Documentation](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/) · [Troubleshooting](https://mihneateodorstoica.github.io/nitro-ai-judge-cli/troubleshooting/) · [Contribute](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/CONTRIBUTING.md) · [Issues](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/issues) · [Report a vulnerability privately](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/SECURITY.md)
