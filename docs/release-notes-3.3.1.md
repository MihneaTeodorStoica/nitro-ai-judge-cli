# 3.3.1 — Run Colab in its own local container

The isolated fallback notebook no longer offers a Colab kernel that its Nitro OAuth server cannot start. Upgrade the manager with `naij play manager update --yes`. Stop and start existing fallback notebooks once to refresh the launcher.

To use Colab, save your work, run `naij play stop ORG/COMP`, then `naij play colab ORG/COMP`. Keep the terminal open. The CLI opens a separate authenticated JupyterLab on localhost, with the same workspace and shared Google sign-in. No host Jupyter installation is required.

The Colab container has network access. Only use trusted workspaces where contest rules permit it. Selected files can be sent to Google, and all Play notebooks can read the shared account. Release runtimes before Ctrl+C. Then use `naij play start ORG/COMP` to return to the isolated notebook.
