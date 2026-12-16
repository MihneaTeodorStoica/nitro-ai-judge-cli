# 3.3.3 — Colab in the regular Play launcher

Choose **Python (Google Colab)** beside **Python 3** in the regular local fallback JupyterLab. Sign in with Google in your browser and choose the folder and remote hardware. No separate notebook container, `naij play colab` command or host Jupyter installation is needed.

Upgrade the CLI and run `naij play manager update --yes`. Start a stopped workspace with `naij play start ORG/COMP`. For a running workspace, save your work before `naij play restart ORG/COMP`. Reload JupyterLab afterward.

Contest-specific images and LAN managers do not get the launcher integration. The local fallback can reach Google’s sign-in and Colab endpoints, not arbitrary internet hosts. All Play notebooks can read or change the shared Google credential. Use trusted code only, check contest rules before sharing files, and release remote runtimes before stopping Play.
