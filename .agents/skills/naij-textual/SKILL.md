---
name: naij-textual
description: Build and verify NAIJ's Python Textual terminal UI. Use for tui.py, keyboard bindings, focus, responsive panes, filtering, task previews, modal forms, asynchronous workers, contextual help, terminal styling, and Textual Pilot tests.
---

# NAIJ Textual

Read `src/nitro_ai_judge_cli/tui.py`, the affected cases in `tests/test_tui.py`, and `site/src/content/docs/terminal.md`. The app is `NitroTUI` and the project uses Textual 8 (see `pyproject.toml` for the supported range).

## Implementation

- Extend existing widgets, styles, screens and contextual actions before introducing another UI framework or duplicating the CLI's Judge/manager workflows.
- Preserve the keyboard-first contract: navigation, filter accept/restore, focus cycling, tabs, help and cancellation; derive visible shortcut hints from available actions.
- Account for three panes at wide widths (at least 100 columns), focus-based pane switching at 60–99 columns, and the resize message below 60 columns or 20 rows. Keep forms usable without a mouse. Respect existing no-color behavior.
- Keep network and blocking calls off the UI event loop. Follow existing Textual worker groups, exclusive workers, and async patterns. Ensure an obsolete result cannot replace the currently selected task/contest; cancel or close log streams and workers when leaving a view.
- Preserve cached content and show recovery status if refresh fails. Keep operations, workspace state and task selections distinct.
- Call the shared `ManagerClient` for Play; do not launch Docker/Podman from a TUI worker. Keep explicit confirmations for submissions, final selection, and destructive actions.

## Test behavior, not just layout

Reuse the fake manager, authentication patches and waiting/click helpers in `tests/test_tui.py`. Use a synthetic task and temporary state:

```python
async with app.run_test(size=(120, 34)) as pilot:
    await pilot.pause()
    await pilot.press("2")
    # Assert the visible view, focused widget, and relevant app state.
```

Use the existing condition-based wait helpers or wait for relevant workers; do not introduce long arbitrary sleeps. Test both keyboard and mouse paths where supported, narrow and wide layouts, empty lists, cancellation, cached results and stale async responses. Assert destructive and submit paths do not call the fake backend before confirmation.

```sh
python -m unittest discover -s tests -p 'test_tui*.py' -v
python -m unittest discover -s tests -p test_followup.py -v
```

For changed visuals, use the offline fixture capture script in `docs/assets/README.md`, never a real signed-in account. Update both language versions of the terminal guide for changed controls.
