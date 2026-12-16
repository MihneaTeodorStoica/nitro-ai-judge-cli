---
title: "Replay a contest"
description: "Open a past Nitro AI contest on your laptop, try a local notebook and resume it later."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
---

Start with one problem and one small experiment. You need [naij, a local engine and Compose](/nitro-ai-judge-cli/install/), your own account and permission to use the problem. A CPU is enough to open the notebook. Training time and memory needs depend on the task.

## 1. Find a past contest

```sh
naij login
naij contests --all
```

`--all` includes non-featured contests. Add `--all-pages` to fetch every page. Check dates and access. Copy the `organization/competition` reference. Replace the example below **in every command**.

## 2. Open JupyterLab

```sh
naij play algolymp/algolymp-preojia-ix-x --open
```

On first use, review the request to install the local manager. Approve only if you trust it with your container engine. The first download can take several minutes. Play prints a Jupyter URL. If the browser does not open, follow that URL yourself. The notebook may ask you to sign in separately to Nitro Contestant Cloud.

Under **Notebook**, choose **Python 3** for local work. For a CPU-only launch, add `--no-gpu` to the Play command. If you see **Python (Google Colab)** too, [check the rules, sharing and costs first](/nitro-ai-judge-cli/colab/).

Try `print(2 + 3)` in the first cell and press Shift+Enter. If you see `5`, your kernel is ready. Save the notebook. Opening Play does **not** download protected task files or submit a solution. [Get permitted data separately](/nitro-ai-judge-cli/contest/).

## 3. Check, stop and resume

```sh
naij play status algolymp/algolymp-preojia-ix-x
```

Look for `running` and `healthy`. If either is missing, [inspect the operation and logs](/nitro-ai-judge-cli/troubleshooting/). Save your work and release any remote runtime **before** stopping Play.

```sh
naij play stop algolymp/algolymp-preojia-ix-x
```

Next time, repeat the `naij play … --open` command above. Open your saved file in JupyterLab. Files persist under `/home/jovyan`; variables in memory do not. The fallback library versions can differ from contest day.

## Run a practice session

Share only the reference and problem number. Each student uses their own account and local workspace. Agree on a small training sample, compare one prediction against the evaluation rule, and discuss what to change. Save and stop together. No live submission is needed.
