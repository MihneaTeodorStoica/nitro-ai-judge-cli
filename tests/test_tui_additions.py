from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

from textual.widgets import Button, Input, ListView, SelectionList, Static

import test_tui as _tui_tests

CONTEST = _tui_tests.CONTEST
TASKS = _tui_tests.TASKS
state = _tui_tests.state
tui = _tui_tests.tui


class TUIPilotAdditionsTests(unittest.IsolatedAsyncioTestCase):
    # Reuse the existing Pilot fixture without inheriting its complete test suite.
    setUp = _tui_tests.TUIPilotTests.setUp
    tearDown = _tui_tests.TUIPilotTests.tearDown
    auth_patches = _tui_tests.TUIPilotTests.auth_patches
    cache_selection = _tui_tests.TUIPilotTests.cache_selection

    async def test_welcome_is_dismissible_and_only_shown_once(self) -> None:
        marker = self.root / "state" / "welcome-seen"
        finish_auth = asyncio.Event()

        async def restore(_session, saved):
            await finish_auth.wait()
            return saved

        with (
            self.auth_patches(),
            patch.dict(os.environ, {"NAIJ_NO_GREETING": "0"}),
            patch.object(tui.TUIAuthSession, "restore", restore),
        ):
            app = tui.NitroTUI(show_welcome=True)
            async with app.run_test(size=(60, 20), notifications=True) as pilot:
                await _tui_tests.wait_for_ui(marker.is_file)
                self.assertIsNone(app.session.state)
                finish_auth.set()
                toast = app.screen.query_one("Toast")
                message = toast.render().plain
                self.assertIn("Welcome to NAIJ. Star the project on GitHub if you find it useful.", message)
                repo = "https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli"
                self.assertIn(repo, message.splitlines())
                self.assertIn(repo + "/issues", message.splitlines())
                self.assertIn(toast.region, app.screen.size.region)
                self.assertEqual(app.focused.id, "contest-list")
                if os.name != "nt":
                    self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
                await _tui_tests.click_rendered(pilot, toast)
                await _tui_tests.wait_for_ui(lambda: not app.screen.query("Toast"))
                self.assertEqual(app.focused.id, "contest-list")

            app = tui.NitroTUI(show_welcome=True)
            async with app.run_test(size=(60, 20), notifications=True) as pilot:
                await _tui_tests.wait_for_ui(lambda: app.session.state is not None)
                await pilot.pause()
                self.assertFalse(app.screen.query("Toast"))

    async def test_welcome_waits_until_login_is_dismissed(self) -> None:
        marker = self.root / "state" / "welcome-seen"
        with (
            self.auth_patches(),
            patch.dict(os.environ, {"NAIJ_NO_GREETING": "0"}),
            patch.object(tui, "load_state", return_value=None),
        ):
            app = tui.NitroTUI(show_welcome=True)
            async with app.run_test(size=(60, 20), notifications=True) as pilot:
                await _tui_tests.wait_for_ui(
                    lambda: isinstance(app.screen, tui.LoginScreen)
                    and getattr(app.focused, "id", None) == "login-username"
                )
                self.assertFalse(marker.exists())
                self.assertFalse(app.screen.query("Toast"))
                await pilot.press("escape")
                await _tui_tests.wait_for_ui(marker.is_file)
                self.assertTrue(app.screen.query("Toast"))

    async def test_welcome_opt_out_and_noninteractive_do_not_look_up_the_marker(self) -> None:
        with self.auth_patches(), patch.object(tui, "resolve_state_paths") as resolve:
            for interactive, value in ((False, "0"), (True, "1")):
                with self.subTest(interactive=interactive), patch.dict(os.environ, {"NAIJ_NO_GREETING": value}):
                    app = tui.NitroTUI(show_welcome=interactive)
                    async with app.run_test(notifications=True) as pilot:
                        await _tui_tests.wait_for_ui(lambda: app.session.state is not None)
                        await pilot.pause()
                        self.assertFalse(app.screen.query("Toast"))
        resolve.assert_not_called()
        self.assertFalse((self.root / "state" / "welcome-seen").exists())

    async def test_welcome_skips_unwritable_state(self) -> None:
        unusable_root = self.root / "not-a-directory"
        unusable_root.touch()
        with (
            self.auth_patches(),
            patch.dict(os.environ, {"NAIJ_NO_GREETING": "0"}),
            patch.object(tui, "resolve_state_paths", return_value=SimpleNamespace(root=str(unusable_root))) as resolve,
        ):
            app = tui.NitroTUI(show_welcome=True)
            async with app.run_test(notifications=True) as pilot:
                await _tui_tests.wait_for_ui(lambda: resolve.called)
                await pilot.pause()
                self.assertFalse(app.screen.query("Toast"))

    async def test_welcome_does_not_start_on_resize(self) -> None:
        with self.auth_patches(), patch.dict(os.environ, {"NAIJ_NO_GREETING": "0"}):
            app = tui.NitroTUI(show_welcome=True)
            async with app.run_test(size=(55, 19), notifications=True) as pilot:
                await _tui_tests.wait_for_ui(lambda: app.session.state is not None)
                await pilot.pause()
                await pilot.resize_terminal(60, 20)
                self.assertFalse(app.screen.query("Toast"))
                self.assertFalse((self.root / "state" / "welcome-seen").exists())

    async def test_proxy_submission_requires_source_before_calling_api(self) -> None:
        self.cache_selection()
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(
                tui, "runtime", return_value=SimpleNamespace(submission_proxy=True)
            ),
            patch.object(
                tui, "create_submission", return_value={"submissionID": "new"}
            ) as create,
            patch.object(
                tui, "load_submission", return_value={"id": "new", "state": "finished"}),
            patch.object(tui, "SUBMISSION_POLL_INTERVAL", 0.01),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("s")
                await pilot.pause()
                app.screen.query_one("#submit-output", Input).value = "answer.csv"
                await pilot.press("enter", "enter", "enter")
                await pilot.pause()

                self.assertIsInstance(app.screen, tui.SubmitScreen)
                self.assertEqual(app.focused.id, "submit-source")
                self.assertIn(
                    "Enter a source file",
                    str(app.screen.query_one("#submit-error", Static).content),
                )
                create.assert_not_called()

                app.screen.query_one("#submit-source", Input).value = "solution.py"
                await pilot.press("enter", "enter")
                await pilot.pause(0.2)

                create.assert_called_once()
                self.assertEqual(create.call_args.args[5:7], ("answer.csv", "solution.py"))

    async def test_notebook_session_loss_restores_draft_without_retry(self) -> None:
        self.cache_selection()
        command = "naij --api-url https://proxy.example --submission-proxy login --jupyter-url https://notebook.example"
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "runtime", return_value=SimpleNamespace(submission_proxy=True)),
            patch.object(tui, "create_submission", side_effect=tui.CloudSessionRequired(command)) as create,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause(.2)
                await pilot.press("s")
                await pilot.pause()
                await pilot.press("enter", "enter", "enter")
                self.assertEqual(app.focused.id, "submit-output")
                fields = {"output": "~/My Folder/model.bin", "source": "notebook source.py", "note": "fixture note"}
                app.screen.query_one("#submit-output", Input).value = fields["output"]
                await pilot.click("#submit-confirm")
                self.assertEqual(app.focused.id, "submit-source")
                create.assert_not_called()
                for key in ("source", "note"):
                    app.screen.query_one(f"#submit-{key}", Input).value = fields[key]
                await pilot.press("enter", "enter")
                await pilot.pause(.2)
                self.assertIsInstance(app.screen, tui.SubmitScreen)
                self.assertIn(command, str(app.screen.query_one("#submit-error", Static).content))
                for key, value in fields.items():
                    self.assertEqual(app.screen.query_one(f"#submit-{key}", Input).value, value)
                create.assert_called_once()
                await pilot.press("escape")

    async def test_proxy_script_output_stays_visible_and_scrollable(self) -> None:
        self.cache_selection()
        output = "[red] literal message\n" + "\n".join(f"script line {n}" for n in range(50))
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "runtime", return_value=SimpleNamespace(submission_proxy=True)),
            patch.object(tui, "create_submission", return_value={"id": "proxy-id", "prejudgingScriptOutput": output}),
            patch.object(tui, "load_submission", return_value={"id": "proxy-id", "state": "success"}),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(60, 20)) as pilot:
                await pilot.pause(.2)
                await pilot.press("s")
                await pilot.pause()
                app.screen.query_one("#submit-output", Input).value = "result.bin"
                app.screen.query_one("#submit-source", Input).value = "solution.py"
                await pilot.press("enter", "enter", "enter")
                await pilot.pause(.2)
                self.assertIsInstance(app.screen, tui.TextReportScreen)
                panel = app.screen.query_one("#report-dialog")
                self.assertEqual(str(panel.query_one("#report-content", Static).content), output)
                await pilot.press("pagedown")
                await pilot.pause(.2)
                self.assertGreater(panel.scroll_y, 0)
                await pilot.press("escape")

    async def test_known_cloud_only_task_refuses_direct_submit(self) -> None:
        self.cache_selection()
        cloud_task = {**TASKS[0], "hasPreJudgingScript": True}
        with (
            self.auth_patches(tasks=[cloud_task]),
            patch.object(tui, "create_submission") as submit,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("s")
                self.assertNotIsInstance(app.screen, tui.SubmitScreen)
                self.assertIn("Contestant Cloud pre-judging", str(app.query_one("#status-line", Static).content))
                submit.assert_not_called()

    async def test_download_summary_shows_all_retained_paths_and_keeps_clean_success_short(self) -> None:
        self.cache_selection()
        clean = {"category": "statement", "path": str(self.root / "statement.md")}
        retained = [
            {"category": "train_data", "path": str(self.root / "train.zip"),
             "warning": "Unsafe member refused\n" + "detail line\n" * 24},
            {"category": "Custom-Data", "path": str(self.root / "custom.zip"),
             "warning": "Compression ratio exceeds limit"},
        ]
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "download_task_data", side_effect=[[*retained, clean], [clean]]) as download,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(60, 20)) as pilot:
                await pilot.pause(0.2)
                await app.perform_download(tui.DownloadRequest(["train_data", "Custom-Data", "statement"], str(self.root), None))
                await pilot.pause()
                self.assertIsInstance(app.screen, tui.TextReportScreen)
                report = app.screen.query_one("#report-dialog")
                summary = str(report.query_one("#report-content", Static).content)
                for path in [*retained, clean]:
                    self.assertIn(path["path"], summary)
                self.assertIn("Unsafe member refused", summary)
                self.assertIn("Compression ratio exceeds limit", summary)
                self.assertEqual(summary.count("Extraction skipped"), 2)
                await pilot.press("pagedown")
                await pilot.pause(.2)
                self.assertGreater(report.scroll_y, 0)
                await pilot.press("escape")

                await app.perform_download(tui.DownloadRequest(["statement"], str(self.root), None))
                self.assertNotIsInstance(app.screen, tui.TextReportScreen)
                self.assertIn("Downloaded 1 item(s).", str(app.query_one("#status-line", Static).content))
                self.assertEqual(download.call_count, 2)

    async def test_data_and_download_use_exact_scoped_cached_categories_offline(self) -> None:
        self.cache_selection()
        state.update_cache("task_files", "org/contest/backend-7", [{"key": "custom_archive"}, {"key": "Custom-Data"}])
        state.update_cache("task_files", "org/contest/backend-9", [{"key": "Other-Task-Only"}])
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "load_task_file_categories", side_effect=RuntimeError("offline")),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause(.2)
                await pilot.press("2")
                data = str(app.query_one("#data-content", Static).content)
                self.assertIn("Cached task data", data)
                self.assertIn("Starter kit", data)
                self.assertIn("Custom-Data", data)
                self.assertNotIn("Other-Task-Only", data)
                await pilot.press("d")
                self.assertEqual(app.screen.query_one("#download-categories", SelectionList).selected,
                                 ["custom_archive", "Custom-Data"])
                await pilot.press("escape")

    async def test_file_permission_refusal_hides_previously_cached_downloads(self) -> None:
        self.cache_selection()
        state.update_cache("task_files", "org/contest/backend-7", [{"key": "train_data"}])
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "load_task_file_categories", side_effect=tui.TaskFilePermissionError("restricted")),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause(.2)
                await pilot.press("2", "d")
                self.assertNotIsInstance(app.screen, tui.DownloadScreen)
                data = str(app.query_one("#data-content", Static).content)
                self.assertNotIn("Train data", data)
                self.assertIn("No downloadable data", data)

    async def test_offline_submission_rows_and_selected_detail_survive_rerender(self) -> None:
        self.cache_selection()
        cached = {
            "id": "offline-submission",
            "username": "tester",
            "state": "finished",
            "verdictMessage": "Cached verdict",
        }
        state.update_cache("submissions", "org/contest/backend-7", [cached])
        state.set_submission(cached)
        with (
            self.auth_patches(contests=[CONTEST], tasks=TASKS),
            patch.object(tui, "load_submissions", side_effect=RuntimeError("offline")),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("3")
                await pilot.pause(0.2)
                rows = app.query_one("#submission-list", ListView)
                self.assertEqual(len(rows.children), 1)
                self.assertEqual(app.current_submission["id"], "offline-submission")
                self.assertIn(
                    "Stale cache · tester",
                    str(app.query_one("#submission-title", Static).content),
                )

                app.current_submission = {**cached, "verdictMessage": "Selected detail"}
                await app.render_submissions()

                self.assertEqual(len(rows.children), 1)
                self.assertEqual(app.current_submission["verdictMessage"], "Selected detail")
                self.assertIn(
                    "Selected detail",
                    str(app.query_one("#submission-detail", Static).content),
                )


    async def test_refresh_reconciles_exact_mode_and_committed_filter_clears_selection(self) -> None:
        self.cache_selection()
        base = {"id": "same-id", "username": "tester", "state": "success"}
        partial = {**base, "_mode": "partial"}
        complete = {**base, "_mode": "complete", "completeTaskScore": 72}
        state.update_cache("submissions", "org/contest/backend-7", [partial, complete])
        state.set_submission(complete)
        rows = {"partial": [partial], "complete": [complete]}

        def list_rows(*_args, mode, **_kwargs):
            return rows[mode], 1

        with (
            self.auth_patches(tasks=TASKS),
            patch.object(tui, "load_submissions", side_effect=list_rows),
            patch.object(tui, "load_submission", return_value=complete) as detail,
            patch.object(tui, "set_submission_final") as final,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("3")
                await pilot.pause(0.2)
                view = app.query_one("#submission-list", ListView)
                self.assertEqual(view.highlighted_child.entity_key, ("same-id", "complete"))
                rows["complete"] = [{**complete, "id": "inserted"}, complete]
                await pilot.press("r")
                await pilot.pause(0.2)
                self.assertEqual(view.highlighted_child.entity_key, ("same-id", "complete"))
                self.assertEqual(state.load_context()["submission"]["_mode"], "complete")

                await pilot.press("/")
                field = app.query_one("#submission-filter", Input)
                field.value = "no matching submission"
                await pilot.pause()
                self.assertEqual(state.selected_submission(), "same-id")
                self.assertEqual(app.current_submission["_mode"], "complete")
                self.assertTrue(app.query_one("#submission-final", Button).disabled)
                await pilot.press("escape")
                self.assertEqual(view.highlighted_child.entity_key, ("same-id", "complete"))

                await pilot.press("/")
                field.value = "no matching submission"
                await pilot.press("enter")
                self.assertIsNone(app.current_submission)
                self.assertIsNone(state.selected_submission())
                self.assertTrue(app.query_one("#submission-final", Button).disabled)
                self.assertIn("Select a submission", str(app.query_one("#submission-detail", Static).content))
                await pilot.press("f")
                final.assert_not_called()

                await pilot.press("/")
                field.value = ""
                await pilot.press("enter")
                self.assertIsNone(app.current_submission)
                view.index = 2
                await pilot.press("enter")
                await pilot.pause(0.1)
                self.assertEqual(detail.call_args.kwargs["mode"], "complete")
                rows["complete"] = rows["complete"][:1]
                await pilot.press("r")
                await pilot.pause(0.2)
                self.assertIsNone(state.selected_submission())
                self.assertIsNone(app.current_submission)
                self.assertGreater(len(view.children), 0)

    async def test_cancelled_login_labels_cache_and_new_account_hides_old_rows(self) -> None:
        self.cache_selection()
        cached = {"id": "old-account", "username": "tester", "state": "success"}
        state.update_cache("submissions", "org/contest/backend-7", [cached])
        state.set_submission(cached)
        next_account = {**_tui_tests.AUTH_STATE, "username": "different"}
        live = {"id": "new-account", "username": "different", "state": "success"}

        with (
            self.auth_patches(tasks=TASKS),
            patch.object(tui, "load_state", side_effect=[None, next_account]),
            patch.object(tui, "save_token_state") as save,
            patch.object(tui, "do_login", side_effect=[
                {"success": False, "error": "Login rejected"},
                {"success": True, "tokens": {"accessToken": "token"}, "username": "different"},
            ]),
            patch.object(tui, "load_submissions", side_effect=RuntimeError("unavailable")) as load,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.1)
                app.screen.query_one("#login-username", Input).value = "different"
                await pilot.press("enter")
                app.screen.query_one("#login-password", Input).value = "invalid"
                await pilot.press("enter")
                await pilot.pause(0.1)
                self.assertIn("Login rejected", str(app.screen.query_one("#login-error", Static).content))
                save.assert_not_called()
                await pilot.press("escape", "3")
                await pilot.pause(0.1)
                title = app.query_one("#submission-title", Static)
                self.assertIn("Stale cache · tester", str(title.content))
                self.assertEqual([row["id"] for row in app.visible_submissions], ["old-account"])
                self.assertTrue(app.query_one("#submission-final", Button).disabled)

                await pilot.press("r")
                app.screen.query_one("#login-username", Input).value = "different"
                await pilot.press("enter")
                app.screen.query_one("#login-password", Input).value = "valid"
                await pilot.press("enter")
                await pilot.pause(0.2)
                self.assertNotIn("tester", str(title.content))
                self.assertFalse(app.visible_submissions)
                self.assertIsNone(app.current_submission)
                self.assertIsNone(state.selected_submission())
                self.assertEqual({call.kwargs["author"] for call in load.call_args_list}, {"different"})

                load.side_effect = lambda *_args, mode, **_kwargs: ([live] if mode == "partial" else [], 1)
                await pilot.press("r")
                await pilot.pause(0.2)
                self.assertEqual([row["id"] for row in app.visible_submissions], ["new-account"])
                self.assertNotIn("Stale", str(title.content))

    async def test_final_success_updates_both_modes_and_scoped_cache_when_refresh_fails(self) -> None:
        self.cache_selection()
        task = "org/contest/backend-7"
        common = {"username": "tester", "state": "success"}
        first = {**common, "id": "first", "isFinal": True, "_mode": "partial"}
        second = {**common, "id": "second", "isFinal": False, "_mode": "partial"}
        second_complete = {**second, "_mode": "complete"}
        third = {**common, "id": "third", "isFinal": False, "_mode": "partial"}
        page = f"{task}?author=tester&page=2&page_size=25&mode=complete"
        state.update_cache("submissions", task, [first, second, third, second_complete])
        state.update_cache("submissions", page, [second_complete])
        state.set_submission(second_complete)
        fail_refresh = False

        def list_rows(*_args, mode, **_kwargs):
            if fail_refresh:
                raise RuntimeError("refresh unavailable")
            return ([first, second, third] if mode == "partial" else [second_complete]), 1

        def set_final(_cookies, _bearer, sid, final):
            nonlocal fail_refresh
            if sid == "third":
                raise RuntimeError("final limit reached")
            self.assertEqual((sid, final), ("second", True))
            fail_refresh = True

        with (
            self.auth_patches(tasks=TASKS),
            patch.object(tui, "load_submissions", side_effect=list_rows),
            patch.object(tui, "load_submission", return_value=third),
            patch.object(tui, "set_submission_final", side_effect=set_final),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("3")
                await pilot.pause(0.2)
                await pilot.press("f")
                self.assertFalse(app.current_submission["isFinal"])
                await pilot.press("y")
                await pilot.pause(0.2)

                expected = [("first", True), ("second", True), ("third", False), ("second", True)]
                self.assertEqual([(row["id"], row["isFinal"]) for row in app.visible_submissions], expected)
                self.assertEqual([(row["id"], row["isFinal"]) for row in state.cached_items("submissions", task)], expected)
                self.assertTrue(state.cached_items("submissions", page)[0]["isFinal"])
                self.assertTrue(state.load_context()["submission"]["isFinal"])
                self.assertIn("Final: yes", str(app.query_one("#submission-detail", Static).content))
                self.assertIn("Stale cache · tester", str(app.query_one("#submission-title", Static).content))

                app.query_one("#submission-list", ListView).index = 2
                await pilot.press("enter")
                await pilot.pause(0.1)
                await pilot.click("#submission-final")
                await pilot.press("y")
                await pilot.pause(0.2)
                self.assertFalse(app.current_submission["isFinal"])
                self.assertEqual([(row["id"], row["isFinal"]) for row in app.visible_submissions], expected)
                self.assertIn("final limit reached", str(app.query_one("#status-line", Static).content))

    async def test_final_confirmation_and_response_are_bound_to_selection(self) -> None:
        self.cache_selection()
        common = {"username": "tester", "state": "success", "isFinal": False}
        first = {**common, "id": "first"}
        second = {**common, "id": "second"}
        state.update_cache("submissions", "org/contest/backend-7", [first, second])
        state.set_submission(first)
        rows = [first, second]
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def list_rows(*_args, mode, **_kwargs):
            return (list(rows) if mode == "partial" else []), 1

        def update_final(_cookies, _bearer, sid, final):
            self.assertEqual((sid, final), ("second", True))
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(2):
                raise TimeoutError("test final request did not release")

        with (
            self.auth_patches(tasks=TASKS),
            patch.object(tui, "load_submissions", side_effect=list_rows),
            patch.object(tui, "load_submission", return_value=second),
            patch.object(tui, "set_submission_final", side_effect=update_final) as update,
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("3")
                await pilot.pause(0.2)
                await pilot.press("f")
                self.assertIsInstance(app.screen, tui.ConfirmScreen)
                rows.pop(0)
                app.refresh_submissions()
                await pilot.pause(0.2)
                await pilot.press("y")
                update.assert_not_called()
                self.assertIsNone(app.current_submission)

                await pilot.press("enter")
                await pilot.pause(0.1)
                await pilot.press("f", "y")
                try:
                    await asyncio.wait_for(entered.wait(), 2)
                    self.assertFalse(app.current_submission["isFinal"])
                    self.assertFalse(state.load_context()["submission"]["isFinal"])
                    app.open_task(TASKS[1])
                finally:
                    release.set()
                await pilot.pause(0.2)
                update.assert_called_once()
                self.assertEqual(state.selected_task(), "backend-9")
                self.assertIsNone(state.selected_submission())
                self.assertIsNone(app.current_submission)

    async def test_late_poll_from_another_mode_cannot_replace_detail(self) -> None:
        self.cache_selection()
        partial = {
            "id": "same-id", "_mode": "partial", "username": "tester", "state": "success",
            "verdictMessage": "Partial feedback",
        }
        complete = {**partial, "_mode": "complete", "state": "processing"}
        state.update_cache("submissions", "org/contest/backend-7", [partial, complete])
        state.set_submission(complete)
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def list_rows(*_args, mode, **_kwargs):
            return ([partial] if mode == "partial" else [complete]), 1

        def feedback(*_args, mode, **_kwargs):
            if mode == "complete":
                loop.call_soon_threadsafe(entered.set)
                if not release.wait(2):
                    raise TimeoutError("test poll did not release")
                return {**complete, "state": "fail", "verdictMessage": "Complete feedback"}
            return partial

        with (
            self.auth_patches(tasks=TASKS),
            patch.object(tui, "load_submissions", side_effect=list_rows),
            patch.object(tui, "load_submission", side_effect=feedback),
        ):
            app = tui.NitroTUI()
            async with app.run_test(size=(110, 30)) as pilot:
                await pilot.pause(0.2)
                await pilot.press("3")
                try:
                    await asyncio.wait_for(entered.wait(), 2)
                    await pilot.pause(0.1)
                    await pilot.press("up", "enter")
                    await pilot.pause(0.1)
                    self.assertEqual(app.current_submission["_mode"], "partial")
                finally:
                    release.set()
                await pilot.pause(0.2)
                detail = str(app.query_one("#submission-detail", Static).content)
                self.assertIn("Partial feedback", detail)
                self.assertNotIn("Complete feedback", detail)
                self.assertEqual(state.load_context()["submission"]["_mode"], "partial")


if __name__ == "__main__":
    unittest.main()
