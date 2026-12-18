---
name: naij-play-runtime
description: Implement or troubleshoot Nitro Play's Docker and Podman runtime, generated Compose, manager installation/recovery, JupyterLab notebooks, pinned contestant-jupyter-server fallback images, NVIDIA GPU/CDI, SELinux, persistent workspaces, and the restricted Google Colab gateway.
---

# NAIJ Play runtime

Read the runtime, GPU, ownership, Colab and recovery sections of `docs/play-manager.md`. For deployment details use the repo's implementation and the container engine documentation for the installed version, not generic Compose examples.

## Boundaries and images

- Host-side `src/nitro_ai_judge_cli/play_manager_lifecycle.py` installs/updates/starts the manager using a verified local socket. Keep Podman-first discovery, existing runtime choice, rollback, and remote endpoint rejection.
- `manager/backend.py` inside the same package owns generated Compose and competition runtime operations. The manager uses the selected host API socket; it is not Docker-in-Docker. Never add host-side competition subprocesses.
- Resolve notebook and proxy independently: official underscore name, then legacy hyphenated name on missing/denied pulls, then the pinned shared fallback. Authentication failures, network errors and rate limits must stop the pull. Preserve saved valid image pairs and the no-download `never` policy.
- Keep both shared fallbacks pinned to immutable digests. For refreshes use `scripts/update_runtime_pins.py` and `.github/workflows/update-runtime-pins.yml`; preserve historical pairs and verify matched upstream release identity. Do not use `:latest` or pull unpublished candidates for fallback.
- Preserve `/home/jovyan`, per-competition volumes/config/networks, owner labels and verified legacy adoption. Do not delete, prune, reset, change names or recreate a user's workspace as a diagnostic shortcut. Only remove verified owned resources within the explicit requested operation.

## GPU and Colab

- Read `manager/gpu.py` and existing tests for NVIDIA CDI and Docker GPU requests. Distinguish automatic, required and disabled GPU modes; preserve saved explicit choices and scoped SELinux behavior. Never change host policy to make a notebook work.
- Read `manager/colab_gateway.py`, `manager/colab_network.py`, `manager/colab_start.sh` and the relevant Colab tests. Only the local compatible current fallback notebook gets the restricted gateway, not LAN managers, contest-specific notebooks or the submission proxy. Preserve the destination allowlist, notebook-specific proof, firewall and owner-authorized operation; do not add unrestricted egress.
- The shared Google account volume is mounted in all notebooks, never proxies. Workspaces, runtime assignments and sync history remain separate. A different state directory or port alone does not isolate engine volumes; never import desktop credentials.

## Verify safely

```sh
python -m unittest discover -s tests -p test_manager_fallbacks.py -v
python -m unittest discover -s tests -p test_play_colab.py -v
python -m unittest discover -s tests -p test_colab_gateway.py -v
python -m unittest discover -s tests -p 'test_play*.py' -v
```

Mock command arrays and registry failures in unit tests. Include independent fallback selection, ownership, cache policy, cancellation/rollback, GPU and gateway scope where relevant. Run container integration only on an isolated disposable engine or VM with no existing Play manager, shared credentials or real workspaces. Follow `CONTRIBUTING.md` and `docs/assets/README.md` for opt-in integration and stronger Podman-store isolation. Only use read-only inspection until isolation is established; clean up only resources created for the test. Report untested real-engine, GPU, and Colab behavior explicitly.
