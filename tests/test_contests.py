from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nitro_ai_judge_cli import api, config, contests  # noqa: E402
from nitro_ai_judge_cli.transfers import receive  # noqa: E402
from tests.test_api import _Response  # noqa: E402


COOKIES = ("clearance", "session")
BEARER = "access-token"


class ContestRequestTests(unittest.TestCase):
    def setUp(self) -> None:
        runtime = patch.object(config, "_runtime", config.RuntimeConfig(config.DEFAULT_API_BASE_URL, False))
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_competitions_use_api_first_with_exact_params(self) -> None:
        response = {"competitions": [{"competitionSlug": "one"}], "lastPage": "3"}
        with (
            patch.object(
                contests, "api_request_text", return_value=(200, json.dumps(response), {})
            ) as api_request,
            patch.object(contests, "request_text") as site_request,
        ):
            items, last_page = contests.load_competitions_page(
                COOKIES, BEARER, page=2, page_size=25, featured=True
            )

        self.assertEqual(items, response["competitions"])
        self.assertEqual(last_page, 3)
        api_request.assert_called_once_with(
            path="/competitions",
            bearer=BEARER,
            params={"page": 2, "page_size": 25, "featured": "true"},
        )
        site_request.assert_not_called()

    def test_competitions_fall_back_to_site_after_unsupported_default_route(self) -> None:
        events: list[str] = []
        fallback = {
            "routes/competitions/index": {
                "data": {"items": [{"competitionSlug": "fallback"}], "lastPage": 2}
            }
        }

        def api_request(**kwargs: object) -> tuple[int, str, dict[str, str]]:
            events.append("api")
            return 404, "missing", {}

        def site_request(**kwargs: object) -> tuple[int, str, dict[str, str]]:
            events.append("site")
            return 200, json.dumps(fallback), {}

        with (
            patch.object(contests, "api_request_text", side_effect=api_request) as api_mock,
            patch.object(contests, "request_text", side_effect=site_request) as site_mock,
        ):
            items, last_page = contests.load_competitions_page(
                COOKIES, BEARER, page=1, page_size=20, featured=False
            )

        self.assertEqual(events, ["api", "site"])
        self.assertEqual(items, [{"competitionSlug": "fallback"}])
        self.assertEqual(last_page, 2)
        self.assertEqual(api_mock.call_args.kwargs["path"], "/competitions")
        site_mock.assert_called_once_with(
            path="/competitions.data",
            cookies=COOKIES,
            params={"page": 1, "page_size": 20, "featured": "false"},
        )

    def test_all_competition_pages_are_returned_in_page_order(self) -> None:
        def page(
            cookies: tuple[str, str],
            bearer: str,
            *,
            page: int,
            page_size: int,
            featured: bool | None,
        ) -> tuple[list[dict[str, int]], int]:
            return [{"page": page}], 3

        with patch.object(contests, "load_competitions_page", side_effect=page):
            items = contests.load_competitions(
                COOKIES,
                BEARER,
                page=None,
                page_size=20,
                featured=True,
                all_pages=True,
            )
        self.assertEqual(items, [{"page": 1}, {"page": 2}, {"page": 3}])

    def test_upstream_pagination_header_ends_full_final_page(self) -> None:
        pages = [
            [{"organizationSlug": "org", "competitionSlug": "first"}],
            [{"organizationSlug": "org", "competitionSlug": "second"}],
        ]
        with (
            patch.object(contests, "api_request_text", side_effect=[
                (200, json.dumps(page), {"X-Pagination-PageCount": "2"})
                for page in pages
            ]) as api_request,
            patch.object(contests, "request_text") as site,
        ):
            items = contests.load_competitions(
                COOKIES, BEARER, page=None, page_size=1, featured=None, all_pages=True,
            )

        self.assertEqual(items, [*pages[0], *pages[1]])
        self.assertEqual([call.kwargs["params"]["page"] for call in api_request.call_args_list], [1, 2])
        site.assert_not_called()

    def test_competition_pagination_is_capped_and_stops_on_repeated_pages(self) -> None:
        requested: list[int] = []

        def unique_page(*args: object, **kwargs: object) -> tuple[list[dict[str, int]], int]:
            page = int(kwargs["page"])
            requested.append(page)
            return [{"page": page}], 10**9

        with (
            patch.object(contests, "MAX_PAGINATION_PAGES", 4),
            patch.object(contests, "load_competitions_page", side_effect=unique_page),
        ):
            items = contests.load_competitions(
                COOKIES, BEARER, page=None, page_size=20, featured=None
            )
        self.assertEqual(requested, [1, 2, 3, 4])
        self.assertEqual(len(items), 4)

        requested.clear()

        def repeated_page(*args: object, **kwargs: object) -> tuple[list[dict[str, int]], int]:
            page = int(kwargs["page"])
            requested.append(page)
            return [{"page": min(page, 2)}], 10**9

        with patch.object(
            contests, "load_competitions_page", side_effect=repeated_page
        ):
            contests.load_competitions(
                COOKIES, BEARER, page=None, page_size=20, featured=None
            )
        self.assertEqual(requested, [1, 2, 3])

    def test_bare_api_lists_are_fetched_until_the_short_page(self) -> None:
        pages = {
            1: [{"id": 1}, {"id": 2}],
            2: [{"id": 3}, {"id": 4}],
            3: [{"id": 5}],
        }

        def api_request(**kwargs: object) -> tuple[int, str, dict[str, str]]:
            page = int(kwargs["params"]["page"])  # type: ignore[index]
            return 200, json.dumps(pages[page]), {}

        with (
            patch.object(contests, "api_request_text", side_effect=api_request) as request,
            patch.object(contests, "request_text") as site,
        ):
            items = contests.load_competitions(
                COOKIES,
                BEARER,
                page=None,
                page_size=2,
                featured=None,
                all_pages=True,
            )

        self.assertEqual(items, [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}, {"id": 5}])
        self.assertEqual(request.call_count, 3)
        site.assert_not_called()

    def test_tasks_try_only_scoped_api_then_scoped_site(self) -> None:
        events: list[str] = []
        fallback = {
            "routes/competition/layout": {"data": {"taskList": [{"id": "task-1"}]}}
        }

        def api_request(**kwargs: object) -> tuple[int, str, dict[str, str]]:
            events.append(str(kwargs["path"]))
            return 404, "", {}

        def site_request(**kwargs: object) -> tuple[int, str, dict[str, str]]:
            events.append(str(kwargs["path"]))
            return 200, json.dumps(fallback), {}

        with (
            patch.object(contests, "api_request_text", side_effect=api_request),
            patch.object(contests, "request_text", side_effect=site_request) as site,
        ):
            tasks = contests.load_tasks(COOKIES, BEARER, "org", "contest")

        self.assertEqual(tasks, [{"id": "task-1"}])
        self.assertEqual(
            events,
            [
                "/organization/org/competition/contest/tasks",
                "/competitions/org/contest.data",
            ],
        )
        site.assert_called_once_with(
            path="/competitions/org/contest.data", cookies=COOKIES
        )

    def test_api_task_list_keeps_backend_id_separate_from_display_number(self) -> None:
        tasks = [{"id": 73, "title": "First"}, {"id": 49, "title": "Second"}]
        with (
            patch.object(contests, "api_request_text", return_value=(200, json.dumps(tasks), {})) as api_request,
            patch.object(contests, "request_text") as site,
        ):
            result = contests.load_tasks(COOKIES, BEARER, "org", "contest")

        self.assertEqual(result, tasks)
        self.assertEqual(contests.find_task(result, "1")["id"], 73)
        self.assertEqual(contests.task_number(result, "73"), "1")
        api_request.assert_called_once_with(path="/organization/org/competition/contest/tasks", bearer=BEARER)
        site.assert_not_called()

    def test_authoritative_api_does_not_attempt_public_fallback(self) -> None:
        loaders = {
            "competitions": lambda: contests.load_competitions_page(
                COOKIES, BEARER, page=1, page_size=20, featured=True,
            ),
            "tasks": lambda: contests.load_tasks(COOKIES, BEARER, "org", "contest"),
            "task": lambda: contests.load_task_view(COOKIES, BEARER, "org", "contest", "73"),
        }
        default = config.RuntimeConfig(config.DEFAULT_API_BASE_URL, False)
        cases = [
            (default, 0, "transport failure"),
            (default, 200, '<html>wrong response</html>'),
            (default, 200, '{"message":"unexpected payload"}'),
            (default, 401, "sign in first"),
            (default, 403, "permission denied"),
            (default, 500, "server failure"),
            (config.RuntimeConfig("https://custom.invalid/api", False), 404, "absent"),
            (config.RuntimeConfig(f"{config.DEFAULT_API_BASE_URL}/other", False), 405, "absent"),
            (config.RuntimeConfig(config.DEFAULT_API_BASE_URL, True), 404, "absent"),
            (config.RuntimeConfig(config.DEFAULT_API_BASE_URL, False, api_source="PROXY_URL"), 405, "absent"),
        ]
        for kind, load in loaders.items():
            for runtime, status, body in cases:
                with (
                    self.subTest(kind=kind, runtime=runtime, status=status, body=body),
                    patch.object(config, "_runtime", runtime),
                    patch.object(contests, "api_request_text", return_value=(status, body, {})) as api_request,
                    patch.object(contests, "request_text") as site,
                    self.assertRaisesRegex(RuntimeError, "Unexpected" if status == 200 else f"HTTP {status}"),
                ):
                    load()
                api_request.assert_called_once()
                site.assert_not_called()

    def test_task_view_uses_api_first_and_site_fallback(self) -> None:
        task = {
            "id": 73,
            "title": "API",
            "statement": "# Task statement",
            "hasPreJudgingScript": True,
            "publishTestDataDuringCompetition": False,
            "finalSubmissionLimit": 2,
        }
        with (
            patch.object(
                contests,
                "api_request_text",
                return_value=(200, json.dumps(task), {}),
            ) as api_request,
            patch.object(contests, "request_text") as site_request,
        ):
            result = contests.load_task_view(COOKIES, BEARER, "org", "contest", "73")
        self.assertEqual(result["task"], task)
        api_request.assert_called_once_with(
            path="/organization/org/competition/contest/task/73", bearer=BEARER
        )
        site_request.assert_not_called()

        fallback = {
            "routes/task/layout": {"data": {"task": {"id": "7", "title": "Site"}}}
        }
        with (
            patch.object(contests, "api_request_text", return_value=(405, "", {})),
            patch.object(
                contests, "request_text", return_value=(200, json.dumps(fallback), {})
            ) as site_request,
        ):
            result = contests.load_task_view(COOKIES, BEARER, "org", "contest", "7")
        self.assertEqual(result["task"]["title"], "Site")
        site_request.assert_called_once_with(
            path="/competitions/org/contest/7/view.data", cookies=COOKIES
        )


