# Project media

`naij.svg` is the original duck and wordmark. `naij-icon.svg` is the small
head-only version. `naij.png` is the 180×72 Markdown export. `social.png` and
`social-ro.png` are opaque 1280×640 cards for English and Romanian.

## Real local replay

[Ten-second GIF](replay.gif) · [WebM](replay.webm) · [Launcher still](colab-launcher.png)

The contest is fictional. Play actually started its local fallback. The edit
condenses downloads, startup and a separate owner-operated notebook sign-in.
It shows the launcher, not Google authentication, training or a submission.

1. Use a disposable Linux VM or a **separate rootless Podman store and socket**.
   A new port or state directory alone still shares the Google account volume.
   In a private shell, clear inherited `NAIJ_*`, `NITRO_*`, `PROXY_URL`, runtime
   endpoints, remote connections and registry credentials. Use empty auth files,
   Docker config and a new browser profile. Create a disk-backed temporary
   directory `T` with mode 0700 and enough room for both images.
2. Run this service in the foreground in the isolated environment:

   ```sh
   podman --root "$T/root" --runroot "$T/run" --volumepath "$T/volumes" \
     --network-config-dir "$T/networks" --tmpdir "$T/tmp" \
     system service --time=0 "unix://$T/podman.sock"
   ```

3. In a second clean shell with the same `T`, set the endpoints and check isolation:

   ```sh
   unset DOCKER_CONTEXT CONTAINER_CONNECTION
   export CONTAINER_HOST="unix://$T/podman.sock" DOCKER_HOST="unix://$T/podman.sock"
   export NAIJ_STATE_DIR="$T/state"
   podman info --format '{{json .Store}}'
   podman ps -a
   podman volume ls
   ```

   Require graph root, run root and volume path under `T`, no containers or
   volumes, and a Compose provider using that socket. Check the provider's
   `ps` invocation with an empty test project and a wrapper that refuses any
   other endpoint. Stop on mismatch. Never retry against the default engine.
4. Choose an unused loopback port. Record the second command in a clean PTY
   with a neutral prompt. Keep the transcript and raw screenshots private.

   ```sh
   naij play manager install --bind 127.0.0.1 --port 51124 --yes
   naij play demo-lab/spring-challenge --no-gpu
   naij play status demo-lab/spring-challenge --json
   ```

   Require `data.workspace_state` = `running`, `data.service_health` = `healthy`
   and `data.images.notebook.name` equal to `FALLBACK_IMAGES[0]` in the matching
   `manager/backend.py`. The proxy alone can set `image_fallback`. If the notebook
   is contest-specific, try `demo-lab/vision-lab` instead. Do not force fallback.
5. In a new Playwright Chromium context, block service workers and requests
   outside the reported loopback origin (including WebSockets). Open only the
   printed Jupyter URL. If prompted, have the owner sign in privately. Never
   record login. Capture the launcher and hover over **Python (Google Colab)**
   beside **Python 3**. Do not click. Close and discard the profile.
6. Even on failure, run `naij play stop demo-lab/spring-challenge` (or the
   replacement reference) and `naij play manager stop` in the isolated shell.
   Check that no containers run, stop only this service and discard its store.
   Never prune the host.
7. Render the recorded command (0–2 s), completion and URL (2–4 s), launcher
   (4–7 s) and highlighted notebook choices (7–10 s) at 960×480. Export a
   palette-optimized GIF and silent VP9 WebM with FFmpeg. Inspect every cut for
   personal data, tokens, private paths and digests before sharing.

## Offline interface captures

These are captures of the real interfaces using fictional, offline data:

- [TUI overview](tui-overview.png): a task statement in the three-pane TUI at
  120×34 terminal cells.
- [TUI keyboard navigation](tui-keyboard.gif): a silent 9.9-second loop showing
  task filtering and its preview, the Data view, and contextual help.
- [Play manager](play-manager.png): a 1440×900 dashboard showing running/healthy,
  stopped with images ready, and missing workspaces, without browser chrome.

Together the files are under 1 MB. They contain no personal data, private
paths, cookies, tokens, submission records, or registry digests.

### Reproduce offline

Install the checkout in a virtual environment and provision the renderer and
headless browser before capturing:

```sh
uv pip install --python .venv/bin/python -e . pillow cairosvg playwright
.venv/bin/python -m playwright install chromium --only-shell
.venv/bin/python scripts/capture-assets.py
```

The capture uses temporary state, synthetic TUI data, and a loopback-only
fixture server. Headless Chromium allows only read requests to that server.
The TUI images come from Textual's SVG export. The script does not use a
desktop session, a camera, Nitro, containers, or any registry. On Linux, to
enforce network isolation after installing dependencies:

```sh
env -u DISPLAY -u WAYLAND_DISPLAY \
  unshare --user --map-root-user --net sh -ec \
  'ip link set lo up; .venv/bin/python scripts/capture-assets.py'
```

## Release recording

The seeded captures do not verify a container lifecycle and are not the
release MP4. That separate private recording must use a real disposable Play
environment: show keyboard navigation, a CLI action appearing in the
dashboard, progress and logs, cancellation, opening a notebook, stop/restart,
fallback recovery, Disconnect Nitro, and LAN Log out. Use only fictional data
and omit credentials and private information. Keep the silent, captioned
60–90-second recording out of Git. Attach it only at release publication and
verify the media links on GitHub and PyPI then.
