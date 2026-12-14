"""Regression tests for task-file category and filename safety."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nitro_ai_judge_cli import config, contests  # noqa: E402


COOKIES = ("clearance", "session")
BEARER = "access-token"


class TaskFileCategoryAdditionTests(unittest.TestCase):
    def setUp(self) -> None:
        runtime = patch.object(
            config, "_runtime", config.RuntimeConfig(config.DEFAULT_API_BASE_URL, False)
        )
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_advertised_opaque_category_round_trips_alongside_exact_statement(self) -> None:
        statement = " \nAção  \r\n\n"
        scope = "/organization/org/competition/contest/task/7"
        with (
            patch.object(contests, "load_context", return_value={}),
            patch.object(contests, "update_cache") as cache,
            patch.object(contests, "api_request_text", side_effect=[
                (200, json.dumps(["Custom-Data", "train_data", "ground_truth",
                                  "Pre-Judging-Script", "data/file", "Custom-Data"]), {}),
                (200, json.dumps({"id": 7, "statement": statement, "title": "Task"}), {}),
                (200, json.dumps({"id": 7, "statement": statement}), {}),
            ]) as discover,
            patch.object(contests, "request_text") as site,
            patch.object(contests, "api_request_bytes", return_value=(200, b"data", {})) as request,
        ):
            status, body, _ = contests.download_task_file(
                COOKIES, BEARER, "org", "contest", "7", "Custom-Data"
            )
            self.assertEqual(
                contests.task_statement_markdown(COOKIES, BEARER, "org", "contest", "7"),
                statement.encode("utf-8"),
            )

        self.assertEqual((status, body), (200, b"data"))
        cache.assert_called_once_with(
            "task_files", "org/contest/7",
            [{"key": "statement"}, {"key": "Custom-Data"}, {"key": "train_data"}],
        )
        self.assertEqual(discover.call_args_list, [
            call(path=f"{scope}/contestantFiles", bearer=BEARER),
            call(path=scope, bearer=BEARER),
            call(path=scope, bearer=BEARER),
        ])
        site.assert_not_called()
        request.assert_called_once_with(
            path=f"{scope}/file", bearer=BEARER,
            params={"file_category": "Custom-Data"}, timeout=180,
        )

    def test_another_tasks_cache_and_wrong_casing_do_not_authorize_opaque_file(self) -> None:
        context = {"cache": {"task_files": {"org/contest/9": [{"key": "Custom-Data"}]}}}
        with (
            patch.object(contests, "load_context", return_value=context),
            patch.object(contests, "load_task_file_categories", return_value=["custom-data"]) as listing,
            patch.object(contests, "api_request_bytes") as request,
        ):
            with self.assertRaisesRegex(ValueError, "not available for this task"):
                contests.download_task_file(COOKIES, BEARER, "org", "contest", "7", "Custom-Data")
        listing.assert_called_once_with(COOKIES, BEARER, "org", "contest", "7")
        request.assert_not_called()

    def test_catalogue_never_uses_legacy_page_after_denial_failure_or_bad_shape(self) -> None:
        responses = [
            (403, "Restricted", {}),
            (404, '{"message":"Task does not exist"}', {}),
            (503, "Unavailable", {}),
            (200, '{"files":["train_data"]}', {}),
            (200, '["train_data", 1]', {}),
        ]
        for response in responses:
            with (
                self.subTest(response=response),
                patch.object(contests, "api_request_text", return_value=response),
                patch.object(contests, "request_text") as site,
                patch.object(contests, "update_cache") as cache,
                patch.object(contests, "mutate_context") as mutate,
            ):
                with self.assertRaises(RuntimeError):
                    contests.load_task_file_categories(COOKIES, BEARER, "org", "contest", "7")
                site.assert_not_called()
                cache.assert_not_called()
                if response[0] == 403:
                    context = {"cache": {"task_files": {
                        "org/contest/7": [{"key": "train_data"}],
                        "org/contest/9": [{"key": "sample_output"}],
                    }}}
                    mutate.call_args.args[0](context)
                    self.assertEqual(
                        context["cache"]["task_files"], {"org/contest/9": [{"key": "sample_output"}]}
                    )
                else:
                    mutate.assert_not_called()

    def test_test_data_from_catalogue_respects_scoped_competition_timing(self) -> None:
        for end, expected in ((2_000, ["train_data"]), (1_000, ["test_data", "train_data"])):
            context = {"contest": {"organizationSlug": "org", "competitionSlug": "contest",
                                   "competitionEnd": end}}
            with (
                self.subTest(end=end),
                patch.object(contests, "load_context", return_value=context),
                patch.object(contests.time, "time", return_value=1),
                patch.object(contests, "update_cache"),
                patch.object(contests, "api_request_text", side_effect=[
                    (200, '["test_data","train_data"]', {}),
                    (200, '{"id":7,"publishTestDataDuringCompetition":false}', {}),
                ]),
            ):
                self.assertEqual(
                    contests.load_task_file_categories(COOKIES, BEARER, "org", "contest", "7"),
                    expected,
                )

    def test_legacy_catalogue_uses_exact_links_only_after_unsupported_route(self) -> None:
        with (
            patch.object(contests, "api_request_text", side_effect=[
                (404, '{"message":"Cannot GET /organization/org/competition/contest/task/7/contestantFiles"}', {}),
                (200, '{"id":7,"statement":"Description"}', {}),
            ]),
            patch.object(contests, "request_text", return_value=(200,
                'Test Data'
                '<a href="/competitions/org/contest/7/Custom-Data/download">Data</a>'
                '<a href="/competitions/org/contest/8/train_data/download">Training</a>',
                {},
            )) as site,
            patch.object(contests, "update_cache"),
        ):
            self.assertEqual(
                contests.load_task_file_categories(COOKIES, BEARER, "org", "contest", "7"),
                ["statement", "Custom-Data"],
            )
        site.assert_called_once_with(
            path="/competitions/org/contest/7/view", cookies=COOKIES, timeout=30
        )

    def test_malicious_categories_are_rejected_before_requests(self) -> None:
        malicious = (
            "../secrets", "data/file", "data\\file", "data:file", "..", "data\x00",
            "GROUND-TRUTH", "pre_judging_script", "Pre-Judge", "train_data\n",
        )
        with (
            patch.object(contests, "api_request_bytes") as request,
            patch.object(contests, "api_request_text") as discover,
        ):
            for category in malicious:
                with self.subTest(category=category):
                    with self.assertRaises(ValueError):
                        contests.download_task_file(
                            COOKIES, BEARER, "org", "contest", "7", category
                        )
        request.assert_not_called()
        discover.assert_not_called()

    def test_link_parser_only_accepts_downloads_for_the_same_task(self) -> None:
        parser = contests.TaskFileLinkParser("org", "contest", "7")
        parser.feed(
            '<a href="https://judge.nitro-ai.org/competitions/org/contest/7/Custom-Data/download">same</a>'
            '<a href="/competitions/org/contest/8/other-data/download">other task</a>'
            '<a href="/competitions/other/contest/7/third-data/download">other org</a>'
            '<a href="/competitions/org/other/7/third-data/download">other contest</a>'
            '<a href="/competitions/org//contest/7/train_data/download">ambiguous scope</a>'
            '<a href="https://unrelated.test/competitions/org/contest/7/train_data/download">foreign</a>'
            '<a href="/competitions/org/contest/7/ground_truth/download">private</a>'
            '<a href="/competitions/org/contest/7/data%2Ffile/download">encoded slash</a>'
        )

        self.assertEqual(
            parser.links,
            {"Custom-Data": "https://judge.nitro-ai.org/competitions/org/contest/7/Custom-Data/download"},
        )

    def test_content_disposition_filename_strips_both_separators_and_rejects_colons(self) -> None:
        self.assertEqual(
            contests.filename_from_content_disposition(
                'attachment; filename="../nested\\report.txt"'
            ),
            "report.txt",
        )
        self.assertIsNone(
            contests.filename_from_content_disposition(
                'attachment; filename="report:secret.txt"'
            )
        )
