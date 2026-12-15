from __future__ import annotations
import asyncio
import threading
import unittest
from unittest.mock import patch
from textual.widgets import Input, OptionList, Static, Button
from tests import test_tui as fixtures
from nitro_ai_judge_cli import tui


class TUIRequirements(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.TUIPilotTests.setUp
    tearDown = fixtures.TUIPilotTests.tearDown
    auth_patches = fixtures.TUIPilotTests.auth_patches
    cache_selection = fixtures.TUIPilotTests.cache_selection

    async def test_search_visible_text_wraps_and_restores_focus_and_scroll(self):
        self.cache_selection()
        paragraph = "Words which wrap around in the statement window. " * 7
        task = {
            **fixtures.TASKS[0],
            "statement": (
                "[**Needle** .+ first](https://example.test/hidden-marker)\n\n"
                + (paragraph + "\n\n") * 12
                + "NEEDLE last\n\n"
                + (paragraph + "\n\n") * 6
            ),
        }
        with self.auth_patches(tasks=[task]), patch.dict(tui.os.environ, {"NO_COLOR": "1"}):
            app = tui.NitroTUI(manager_client=fixtures.FakeManager())
            async with app.run_test(size=(120, 34)) as pilot:
                await fixtures.wait_for_ui(lambda: app.current_task == task)
                app.action_view(1)
                overview = app.query_one("#view-overview")
                search = app.query_one("#overview-search")
                count = app.query_one("#overview-match-count", Static)
                result = app.query_one("#overview-search-result", Static)
                await fixtures.wait_for_ui(lambda: app.focused is overview and overview.max_scroll_y >= 7)
                overview.scroll_to(y=7, animate=False, immediate=True)
                await fixtures.wait_for_ui(lambda: overview.scroll_y == 7)
                original_scroll = overview.scroll_y
                original_focus = app.query_one("#view-nav", tui.Tabs)
                app.set_focus(original_focus, scroll_visible=False)
                self.assertIs(app.focused, original_focus)
                with patch.object(tui, "load_task_view", side_effect=AssertionError("search must be local")) as load:
                    await pilot.press("/")
                    field = app.query_one("#overview-filter", Input)
                    await fixtures.wait_for_ui(lambda: search.display and app.focused is field)
                    field.value = "hidden-marker"
                    await fixtures.wait_for_ui(lambda: str(count.content) == "Match 0/0")
                    self.assertNotIn("example.test", str(result.content))

                    field.value = ".+"
                    await fixtures.wait_for_ui(lambda: str(count.content) == "Match 1/1")
                    self.assertIn(">.+", result.content.plain)

                    field.value = "needle"
                    await fixtures.wait_for_ui(lambda: str(count.content) == "Match 1/2")
                    self.assertIn(">Needle", result.content.plain)
                    await pilot.press("enter")
                    await fixtures.wait_for_ui(lambda: app.focused is overview)
                    await pilot.press("shift+f3")
                    await fixtures.wait_for_ui(lambda: overview.scroll_y > 20)
                    self.assertEqual(str(count.content), "Match 2/2")
                    await pilot.press("f3")
                    await fixtures.wait_for_ui(lambda: str(count.content) == "Match 1/2")
                    await pilot.press("f3")
                    await fixtures.wait_for_ui(lambda: str(count.content) == "Match 2/2")
                    await pilot.resize_terminal(60, 20)

                    def last_match_visible():
                        width = result.content_region.width
                        if not width or overview.region.right > 60:
                            return False
                        return any(
                            ">NEEDLE" in line.plain
                            and search.region.bottom <= result.region.y + i < overview.region.bottom
                            for i, line in enumerate(result.content.wrap(width))
                        )

                    await fixtures.wait_for_ui(last_match_visible)
                    self.assertEqual(str(count.content), "Match 2/2")
                    main_screen = app.screen
                    await pilot.press("?")
                    await fixtures.wait_for_ui(lambda: isinstance(app.screen, tui.HelpScreen))
                    self.assertEqual(app.screen.context, "Overview search")
                    await pilot.press("escape")
                    await fixtures.wait_for_ui(lambda: app.screen is main_screen and app.focused is overview)
                    self.assertTrue(search.display)
                    await pilot.press("escape")
                    await fixtures.wait_for_ui(lambda: not search.display and app.focused is original_focus)
                    self.assertTrue(app.query_one("#overview").display)
                    await fixtures.wait_for_ui(lambda: overview.scroll_y == original_scroll)
                    load.assert_not_called()

    async def test_follow_pause_resume_bounded_history_and_exit(self):
        self.cache_selection()

        class Manager(fixtures.FakeManager):
            def __init__(self):
                super().__init__()
                self.closed = asyncio.Event()
                self.loaded = asyncio.Event()
                self.incoming = asyncio.Queue()
                self.calls = []

            async def async_follow_logs(self, *reference):
                self.calls.append(reference)
                try:
                    if len(self.calls) == 1:
                        for index in range(2050):
                            yield f"line {index}"
                    self.loaded.set()
                    while True:
                        yield await self.incoming.get()
                finally:
                    self.closed.set()

        manager = Manager()
        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=manager)
            async with app.run_test(size=(120, 34)) as pilot:
                async def start():
                    manager.loaded.clear()
                    manager.closed.clear()
                    app.action_toggle_logs()
                    await asyncio.wait_for(manager.loaded.wait(), 2)

                await pilot.pause(.8)
                app.action_view(4)
                await start()
                await pilot.pause()
                viewport = app.query_one("#play-log-scroll", tui.Log)
                self.assertEqual(len(app.log_lines), 2000)
                self.assertEqual(viewport.lines[0], "line 50")
                self.assertEqual(viewport.scroll_offset.y, viewport.max_scroll_y)

                viewport.scroll_to(y=100, immediate=True, animate=False)
                await pilot.pause()
                self.assertEqual(viewport.scroll_offset.y, 100)
                top = viewport.lines[viewport.scroll_offset.y]
                manager.incoming.put_nowait("repeated")
                manager.incoming.put_nowait("repeated")
                await pilot.pause()
                self.assertEqual(viewport.lines[viewport.scroll_offset.y], top)
                self.assertEqual(viewport.lines[-2:], ["repeated", "repeated"])

                viewport.scroll_end(immediate=True, animate=False, x_axis=False)
                manager.incoming.put_nowait("x" * 8193)
                await pilot.pause()
                self.assertEqual(viewport.scroll_offset.y, viewport.max_scroll_y)
                self.assertEqual(viewport.lines[-1], "x" * 8192)

                app.action_toggle_logs()
                await asyncio.wait_for(manager.closed.wait(), 2)
                self.assertFalse(app.logs_following)
                self.assertEqual(len(app.log_lines), 2000)

                await start()
                app.action_view(1)
                await asyncio.wait_for(manager.closed.wait(), 2)
                self.assertFalse(app.logs_following)

                app.action_view(4)
                await start()
                app.open_contest(fixtures.OTHER_CONTEST)
                await asyncio.wait_for(manager.closed.wait(), 2)
                self.assertFalse(app.logs_following)

                app.action_view(4)
                await start()
                self.assertEqual(manager.calls, [("org", "contest")] * 3 + [("other", "second")])
                self.assertEqual(list(app.log_lines), [])
                await app.action_quit()
                await asyncio.wait_for(manager.closed.wait(), 2)
                self.assertEqual(manager.actions, [])

    async def test_follow_replays_only_snapshot_overlap_and_delivers_live_lines_immediately(self):
        self.cache_selection()

        class FirstLine(str):
            def __new__(cls, line, count):
                value = super().__new__(cls, line)
                value.tail_count = count
                return value

        class Manager(fixtures.FakeManager):
            def __init__(self):
                super().__init__()
                self.sent = asyncio.Event()
                self.closed = asyncio.Event()
                self.streams = iter((
                    (FirstLine("old", 5), "A", "B", "A", "B"),
                    (FirstLine("A", 5), "B", "A", "B", "new", "new", "new"),
                    (FirstLine("new", 0),),
                    ("new",),
                ))

            async def async_follow_logs(self, *reference):
                try:
                    for line in next(self.streams):
                        yield line
                    self.sent.set()
                    await asyncio.Event().wait()
                finally:
                    self.closed.set()

        manager = Manager()
        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=manager)
            async with app.run_test(size=(120, 34)) as pilot:
                await pilot.pause(.8)
                app.action_view(4)
                for copies in (0, 3, 4, 5):
                    manager.sent.clear()
                    manager.closed.clear()
                    app.action_toggle_logs()
                    await asyncio.wait_for(manager.sent.wait(), 2)
                    await pilot.pause()
                    self.assertTrue(app.logs_following)
                    self.assertEqual(list(app.log_lines), ["old", "A", "B", "A", "B"] + ["new"] * copies)
                    app.action_toggle_logs()
                    await asyncio.wait_for(manager.closed.wait(), 2)

    async def test_log_disconnect_retains_lines_and_retry_is_available(self):
        self.cache_selection()

        class Manager(fixtures.FakeManager):
            attempts = iter((
                ("retained log", tui.ManagerConnectionError("Invalid Play log stream record")),
                ("still here", RuntimeError("connection lost")),
                ("recovered", None),
            ))

            async def async_follow_logs(self, *reference):
                line, failure = next(self.attempts)
                yield line
                if failure is not None:
                    raise failure

        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=Manager())
            async with app.run_test(size=(120, 34)) as pilot:
                await pilot.pause(.8)
                app.action_view(4)
                await pilot.pause(.1)
                retained = []
                for line, status in (
                    ("retained log", "Invalid Play log stream record"),
                    ("still here", "Log stream disconnected"),
                    ("recovered", "Log stream ended"),
                ):
                    app.action_toggle_logs()
                    await pilot.pause()
                    retained.append(line)
                    self.assertEqual(list(app.log_lines), retained)
                    self.assertIn(f"{status} · g retries", str(app.query_one("#status-line").content))
                    self.assertEqual(str(app.query_one("#play-follow", Button).label), "Retry logs")
                    self.assertFalse(app.logs_following)

    async def test_operation_progress_and_exact_cancel_race(self):
        self.cache_selection()

        class Clock:
            now = 100

            def time(self):
                return self.now

        class Manager(fixtures.FakeManager):
            record = {
                "id": "exact-operation",
                "action": "play",
                "competition": "org/contest",
                "created_at": 100,
                "updated_at": 104,
                "status": "complete",
                "stage": "complete",
                "message": "Operation complete",
                "events": [{"sequence": 3, "stage": "complete", "message": "Operation complete"}],
            }

            def __init__(self):
                super().__init__()
                self.started = threading.Event()
                self.release = threading.Event()
                self.cancelled = []

            def action(self, *args, **kwargs):
                return {"operation_id": "exact-operation"}

            def wait_operation(self, operation_id, *, progress, stop_event, **kwargs):
                progress({"sequence": 2, "stage": "pulling", "message": "Pulling image"})
                self.started.set()
                self.release.wait(5)
                raise RuntimeError("Wait connection closed")

            def operation(self, operation_id):
                return self.record

            def cancel(self, operation_id):
                self.cancelled.append(operation_id)
                self.release.set()
                return self.record  # It finished before cancellation reached the manager.

        manager = Manager()
        clock = Clock()
        with self.auth_patches(tasks=fixtures.TASKS), patch.object(tui, "time", clock):
            app = tui.NitroTUI(manager_client=manager)
            async with app.run_test(size=(120, 34)) as pilot:
                await pilot.pause(.2)
                operation = asyncio.create_task(app.perform_play_action("play"))
                try:
                    self.assertTrue(await asyncio.to_thread(manager.started.wait, 2))
                    await pilot.pause()
                    widget = app.query_one("#play-operation", Static)
                    cancel = app.query_one("#play-cancel", Button)
                    self.assertIn("Operation exact-operation · play · running", str(widget.content))
                    self.assertIn("Stage: pulling · Elapsed: 0s", str(widget.content))
                    self.assertIn("Latest event: #2 · pulling · Pulling image", str(widget.content))
                    self.assertFalse(cancel.disabled)
                    clock.now = 103
                    await pilot.pause(1.1)
                    self.assertIn("Elapsed: 3s", str(widget.content))
                    clock.now = 106
                    await pilot.press("c")
                    await operation
                    await pilot.pause()
                    self.assertEqual(manager.cancelled, ["exact-operation"])
                    self.assertIn("Operation exact-operation · play · complete", str(widget.content))
                    self.assertIn("Elapsed: 4s", str(widget.content))
                    self.assertIn("Play play completed.", str(app.query_one("#status-line", Static).content))
                    self.assertTrue(cancel.disabled)
                    clock.now = 150
                    await pilot.press("r", "c")
                    await pilot.pause()
                    self.assertIn("Elapsed: 4s", str(widget.content))
                    self.assertEqual(manager.cancelled, ["exact-operation"])
                finally:
                    manager.release.set()
                    await operation

    async def test_operation_wait_reads_the_exact_terminal_outcome(self):
        self.cache_selection()

        class Manager(fixtures.FakeManager):
            def __init__(self, snapshot):
                super().__init__()
                self.snapshot = snapshot
                self.lookups = []

            def wait_operation(self, operation_id, **kwargs):
                raise RuntimeError("Wait ended unexpectedly")

            def operation(self, operation_id):
                self.lookups.append(operation_id)
                return self.snapshot

        base = {"id": "operation-play", "competition": "org/contest"}
        cases = (
            ({**base, "status": "complete"}, "complete", "completed."),
            ({**base, "status": "cancelled"}, "cancelled", "cancelled."),
            ({
                **base, "status": "failed", "message": "Image unavailable",
                "error": {
                    "type": "pull_failed",
                    "message": "Inline Authorization: Bearer hidden-credential",
                    "logs": ["token=hidden-token " + "x" * 2048],
                },
            }, "failed", "failed: Image unavailable"),
            ({**base, "id": "operation-elsewhere", "status": "complete"}, "unknown", "outcome unknown"),
            ({**base, "status": "running"}, "unknown", "outcome unknown"),
        )
        for snapshot, state, status in cases:
            with self.subTest(snapshot_status=snapshot["status"], expected=state):
                with self.auth_patches(tasks=fixtures.TASKS):
                    manager = Manager(snapshot)
                    app = tui.NitroTUI(manager_client=manager)
                    async with app.run_test(size=(120, 34)) as pilot:
                        await pilot.pause(.2)
                        await app.perform_play_action("play")
                        await pilot.pause()
                        self.assertEqual(manager.lookups, ["operation-play"])
                        content = str(app.query_one("#play-operation", Static).content)
                        self.assertIn(f"Operation operation-play · play · {state}", content)
                        self.assertIn(status, str(app.query_one("#status-line", Static).content))
                        self.assertTrue(app.query_one("#play-cancel", Button).disabled)
                        if state == "failed":
                            self.assertIn("pull_failed", content)
                            self.assertNotIn("hidden-credential", content)
                            self.assertNotIn("hidden-token", content)
                            self.assertLess(len(content), 1024)

    async def test_operation_callbacks_cannot_replace_the_selected_operation(self):
        self.cache_selection()

        class Manager(fixtures.FakeManager):
            def __init__(self):
                super().__init__()
                self.started = threading.Event()
                self.cancel_started = threading.Event()
                self.release = threading.Event()
                self.cancelled = []
                self.stale_snapshot = None

            def competition(self, org, competition):
                snapshot = super().competition(org, competition)
                return {**snapshot, "operation": self.stale_snapshot}

            def wait_operation(self, operation_id, *, progress, **kwargs):
                if operation_id == "operation-play":
                    progress({"sequence": 1, "stage": "pulling", "message": "Old progress"})
                    self.started.set()
                    self.release.wait(5)
                    progress({"sequence": 2, "stage": "pulling", "message": "Superseded progress"})
                return super().wait_operation(operation_id, **kwargs)

            def cancel(self, operation_id):
                self.cancelled.append(operation_id)
                self.cancel_started.set()
                self.release.wait(5)
                return {"id": operation_id, "status": "cancelled"}

        manager = Manager()
        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=manager)
            async with app.run_test(size=(120, 34)) as pilot:
                await pilot.pause(.2)
                old = asyncio.create_task(app.perform_play_action("play"))
                try:
                    self.assertTrue(await asyncio.to_thread(manager.started.wait, 2))
                    await pilot.pause()
                    app.open_contest(fixtures.OTHER_CONTEST)
                    await pilot.press("4", "c")
                    self.assertEqual(manager.cancelled, [])
                    self.assertTrue(app.query_one("#play-cancel", Button).disabled)
                    self.assertNotIn("operation-play", str(app.query_one("#play-operation", Static).content))

                    app.open_contest(fixtures.CONTEST)
                    await pilot.press("4")
                    self.assertIn("operation-play", str(app.query_one("#play-operation", Static).content))
                    await pilot.click("#play-cancel")
                    self.assertTrue(await asyncio.to_thread(manager.cancel_started.wait, 2))
                    self.assertEqual(manager.cancelled, ["operation-play"])
                    await app.perform_play_action("recreate")
                    manager.release.set()
                    await old
                    manager.stale_snapshot = {"id": "operation-play", "status": "running", "created_at": 1}
                    await pilot.press("r")
                    await pilot.pause()
                    summary = str(app.query_one("#play-operation", Static).content)
                    self.assertIn("Operation operation-recreate · recreate · complete", summary)
                    self.assertNotIn("Superseded progress", summary)
                    self.assertTrue(app.query_one("#play-cancel", Button).disabled)
                finally:
                    manager.release.set()
                    await old

    async def test_footer_context_help_and_small_modals(self):
        with self.auth_patches(
            contests=[fixtures.CONTEST], tasks=fixtures.TASKS,
            categories=["statement", "train_data", "test_data", "custom_archive"],
        ):
            app = tui.NitroTUI(manager_client=fixtures.FakeManager())
            async with app.run_test(size=(60, 20)) as pilot:
                def footer_actions():
                    actions = {
                        binding.action for _, binding, enabled, _ in app.screen.active_bindings.values()
                        if binding.show and enabled
                    }
                    self.assertLessEqual(len(actions), 5)
                    return actions

                await fixtures.wait_for_ui(lambda: {"filter", "open", "refresh", "help"} <= footer_actions())
                await pilot.press("3")
                await fixtures.wait_for_ui(lambda: app.active_view == 3)
                self.assertFalse({"open", "submit", "toggle_final", "filter"} & footer_actions())
                await pilot.press("4")
                await fixtures.wait_for_ui(lambda: app.active_view == 4)
                self.assertFalse({"play_menu", "toggle_logs", "cancel_play", "refresh"} & footer_actions())
                self.assertTrue(app.query_one("#play-follow", Button).disabled)

                await pilot.press("tab", "enter")
                await fixtures.wait_for_ui(lambda: app.active_pane == "tasks" and "open" in footer_actions())
                await pilot.press("enter")
                await fixtures.wait_for_ui(lambda: {"filter", "download", "refresh", "help"} <= footer_actions())
                await pilot.press("?")
                self.assertIsInstance(app.screen, tui.HelpScreen)
                self.assertEqual(app.screen.context, "Overview")
                help_context = str(app.screen.query_one("#help-context", Static).content)
                self.assertIn("Download", help_context)
                self.assertNotIn("Cancel operation", help_context)
                dialog = app.screen.query_one("#help-dialog")
                await pilot.press("down")
                await fixtures.wait_for_ui(lambda: dialog.scroll_y > 0)
                await pilot.press("?")

                await pilot.press("2", "d")
                self.assertIsInstance(app.screen, tui.DownloadScreen)
                choices = app.screen.query_one("#download-categories", tui.SelectionList)
                hint = app.screen.query_one("#dialog-hint", Static)
                self.assertIn("Toggle option", str(hint.content))
                self.assertNotIn("List matching paths", str(hint.content))
                choices.deselect_all()
                await pilot.press("tab", "tab", "enter")
                error = app.screen.query_one("#download-error", Static)
                dialog = app.screen.query_one("#download-dialog")
                await fixtures.wait_for_ui(lambda: "Select at least one category" in str(error.content))
                await fixtures.wait_for_ui(lambda: error.region in dialog.scrollable_content_region)
                self.assertIn("List matching paths", str(hint.content))
                await pilot.press("escape")

                await pilot.press("4")
                await fixtures.wait_for_ui(lambda: {"play_menu", "toggle_logs", "refresh", "help"} <= footer_actions())
                self.assertNotIn("cancel_play", footer_actions())
                await pilot.press("?")
                self.assertEqual(app.screen.context, "Play")
                self.assertNotIn("Cancel operation", str(app.screen.query_one("#help-context", Static).content))
                await pilot.press("escape", "3")
                self.assertIn("submit", footer_actions())
                self.assertNotIn("toggle_final", footer_actions())

    async def test_path_suggestion_acceptance_keeps_tab_for_focus(self):
        self.cache_selection()
        (self.root / "answer.csv").write_text("fixture")
        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=fixtures.FakeManager())
            async with app.run_test(size=(110, 30)) as pilot:
                await app.push_screen(tui.SubmitScreen())
                field = app.screen.query_one("#submit-output", Input)
                suggestions = app.screen.query_one("#submit-output-suggestions", OptionList)
                await fixtures.wait_for_ui(lambda: app.focused is field)
                field.value = str(self.root / "ans")
                field.cursor_position = len(field.value)
                await fixtures.wait_for_ui(lambda: suggestions.display)
                await pilot.press("escape")
                await fixtures.wait_for_ui(lambda: not suggestions.display)
                self.assertIsInstance(app.screen, tui.SubmitScreen)
                await pilot.press("ctrl+space")
                await fixtures.wait_for_ui(lambda: suggestions.display)
                await pilot.press("right")
                self.assertEqual(field.value, str(self.root / "answer.csv"))
                await pilot.press("tab")
                await fixtures.wait_for_ui(lambda: app.focused.id == "submit-source")
                await pilot.press("shift+tab")
                await fixtures.wait_for_ui(lambda: app.focused is field)
                await pilot.press("escape")

    async def test_path_fields_use_workspace_spelling_and_allow_new_filename(self):
        folder = self.root / "My Folder"
        folder.mkdir()
        (folder / "answer.csv").touch()
        (folder / "another.csv").touch()
        self.cache_selection()
        with self.auth_patches(tasks=fixtures.TASKS):
            app = tui.NitroTUI(manager_client=fixtures.FakeManager())
            async with app.run_test(size=(80, 24)) as pilot:
                await app.push_screen(tui.DownloadScreen(["statement"]))
                directory = app.screen.query_one("#download-directory", Input)
                directories = app.screen.query_one("#download-directory-suggestions", OptionList)
                with patch("nitro_ai_judge_cli.tui_paths.iter_path_matches", side_effect=AssertionError("focus must not scan")):
                    directory.focus()
                    await fixtures.wait_for_ui(lambda: app.focused is directory)
                    await pilot.pause(.2)
                directory.value = "~/my"
                directory.cursor_position = len(directory.value)
                await fixtures.wait_for_ui(lambda: directories.display)
                await pilot.press("right")
                self.assertEqual(directory.value, "~/My Folder/")
                await pilot.press("tab")
                output = app.screen.query_one("#download-output", Input)
                outputs = app.screen.query_one("#download-output-suggestions", OptionList)
                await fixtures.wait_for_ui(lambda: app.focused is output)
                output.value = "~/My Folder/new download.csv"
                output.cursor_position = len(output.value)
                await pilot.press("right")
                self.assertEqual(output.value, "~/My Folder/new download.csv")
                output.value = "~/My Folder/An"
                output.cursor_position = len(output.value)
                await fixtures.wait_for_ui(lambda: outputs.display)
                await pilot.press("down", "right")
                self.assertEqual(output.value, "~/My Folder/answer.csv")
                await pilot.press("escape")

                await app.push_screen(tui.SubmitScreen())
                source = app.screen.query_one("#submit-source", Input)
                await pilot.press("tab")
                await fixtures.wait_for_ui(lambda: app.focused is source)
                await pilot.press(*"~/My Folder/An")
                choices = app.screen.query_one("#submit-source-suggestions", OptionList)

                def first_choice_rendered() -> bool:
                    if not choices.display or choices.content_region.width <= 3:
                        return False
                    x, y = choices.content_region.offset + (3, 0)
                    return app.screen.get_style_at(x, y).meta.get("option") == 0

                await fixtures.wait_for_ui(first_choice_rendered)
                offset = choices.content_region.offset - choices.region.offset + (3, 0)
                self.assertTrue(await pilot.click(choices, offset=offset))
                await fixtures.wait_for_ui(lambda: source.value == "~/My Folder/another.csv")

    async def test_explicit_blank_scan_is_bounded_and_late_results_do_not_win(self):
        self.cache_selection()
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()

        def scan(value, *, directories_only=False, cancelled=None):
            if value == "old":
                entered.set()
                try:
                    if release.wait(5):
                        yield "old-result"
                finally:
                    finished.set()
            elif value == "new":
                yield "new-result"
            elif value == "":
                for index in range(1100, 0, -1):
                    yield f"z{index:04d}"
                yield "answer-after-1000"

        with self.auth_patches(tasks=fixtures.TASKS), patch("nitro_ai_judge_cli.tui_paths.iter_path_matches", side_effect=scan) as enumerate_paths:
            app = tui.NitroTUI(manager_client=fixtures.FakeManager())
            async with app.run_test(size=(60, 20)) as pilot:
                await app.push_screen(tui.SubmitScreen())
                field = app.screen.query_one("#submit-output", Input)
                choices = app.screen.query_one("#submit-output-suggestions", OptionList)
                await fixtures.wait_for_ui(lambda: app.focused is field)
                enumerate_paths.assert_not_called()
                await pilot.press("ctrl+space")
                await fixtures.wait_for_ui(lambda: choices.display)
                self.assertEqual(choices.option_count, 20)
                await pilot.press("right")
                self.assertEqual(field.value, "answer-after-1000")

                field.value = "old"
                field.cursor_position = len(field.value)
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    field.value = "new"
                    field.cursor_position = len(field.value)
                    await fixtures.wait_for_ui(lambda: choices.display)
                finally:
                    release.set()
                self.assertTrue(await asyncio.to_thread(finished.wait, 2))
                await pilot.pause()
                await pilot.press("right")
                self.assertEqual(field.value, "new-result")
