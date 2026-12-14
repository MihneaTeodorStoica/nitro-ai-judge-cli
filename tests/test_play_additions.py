from __future__ import annotations

import contextlib
import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import Mock, patch

from nitro_ai_judge_cli import cli, play, state
from nitro_ai_judge_cli.play_manager_client import ManagerClient
from nitro_ai_judge_cli.play_protocol import WireError


class DetachedPlayTests(unittest.TestCase):
    def test_perform_detach_queues_without_waiting(self) -> None:
        client = Mock()
        client.action.return_value = {"operation_id": "op-detached"}
        output = io.StringIO()

        with patch.object(play, "_client", return_value=client) as get_client, contextlib.redirect_stdout(output):
            result = play.perform_play_action("org", "contest", "play", detach=True)

        self.assertEqual(result, {"operation_id": "op-detached", "detached": True})
        get_client.assert_called_once_with(yes=False)
        client.action.assert_called_once_with("org", "contest", "play")
        client.wait_operation.assert_not_called()
        self.assertEqual(output.getvalue().splitlines(), [
            "Operation accepted for org/contest: op-detached",
            "Details: naij play operation op-detached",
            "Wait: naij play operation op-detached --wait",
            "Cancel: naij play operation op-detached --cancel",
        ])

    def test_cli_detaches_each_mutation_without_waiting_or_opening(self) -> None:
        cases = (
            (None, "play", ()),
            ("play", "play", ()),
            ("up", "play", ()),
            ("recreate", "recreate", ()),
            ("pull", "pull", ()),
            ("start", "start", ()),
            ("stop", "stop", ()),
            ("restart", "restart", ()),
            ("delete-container", "delete-container", ()),
            ("delete-image", "delete-image", ("--yes",)),
            ("delete-workspace", "delete-workspace", ("--force",)),
            ("down", "delete-container", ()),
            ("down", "delete-workspace", ("--volumes", "--force")),
        )
        for name, action, flags in cases:
            client = Mock()
            client.action.return_value = {
                "operation_id": "reused-op",
                "operation": {"id": "reused-op", "status": "running"},
            }
            output = io.StringIO()
            args = ["play", *([name] if name else []), "org/contest", "--detach", *flags]

            with (
                self.subTest(args=args),
                patch.object(cli, "load_context", return_value={}),
                patch.object(play, "_client", return_value=client),
                patch.object(play, "Spinner", side_effect=AssertionError("spinner")),
                patch.object(play.webbrowser, "open", side_effect=AssertionError("browser")),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(cli.main(args), 0)
                self.assertEqual(client.action.call_count, 1)
                self.assertEqual(client.action.call_args.args, ("org", "contest", action))
                client.wait_operation.assert_not_called()
                client.operation.assert_not_called()
                client.open_info.assert_not_called()
                self.assertIn("Operation accepted for org/contest: reused-op", output.getvalue())
                self.assertIn("naij play operation reused-op --wait", output.getvalue())

    def test_workspace_confirmation_still_applies_before_detaching(self) -> None:
        args = ["play", "down", "org/contest", "--volumes", "--detach"]
        client = Mock()
        client.action.return_value = {"operation_id": "confirmed-op"}
        with (
            patch.object(cli, "load_context", return_value={}),
            patch.object(play, "_client", return_value=client) as get_client,
            patch.object(play.sys.stdin, "isatty", return_value=True),
            patch("builtins.input", side_effect=["another/contest", "org/contest"]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cli.main(args), 1)
            get_client.assert_not_called()
            self.assertEqual(cli.main(args), 0)

        client.action.assert_called_once_with(
            "org", "contest", "delete-workspace", confirm_ref="org/contest"
        )
        client.wait_operation.assert_not_called()

    def test_rejected_detach_is_not_reported_as_accepted(self) -> None:
        client = Mock()
        client.action.side_effect = WireError("competition_busy", "org/contest is busy", status=409)
        output = io.StringIO()
        with (
            patch.object(cli, "load_context", return_value={}),
            patch.object(play, "_client", return_value=client),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(cli.main(["play", "restart", "org/contest", "--detach"]), 1)

        self.assertIn("org/contest is busy", output.getvalue())
        self.assertNotIn("naij play operation", output.getvalue())
        client.wait_operation.assert_not_called()


class ContextFreePlayListingTests(unittest.TestCase):
    def test_cli_ls_uses_manager_state_without_loading_context(self) -> None:
        client = Mock()
        client.info.return_value = {"identity": "naij-play-manager", "api_version": 1}
        client.competitions.return_value = []
        output = io.StringIO()

        with (
            patch.object(cli, "load_context", side_effect=AssertionError("context")),
            patch.object(ManagerClient, "from_state", return_value=client) as from_state,
            patch.object(play, "_client", side_effect=AssertionError("_client")),
            contextlib.redirect_stdout(output),
        ):
            result = cli.main(["play", "ls"])

        self.assertEqual(result, 0)
        from_state.assert_called_once_with()
        client.competitions.assert_called_once_with()
        self.assertIn("No managed Play environments", output.getvalue())

    def test_inventory_shows_only_active_operations_in_both_formats(self) -> None:
        def snapshot(competition, status, count):
            reference = f"org/{competition}"
            return {
                "reference": reference, "image_state": "ready", "workspace_state": "running",
                "service_health": "healthy", "containers": count,
                "operation": {
                    "id": f"{competition}-op", "competition": reference, "action": "play",
                    "status": status, "stage": "preparing" if status == "running" else status,
                    "message": "", "created_at": 1, "updated_at": 2,
                },
            }

        items = [snapshot("one", "queued", 0), snapshot("two", "running", 2),
                 snapshot("three", "complete", 2)]
        for flags in ([], ["--json"]):
            client = Mock()
            client.info.return_value = {"identity": "naij-play-manager", "api_version": 1}
            client.competitions.return_value = items
            output = io.StringIO()
            with (
                self.subTest(flags=flags),
                patch.object(cli, "load_context", side_effect=AssertionError("context")),
                patch.object(state, "load_context", side_effect=AssertionError("context")),
                patch.object(ManagerClient, "from_state", return_value=client),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(cli.main(["play", "ls", *flags]), 0)

            client.competitions.assert_called_once_with()
            if flags:
                queued, running, complete = json.loads(output.getvalue())["data"]
                self.assertEqual(queued["operation"]["id"], "one-op")
                self.assertEqual(running["operation"]["id"], "two-op")
                self.assertEqual(running["containers"], 2)
                self.assertNotIn("operation", complete)
            else:
                self.assertIn("org/one  ready  running  healthy  0  queued:one-op", output.getvalue())
                self.assertIn("org/two  ready  running  healthy  2  running:two-op", output.getvalue())
                self.assertIn("org/three  ready  running  healthy  2  -", output.getvalue())
                self.assertNotIn("three-op", output.getvalue())

    def test_human_inventory_rejects_an_unrelated_service(self) -> None:
        client = Mock()
        client.info.return_value = {"identity": "unrelated-service", "api_version": 1}
        output = io.StringIO()
        with (
            patch.object(ManagerClient, "from_state", return_value=client),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(cli.main(["play", "ls"]), 1)
        self.assertIn("not a Nitro Play manager", output.getvalue())
        client.competitions.assert_not_called()

    def test_cli_operations_uses_manager_state_without_loading_context(self) -> None:
        client = Mock()
        client.info.return_value = {"identity": "naij-play-manager", "api_version": 1}
        client.operations.return_value = []
        output = io.StringIO()

        with (
            patch.object(cli, "load_context", side_effect=AssertionError("context")),
            patch.object(ManagerClient, "from_state", return_value=client) as from_state,
            patch.object(play, "_client", side_effect=AssertionError("_client")),
            contextlib.redirect_stdout(output),
        ):
            result = cli.main([
                "play", "operations", "--limit", "7", "--offset", "14",
                "--competition", "org/contest", "--status", "running", "--action", "pull",
            ])

        self.assertEqual(result, 0)
        from_state.assert_called_once_with()
        client.operations.assert_called_once_with(
            limit=7, offset=14, competition="org/contest", status="running", action="pull"
        )
        self.assertIn("No Play operations", output.getvalue())

    def test_history_missing_on_an_older_manager_suggests_an_upgrade(self) -> None:
        client = ManagerClient("http://localhost", "token")
        for flags in ([], ["--json"]):
            stdout, stderr = io.StringIO(), io.StringIO()
            missing = HTTPError(
                "http://localhost/nitro/api/v1/operations", 404, "Not Found",
                {}, io.BytesIO(b"404: Not Found"),
            )
            with (
                self.subTest(flags=flags),
                patch.object(ManagerClient, "from_state", return_value=client),
                patch.object(client, "info", return_value={"identity": "naij-play-manager", "api_version": 1}),
                patch("urllib.request.urlopen", side_effect=missing),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                self.assertEqual(cli.main(["play", "operations", *flags]), 1)

            self.assertIn("naij play manager update", (stderr if flags else stdout).getvalue())
            if flags:
                self.assertEqual(stdout.getvalue(), "")

    def test_operation_uses_the_exact_id_without_selected_context(self) -> None:
        for flag, method, status in (
            ([], "operation", "running"), (["--wait"], "wait_operation", "complete"),
            (["--cancel"], "cancel", "cancelled"),
        ):
            client = Mock()
            client.info.return_value = {"identity": "naij-play-manager", "api_version": 1}
            requested = getattr(client, method)
            requested.return_value = {"id": "exact-42", "status": status, "message": "Current operation"}
            output = io.StringIO()
            with (
                self.subTest(flag=flag),
                patch.object(cli, "load_context", side_effect=AssertionError("context")),
                patch.object(ManagerClient, "from_state", return_value=client),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(cli.main(["play", "operation", "exact-42", *flag]), 0)

            if method == "wait_operation":
                requested.assert_called_once_with("exact-42", timeout=None, progress=play._progress)
            else:
                requested.assert_called_once_with("exact-42")
            self.assertIn("exact-42", output.getvalue())
            self.assertIn(status, output.getvalue())


class PlayArgumentValidationTests(unittest.TestCase):
    def test_parser_rejects_detach_with_open_before_dispatch(self) -> None:
        for action in ([], ["play"], ["up"], ["recreate"]):
            with (
                self.subTest(action=action),
                patch.object(cli, "load_context", side_effect=AssertionError("context")),
                patch.object(play, "_client", side_effect=AssertionError("manager")),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                cli.main(["play", *action, "org/contest", "--detach", "--open"])
            self.assertEqual(caught.exception.code, 2)

    def test_parser_rejects_out_of_range_history_filters(self) -> None:
        parser = cli.build_parser()
        for option, value in (("--limit", "0"), ("--limit", "201"), ("--offset", "-1"), ("--offset", "100001")):
            with self.subTest(option=option, value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parser.parse_args(["play", "operations", option, value])

    def test_parser_rejects_detach_for_readonly_actions(self) -> None:
        parser = cli.build_parser()
        for action in ("status", "ps", "cancel", "open", "logs"):
            with self.subTest(action=action), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(["play", action, "org/contest", "--detach"])
