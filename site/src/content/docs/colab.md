---
title: "Choose Python 3 or Google Colab"
description: "Decide whether to run on your laptop or connect a compatible local Play notebook to Google Colab."
head:
  - tag: meta
    attrs: { property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
  - tag: meta
    attrs: { name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png' }
---

[Open a workspace](/nitro-ai-judge-cli/replay/) and look under **Notebook**. **Python 3** runs locally. Use it for contest-specific images and LAN managers: neither gets the Play Colab integration. Only the current fallback notebook on a local manager offers **Python (Google Colab)**.

![JupyterLab Notebook choices: Python 3 (ipykernel) and Python (Google Colab)](/nitro-ai-judge-cli/media/colab-launcher.png)

## Before you connect

- Check the contest rules and data license. If you cannot share the files with Google, stay local.
- **Every Play notebook on this manager can read, replace or delete the shared Google credential.** Run only trusted code in all of them. Deleting a workspace does not erase the credential. See [account storage](/nitro-ai-judge-cli/safety/).
- Selected files can go to Google. Remote edits can overwrite local files. Back up your work and prepare a project subfolder containing only files you can share.
- The fallback permits access to the required Google sign-in and Colab services, not arbitrary internet sites. Notebook code can use those services too.
- [Google sets variable quotas and hardware availability](https://research.google.com/colaboratory/faq.html). A GPU is not guaranteed or necessarily free. Check possible charges. **Release the remote runtime before stopping Play**: stopping the local container may not stop billing.

## Use the remote kernel

1. If all checks pass, select **Python (Google Colab)**. Sign in with Google in the browser.
2. Review the requested access. Approve only the project subfolder and available hardware that fits your budget. Cancel if the scope or cost is unclear.
3. Run a small cell. Check the connection and output before starting longer work. Save, check the synced files and release the runtime when finished.

There is no `naij play colab` command. You do not need a second container or a host Jupyter installation.

## If the tile is missing

Run `naij play status ORG/COMP --json` with your reference. Inspect `data.images.notebook.name`: a fallback proxy alone can set `image_fallback`. Play checks two contest image names **per service** and falls back automatically only when both are missing or denied. There is no switch to force it. `--no-gpu` only disables local GPU access.

After a CLI upgrade, save your work and run `naij play manager update --yes`. For a running fallback workspace, run `naij play restart ORG/COMP`. For a stopped one, use `naij play start ORG/COMP`. Reload JupyterLab. An older cached fallback can lack the extension; see [refreshing images](/nitro-ai-judge-cli/play/). If Play selects a contest notebook, continue with **Python 3**.