class TaskFileTests(unittest.TestCase):
    def setUp(self) -> None:
        runtime = patch.object(config, "_runtime", config.RuntimeConfig(config.DEFAULT_API_BASE_URL, False))
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_validated_download_link_after_unsupported_api_preserves_query(self) -> None:
        link = "https://judge.nitro-ai.org/competitions/org/contest/7/train_data/download?token=x"
        with (
            patch.object(
                contests,
                "request",
                return_value=(200, b"csv", {"Content-Type": "text/csv"}),
            ) as site,
            patch.object(contests, "api_request_bytes", return_value=(405, b"", {})) as api_request,
        ):
            result = contests.download_task_file(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                "train-data",
                {"train_data": link},
            )
        self.assertEqual(result[1], b"csv")
        site.assert_called_once_with(
            path="/competitions/org/contest/7/train_data/download?token=x",
            cookies=COOKIES,
            timeout=180,
        )
        api_request.assert_called_once_with(
            path="/organization/org/competition/contest/task/7/file",
            bearer=BEARER,
            params={"file_category": "train_data"},
            timeout=180,
        )

    def test_download_never_uses_public_fallback_for_html_error_or_specific_missing_file(self) -> None:
        for response in (
            (200, b"<!doctype html><title>error</title>", {"Content-Type": "text/html"}),
            (403, b"Restricted", {}),
            (404, b'{"message":"File train_data does not exist"}', {}),
            (502, b"Bad Gateway", {}),
        ):
            with (
                self.subTest(response=response),
                patch.object(contests, "api_request_bytes", return_value=response) as api_request,
                patch.object(contests, "request") as site_request,
                patch.object(contests, "request_text") as site_page,
            ):
                result = contests.download_task_file(
                    COOKIES, BEARER, "org", "contest", "7", "train_data"
                )
                self.assertEqual(result, response)
                api_request.assert_called_once()
                site_request.assert_not_called()
                site_page.assert_not_called()

    def test_proxy_uses_file_content_then_older_scoped_api_for_unsupported_route(self) -> None:
        proxy = config.RuntimeConfig("https://proxy.example.test", True)
        success = (200, b"data", {})
        for responses in ([success], [(404, b'{"message":"Cannot GET /task/7/file-content"}', {}), success]):
            with (
                self.subTest(responses=responses),
                patch.object(config, "_runtime", proxy),
                patch.object(contests, "api_request_bytes", side_effect=responses) as api_request,
                patch.object(contests, "request") as site_request,
                patch.object(contests, "request_text") as site_page,
            ):
                self.assertEqual(
                    contests.download_task_file(COOKIES, BEARER, "org", "contest", "7", "train_data"),
                    success,
                )
                self.assertEqual(
                    [item.kwargs["path"] for item in api_request.call_args_list],
                    ["/task/7/file-content", "/organization/org/competition/contest/task/7/file"][:len(responses)],
                )
                site_request.assert_not_called()
                site_page.assert_not_called()

    def test_unsupported_direct_route_cannot_download_unvalidated_public_link(self) -> None:
        response = (405, b"Method Not Allowed", {})
        with (
            patch.object(contests, "api_request_bytes", return_value=response),
            patch.object(contests, "request") as site_request,
            patch.object(contests, "request_text", return_value=(
                200, '<a href="/competitions/org/contest/8/train_data/download">Train data</a>', {}
            )),
        ):
            self.assertEqual(
                contests.download_task_file(COOKIES, BEARER, "org", "contest", "7", "train_data"),
                response,
            )
        site_request.assert_not_called()

    def test_download_returns_api_binary_without_site_fallback(self) -> None:
        with (
            patch.object(
                contests,
                "api_request_bytes",
                return_value=(200, b"a,b\n", {"Content-Type": "text/csv"}),
            ),
            patch.object(contests, "request") as site_request,
        ):
            status, body, _ = contests.download_task_file(
                COOKIES, BEARER, "org", "contest", "7", "train_data"
            )
        self.assertEqual((status, body), (200, b"a,b\n"))
        site_request.assert_not_called()

    @staticmethod
    def _file_response(body, headers, status=200):
        def download(*_args, output, text_only=False):
            response_body = receive(io.BytesIO(body), status, headers, output, text_only=text_only)
            return status, response_body, headers

        return download

    def test_task_file_names_cover_server_name_zip_notebook_and_csv(self) -> None:
        self.assertEqual(
            contests.task_file_name(
                "train_data",
                {"Content-Disposition": "attachment; filename*=UTF-8''training%20set.csv"},
            ),
            "training set.csv",
        )
        self.assertEqual(
            contests.task_file_name(
                "train_data", {"Content-Disposition": 'attachment; filename="../../safe.csv"'}
            ),
            "safe.csv",
        )
        self.assertEqual(contests.task_file_name("train_data", {}, b"PK\x03\x04x"), "train_data.zip")
        notebook = json.dumps({"cells": [], "metadata": {}}).encode()
        self.assertEqual(
            contests.task_file_name("custom_archive", {}, notebook),
            "custom_archive.ipynb",
        )
        self.assertEqual(
            contests.task_file_name("sample_output", {"Content-Type": "text/csv"}),
            "sample_output.csv",
        )
        for filename in ("NUL.csv", "COM¹.zip", "report.txt. ", "report?.csv", "bad\x1bname.csv"):
            with self.subTest(filename=filename):
                self.assertEqual(
                    contests.task_file_name("train_data", {"Content-Disposition": f'attachment; filename="{filename}"'}),
                    "train_data",
                )

    def test_stream_task_file_writes_text_and_binary_bytes_without_files(self) -> None:
        class Stdout:
            def __init__(self) -> None:
                self.buffer = io.BytesIO()

            def isatty(self) -> bool:
                return False

        raw_statement = "\n    Résoudre le problème.\n\n".encode()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("must-not-extract.txt", b"archive contents")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(contests, "task_statement_markdown", return_value=raw_statement),
            patch.object(
                contests, "download_task_file",
                side_effect=self._file_response(archive.getvalue(), {"Content-Type": "application/zip"}),
            ),
        ):
            for category, expected in (("statement", raw_statement), ("train_data", archive.getvalue())):
                with self.subTest(category=category):
                    stdout = Stdout()
                    result = contests.cmd_download_data(
                        COOKIES, BEARER, "org", "contest", "7",
                        categories=[category], output_dir=directory, output_path="-",
                        force=False, stdout=stdout,
                    )
                    self.assertEqual(result, 0)
                    self.assertEqual(stdout.buffer.getvalue(), expected)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_stream_task_file_requires_one_category_and_allows_only_text_on_terminal(self) -> None:
        class Terminal:
            def __init__(self) -> None:
                self.buffer = io.BytesIO()

            def isatty(self) -> bool:
                return True

        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            contests.stream_task_file(
                COOKIES, BEARER, "org", "contest", "7", categories=None
            )
        for content_type, force, expected in (
            ("application/octet-stream", False, 1),
            ("application/octet-stream", True, 0),
            ("text/csv; charset=utf-8", False, 0),
            ("", False, 1),
        ):
            with self.subTest(content_type=content_type, force=force):
                stdout, stderr = Terminal(), io.StringIO()
                body = b"id,value\n1,2\n"
                with (
                    patch.object(
                        contests, "download_task_file",
                        side_effect=self._file_response(body, {"Content-Type": content_type}),
                    ),
                    contextlib.redirect_stderr(stderr),
                ):
                    result = contests.cmd_download_data(
                        COOKIES, BEARER, "org", "contest", "7", categories=["train_data"],
                        output_dir=".", output_path="-", force=force, stdout=stdout,
                    )
                self.assertEqual(result, expected)
                self.assertEqual(stdout.buffer.getvalue(), b"" if expected else body)
                if expected:
                    self.assertIn("interactive terminal", stderr.getvalue())

        terminal = Terminal()
        with patch.object(contests, "task_statement_markdown", return_value=b"plain statement\n"):
            contests.stream_task_file(
                COOKIES, BEARER, "org", "contest", "7",
                categories=["statement"], stdout=terminal,
            )
        self.assertEqual(terminal.buffer.getvalue(), b"plain statement\n")

    def test_stdout_download_http_errors_are_only_written_to_stderr(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(
                contests,
                "stream_task_file",
                side_effect=RuntimeError("Could not download train_data: HTTP 404: missing"),
            ),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = contests.cmd_download_data(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                categories=["train_data"],
                output_dir=".",
                output_path="-",
                force=False,
            )

        self.assertEqual(result, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("HTTP 404", stderr.getvalue())

    def test_download_data_writes_file_and_always_cleans_spinner(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stop = object()
            thread = object()
            with (
                patch.object(
                    contests, "download_task_file",
                    side_effect=self._file_response(
                        b"a,b\n1,2\n", {"Content-Disposition": 'attachment; filename="training.csv"'},
                    ),
                ),
                patch.object(contests, "_start_spinner", return_value=(stop, thread)),
                patch.object(contests, "_stop_spinner") as stop_spinner,
            ):
                result = contests.download_task_data(
                    COOKIES,
                    BEARER,
                    "org",
                    "contest",
                    "7",
                    categories=["train_data"],
                    output_dir=directory,
                )

            target = Path(directory, "training.csv")
            self.assertEqual(target.read_bytes(), b"a,b\n1,2\n")
            self.assertEqual(
                result,
                [{"category": "train_data", "path": str(target), "bytes": 8}],
            )
            stop_spinner.assert_called_once_with(stop, thread)

    def test_download_data_extracts_zip_and_removes_archive(self) -> None:
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("train/data.csv", "value\n1\n")

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    contests, "download_task_file",
                    side_effect=self._file_response(
                        archive.getvalue(), {"Content-Disposition": 'attachment; filename="training.zip"'},
                    ),
                ),
                patch.object(contests, "_start_spinner", return_value=(object(), object())),
                patch.object(contests, "_stop_spinner"),
            ):
                result = contests.download_task_data(
                    COOKIES,
                    BEARER,
                    "org",
                    "contest",
                    "7",
                    categories=["train_data"],
                    output_dir=directory,
                )

            self.assertEqual(Path(directory, "train/data.csv").read_text(), "value\n1\n")
            self.assertFalse(Path(directory, "training.zip").exists())
            self.assertEqual(
                result,
                [{
                    "category": "train_data",
                    "path": str(Path(directory).resolve()),
                    "bytes": len(archive.getvalue()),
                    "extracted": True,
                }],
            )

    def test_possible_zip_bomb_is_kept_and_warned_about(self) -> None:
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
            zipped.writestr("large.csv", b"0" * 2048)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    contests, "download_task_file",
                    side_effect=self._file_response(
                        archive.getvalue(), {"Content-Disposition": 'attachment; filename="training.zip"'},
                    ),
                ),
                patch.object(contests, "ZIP_BOMB_MAX_UNCOMPRESSED_BYTES", 1024),
                patch.object(contests, "_start_spinner", return_value=(object(), object())),
                patch.object(contests, "_stop_spinner"),
            ):
                result = contests.download_task_data(
                    COOKIES,
                    BEARER,
                    "org",
                    "contest",
                    "7",
                    categories=["train_data"],
                    output_dir=directory,
                )

            self.assertTrue(Path(directory, "training.zip").exists())
            self.assertFalse(Path(directory, "large.csv").exists())
            self.assertIn("Possible zip bomb detected", result[0]["warning"])

    def test_truncated_download_keeps_existing_file_and_cleans_stage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "existing.csv")
            target.write_bytes(b"old contents")
            response = _Response(200, b"partial", {"Content-Length": "50"})
            with (
                patch.object(api, "_open_once", return_value=response),
                self.assertRaisesRegex(RuntimeError, "Content-Length mismatch"),
            ):
                contests.download_task_data(
                    COOKIES, BEARER, "org", "contest", "7", categories=["train_data"],
                    output_path=str(target), force=True, show_progress=False,
                )
            self.assertEqual(target.read_bytes(), b"old contents")
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_batch_disambiguates_case_insensitive_names_and_reports_refusals(self) -> None:
        def response(name, body):
            return _Response(200, body, {"Content-Disposition": f'attachment; filename="{name}"'})

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(api, "_open_once", side_effect=[
                response("Report.csv", b"first category"),
                response("report.CSV", b"second category"),
                _Response(403, b"not available"),
            ]),
        ):
            results = contests.download_task_data(
                COOKIES, BEARER, "org", "contest", "7",
                categories=["train_data", "test_data", "sample_output"],
                output_dir=directory, force=True, show_progress=False,
            )
            first, second, refused = results
            first_path, second_path = Path(first["path"]), Path(second["path"])
            self.assertNotEqual(first_path.name.casefold(), second_path.name.casefold())
            self.assertEqual(first_path.read_bytes(), b"first category")
            self.assertEqual(second_path.read_bytes(), b"second category")
            self.assertEqual(set(Path(directory).iterdir()), {first_path, second_path})
            self.assertIsNone(refused["path"])
            self.assertIn("HTTP 403", refused["warning"])

    def test_unsafe_zip_member_keeps_archive_without_publishing_other_members(self) -> None:
        symlink = zipfile.ZipInfo("subdir/link")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        # ZipInfo's constructor normalizes the host separator on Windows.
        backslash = zipfile.ZipInfo("subdir/outside.txt")
        backslash.filename = "subdir\\outside.txt"
        for member in ("../outside.txt", "subdir/CON.txt", backslash, "Safe.csv", "data.zip", symlink):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as directory:
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w") as zipped:
                    zipped.writestr("safe.csv", b"do not publish")
                    zipped.writestr(member, b"unsafe")
                with patch.object(
                    contests, "download_task_file",
                    side_effect=self._file_response(
                        archive.getvalue(), {"Content-Disposition": 'attachment; filename="data.zip"'},
                    ),
                ):
                    result, = contests.download_task_data(
                        COOKIES, BEARER, "org", "contest", "7", categories=["train_data"],
                        output_dir=directory, force=True, show_progress=False,
                    )
                target = Path(result["path"])
                self.assertEqual(target.read_bytes(), archive.getvalue())
                self.assertEqual(list(Path(directory).iterdir()), [target])
                self.assertIn("extraction skipped", result["warning"])

    def test_output_constraints_and_overwrite_protection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "result.csv")
            target.write_bytes(b"old")
            with self.assertRaisesRegex(RuntimeError, "Refusing to overwrite"):
                contests.write_task_file(
                    b"new", {}, "train_data", str(target), directory
                )
            contests.write_task_file(
                b"new", {}, "train_data", str(target), directory, force=True
            )
            self.assertEqual(target.read_bytes(), b"new")

            with self.assertRaisesRegex(ValueError, "Unsafe output filename"):
                contests.download_task_data(
                    COOKIES, BEARER, "org", "contest", "7", categories=["train_data"],
                    output_path=str(Path(directory, "subdir", "LPT².csv")), show_progress=False,
                )
            self.assertFalse(Path(directory, "subdir").exists())

            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                contests.download_task_data(
                    COOKIES,
                    BEARER,
                    "org",
                    "contest",
                    "7",
                    categories=["train_data", "test_data"],
                    output_path=str(target),
                )


