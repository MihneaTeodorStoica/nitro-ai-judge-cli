# Release media

These are captures of the real interfaces using fictional, offline data:

- [TUI overview](tui-overview.png): a task statement in the three-pane TUI at
  120×34 terminal cells.
- [TUI keyboard navigation](tui-keyboard.gif): a silent 9.9-second loop showing
  task filtering and its preview, the Data view, and contextual help.
- [Play manager](play-manager.png): a 1440×900 dashboard showing running/healthy,
  stopped with images ready, and missing workspaces, without browser chrome.

Together the files are under 1 MB. They contain no personal data, private
paths, cookies, tokens, submission records, or registry digests.

## Reproduce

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
