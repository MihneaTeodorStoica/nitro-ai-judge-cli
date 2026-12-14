from __future__ import annotations

import asyncio
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from textual.widgets import Button, Input, ListView
from tests import test_tui as fixtures
from tests.test_tui import TASKS, FakeManager
from nitro_ai_judge_cli import cli, state, tui
from nitro_ai_judge_cli.completion import candidates, iter_path_matches


class PathAndOutputTests(unittest.TestCase):
    def test_path_completion_preserves_spelling_and_typed_parent(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"HOME": root, "USERPROFILE": root}):
            folder = Path(root, "My Folder")
            folder.mkdir()
            (folder / "answer.csv").touch()
            self.assertEqual(list(iter_path_matches("~")), ["~/"])
            self.assertEqual(list(iter_path_matches("~/my")), ["~/My Folder/"])
            self.assertEqual(list(iter_path_matches("~/My Folder/An")), ["~/My Folder/answer.csv"])
            self.assertEqual(list(iter_path_matches(str(folder / "An"))), [str(folder / "answer.csv")])
            self.assertEqual(list(iter_path_matches("~/My Folder/An", directories_only=True)), [])
            self.assertEqual(list(iter_path_matches("~/missing/path")), [])
            self.assertEqual(list(iter_path_matches("bad\0path")), [])
            self.assertIn("./pyproject.toml", iter_path_matches("./PyPro"))

    def test_shell_path_completion_keeps_hidden_only_empty_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            cwd = os.getcwd()
            try:
                os.chdir(root)
                Path(".B file").touch()
                Path(".a directory").mkdir()
                Path("visible.csv").touch()
                self.assertEqual(candidates(["submit", "-o", ""], {}), [".a directory/", ".B file"])
                self.assertEqual(candidates(["submit", "-o", "./V"], {}), ["./visible.csv"])
            finally:
                os.chdir(cwd)

    def test_unreadable_directory_does_not_replace_typed_path(self):
        with patch("nitro_ai_judge_cli.completion.os.scandir", side_effect=PermissionError):
            self.assertEqual(list(iter_path_matches("not-readable/Ans")), [])

    def test_stdout_auth_failure_does_not_contaminate_pipe(self):
        def auth():
            print("Please log in")
            return None
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cli, "require_auth", side_effect=auth), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["download-data", "-c", "statement", "-o", "-"])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("log in", err.getvalue())

    def test_legacy_complete_submission_label_uses_complete_score(self):
        label = tui.submission_label({"id": "x", "state": "finished", "completeTaskScore": 88})
        self.assertIn("88", label)
        self.assertNotIn("In Queue", label)


class TUILifecycleTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.TUIPilotTests.setUp
    tearDown = fixtures.TUIPilotTests.tearDown
    auth_patches = fixtures.TUIPilotTests.auth_patches
    cache_selection = fixtures.TUIPilotTests.cache_selection

    async def test_contest_and_task_filters_preview_complete_then_open(self):
        contests = [fixtures.CONTEST, fixtures.OTHER_CONTEST]
        with self.auth_patches(contests=contests, tasks=TASKS):
            app = tui.NitroTUI(manager_client=FakeManager())
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                contest_list = app.query_one("#contest-list", ListView)
                contest_filter = app.query_one("#contest-filter", Input)
                contest_list.focus()
                await pilot.press("/", "down")
                self.assertEqual(contest_list.index, 1)
                self.assertIsNone(app.current_contest)
                self.assertIsNone(state.selected_contest())
                await pilot.press("right")
                self.assertEqual(contest_filter.value, "other/second")
                await pilot.press("escape")
                self.assertEqual(contest_filter.value, "")
                self.assertEqual(contest_list.index, 0)
                await pilot.press("/", "enter")
                self.assertIs(app.focused, contest_list)
                self.assertIsNone(state.selected_contest())
                await pilot.press("enter")
                await pilot.pause(0.2)
                self.assertEqual(state.selected_contest(), ("org", "contest"))

                task_list = app.query_one("#task-list", ListView)
                task_filter = app.query_one("#task-filter", Input)
                await pilot.press("/")
                task_filter.value = "backend-9"
                task_filter.cursor_position = len(task_filter.value)
                await pilot.pause()
                await pilot.press("right")
                self.assertEqual(task_filter.value, "2")
                await pilot.press("enter")
                self.assertIs(app.focused, task_list)
                self.assertIsNone(state.selected_task())
                await pilot.press("enter")
                await pilot.pause(0.2)
                self.assertEqual(state.selected_task(), "backend-9")

    async def test_submission_filter_preserves_mode_and_does_not_open_preview(self):
        self.cache_selection()
        partial = {"id": "duplicated", "_mode": "partial", "username": "tester", "state": "success"}
        complete = {**partial, "_mode": "complete", "note": "Match me"}
        foreign = {**complete, "id": "foreign", "username": "someone else"}
        with self.auth_patches(tasks=TASKS), patch.object(tui, "load_submission", return_value=complete) as load:
            app = tui.NitroTUI(manager_client=FakeManager())
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                app.action_view(3)
                await pilot.pause(0.2)
                app.submissions = [partial, complete, foreign]
                app.current_submission = partial
                state.set_submission(partial)
                await app.render_submissions()
                await pilot.press("/", "down")
                field = app.query_one("#submission-filter", Input)
                field.value = "complete"
                field.cursor_position = len(field.value)
                await pilot.pause()
                self.assertEqual(app.visible_submissions, [complete])
                self.assertEqual(app.submissions, [partial, complete, foreign])
                self.assertEqual(app.current_submission["_mode"], "partial")
                load.assert_not_called()
                await pilot.press("right")
                self.assertEqual(field.value, "duplicated")
                await pilot.press("enter")
                self.assertEqual(app.current_submission["_mode"], "partial")
                load.assert_not_called()
                await pilot.press("enter")
                await pilot.pause(0.2)
                self.assertEqual(app.current_submission["_mode"], "complete")
                load.assert_called_once()

    async def test_worker_cancellation_finishes_dom_update(self):
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def dom_update():
            entered.set()
            await release.wait()
            finished.set()

        worker = asyncio.create_task(tui._finish_dom_update(dom_update()))
        await entered.wait()
        worker.cancel()
        await asyncio.sleep(0)
        self.assertFalse(worker.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await worker
        self.assertTrue(finished.is_set())

    async def test_final_confirm_cancel_success_failure(self):
        self.cache_selection()
        with self.auth_patches(tasks=TASKS), patch.object(tui, "set_submission_final") as update:
            app = tui.NitroTUI(manager_client=FakeManager())
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                app.current_submission = {"id": "full-id", "state": "finished", "isFinal": False}
                app.action_view(3)
                await pilot.pause()
                await pilot.press("f")
                await pilot.pause()
                self.assertIsInstance(app.screen, tui.ConfirmScreen)
                update.assert_not_called()
                await pilot.press("n")
                await pilot.pause()
                self.assertFalse(app.current_submission["isFinal"])
                await pilot.press("f")
                await pilot.pause()
                await pilot.press("y")
                await pilot.pause(0.2)
                self.assertTrue(app.current_submission["isFinal"])
                self.assertEqual(update.call_args.args[-2:], ("full-id", True))
                self.assertEqual(str(app.query_one("#submission-final", Button).label), "Unset final")
                update.side_effect = RuntimeError("server refused")
                await pilot.click("#submission-final")
                await pilot.pause()
                await pilot.press("y")
                await pilot.pause(0.2)
                self.assertTrue(app.current_submission["isFinal"])
                self.assertIn("server refused", str(app.query_one("#status-line").content))

    async def test_pending_poller_deduplicates_and_stops_on_view_exit(self):
        self.cache_selection()
        pending = {"id": "waiting-id", "state": "pending", "username": "tester"}
        with self.auth_patches(tasks=TASKS), patch.object(tui, "load_submission", return_value=pending) as load, patch.object(tui, "SUBMISSION_POLL_INTERVAL", 0.03):
            app = tui.NitroTUI(manager_client=FakeManager())
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.5)
                app.current_submission = dict(pending)
                app.action_view(3)
                await pilot.pause(0.1)
                worker = app._submission_poller
                app._resume_pending_submission_poll_current()
                self.assertIs(app._submission_poller, worker)
                self.assertGreaterEqual(load.call_count, 2)
                app.action_view(1)
                await pilot.pause(0.1)
                count = load.call_count
                await pilot.pause(0.1)
                self.assertEqual(load.call_count, count)
                self.assertTrue(worker.is_finished)