class CommandExitTests(unittest.TestCase):
    def test_download_list_discovers_categories_without_writing(self) -> None:
        output = io.StringIO()
        with (
            patch.object(
                contests,
                "load_task_file_categories",
                return_value=["statement", "Custom-Data"],
            ) as discover,
            patch.object(
                contests,
                "download_task_data",
                side_effect=AssertionError("download"),
            ),
            patch.object(
                contests,
                "write_task_file",
                side_effect=AssertionError("write"),
            ),
            contextlib.redirect_stdout(output),
        ):
            result = contests.cmd_download_data(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                categories=None,
                output_dir=".",
                output_path=None,
                force=False,
                list_only=True,
            )

        self.assertEqual(result, 0)
        discover.assert_called_once_with(COOKIES, BEARER, "org", "contest", "7")
        self.assertEqual(
            output.getvalue().splitlines(),
            ["statement\tStatement", "Custom-Data\tCustom-Data"],
        )

    def test_contest_and_task_commands_cache_successful_lists(self) -> None:
        competition = {"organizationSlug": "org", "competitionSlug": "contest", "title": "Contest"}
        task = {"id": "7", "title": "Task"}
        with (
            patch.object(contests, "load_competitions", return_value=[competition]),
            patch.object(contests, "update_cache") as cache,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(contests.cmd_contests(COOKIES, BEARER, 1, 20, True), 0)
        cache.assert_called_once_with("contests", "featured", [competition])

        output = io.StringIO()
        with (
            patch.object(contests, "load_tasks", return_value=[task]),
            patch.object(contests, "update_cache") as cache,
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(contests.cmd_tasks(COOKIES, BEARER, "org", "contest"), 0)
        cache.assert_called_once_with("tasks", "org/contest", [task])
        self.assertEqual(output.getvalue().strip(), "[1] Task")

    def test_task_and_download_commands_return_one_on_domain_errors(self) -> None:
        output = io.StringIO()
        with (
            patch.object(contests, "load_task_view", side_effect=RuntimeError("missing")),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(
                contests.cmd_task(COOKIES, BEARER, "org", "contest", "7"), 1
            )
        self.assertEqual(output.getvalue().strip(), "Error: missing")

        output = io.StringIO()
        with (
            patch.object(
                contests,
                "download_task_data",
                side_effect=RuntimeError("download failed"),
            ),
            contextlib.redirect_stdout(output),
        ):
            result = contests.cmd_download_data(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                categories=["train_data"],
                output_dir=".",
                output_path=None,
                force=False,
            )
        self.assertEqual(result, 1)
        self.assertEqual(output.getvalue().strip(), "Error: download failed")

    def test_download_command_prints_written_results(self) -> None:
        output = io.StringIO()
        with (
            patch.object(
                contests,
                "download_task_data",
                return_value=[{"category": "train_data", "path": "data.csv", "bytes": 12}],
            ),
            contextlib.redirect_stdout(output),
        ):
            result = contests.cmd_download_data(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                categories=["train_data"],
                output_dir=".",
                output_path=None,
                force=False,
            )
        self.assertEqual(result, 0)
        self.assertEqual(
            output.getvalue().strip(),
            "Downloaded train_data -> data.csv (12 bytes)",
        )

    def test_download_command_prints_zip_bomb_warning(self) -> None:
        output = io.StringIO()
        with (
            patch.object(
                contests,
                "download_task_data",
                return_value=[{
                    "category": "train_data",
                    "path": "data.zip",
                    "bytes": 12,
                    "warning": "Possible zip bomb detected; archive kept",
                }],
            ),
            contextlib.redirect_stdout(output),
        ):
            result = contests.cmd_download_data(
                COOKIES,
                BEARER,
                "org",
                "contest",
                "7",
                categories=["train_data"],
                output_dir=".",
                output_path=None,
                force=False,
            )
        self.assertEqual(result, 0)
        self.assertIn("Warning: Possible zip bomb detected", output.getvalue())


if __name__ == "__main__":
    unittest.main()
