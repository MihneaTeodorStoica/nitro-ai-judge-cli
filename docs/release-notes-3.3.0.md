# 3.3.0 — Python 3.12 fallback and shared Colab account storage

`naij play manager start` now finds running and stopped managers with Podman Compose as well as Docker Compose.

The fallback notebook and judge proxy now use the same Python 3.12 ML stack, including PyTorch 2.15, pandas 3.1.2, scikit-learn 1.10 and XGBoost 3.4.1. The notebook adds JupyterLab Colab 0.2.0. Contest-specific images retain their own packages.

Play notebooks on the same manager share the `naij-play-colab-account` volume. It starts empty. Play does not copy desktop credentials or share contest files, runtime assignments or sync history. The judge proxy has no access to the volume.

**Only run trusted notebook images and code.** Every Play notebook can read or change any Google credential saved in this volume. Deleting a workspace does not clear it. JupyterLab Colab requires local Jupyter authentication and Google network access; the isolated Play proxy does not support Google sign-in or remote execution.

Run `naij play manager update --yes` to upgrade the manager. To refresh a saved fallback while keeping workspace files, run `naij play recreate ORG/COMPETITION --pull always`. Starting an existing environment keeps its saved images and may recreate containers once to attach the shared directory.
