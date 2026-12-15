# 3.3.2 — Automatic NVIDIA access for Play notebooks

Contest, fallback and local Colab notebooks now test NVIDIA access as the notebook user. Play checks saved environments again on start and restart. Use `--gpu` to require access or `--no-gpu` to stay on CPU. This does not select paid Google hardware or install third-party ML packages.

If both standard probes fail, Play can now retry a confirmed NVML permission denial without SELinux labeling. It checks the denial and remedy independently using the manager image before trying the notebook. **This reduces isolation for that GPU notebook.** Host SELinux policy, submission proxies and CPU notebooks are unchanged.

To require labels, upgrade with `NAIJ_GPU_ALLOW_UNLABELED=0 naij play manager update --yes`. Set this again if you previously used `0`: earlier versions stored it the same way as the default. Otherwise use `naij play manager update --yes`. Save your work and restart existing notebooks to apply device changes. Workspace files are preserved, but running kernels and terminals stop.
