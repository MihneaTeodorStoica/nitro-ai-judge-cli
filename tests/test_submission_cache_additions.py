from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nitro_ai_judge_cli import state, submissions  # noqa: E402


TASK = "org/comp/task"


class SubmissionCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        state.configure_state_dir(temporary.name)
        self.addCleanup(state.configure_state_dir, None)

    def test_cached_items_include_mode_and_query_key_identifies_filters(self) -> None:
        record = {"id": "one", "username": "me"}
        with patch.object(submissions, "load_submissions", return_value=([record], 2)):
            result = submissions.cmd_submissions(
                ("cookie", "session"), "token", "org", "comp", "task",
                username="me", author="me", page=2, page_size=25, mode="partial",
            )
        self.assertEqual(result, 0)
        self.assertEqual(state.load_context()["cache"]["submissions"], {
            TASK + "?author=me&page=2&page_size=25&mode=partial": [{**record, "_mode": "partial"}],
        })
        self.assertIsNone(submissions.cached_submission_snapshot(TASK, "me"))

    def test_narrow_and_bounded_queries_do_not_replace_canonical_task_cache(self) -> None:
        current = {"id": "owned", "username": "me", "_mode": "complete"}
        submissions.cache_submission_query(
            TASK, [current], username="me", author="me", page=None, page_size=50, mode="both",
        )
        for author, page, mode, complete in (
            ("other", None, "both", True),
            ("me", 1, "both", True),
            ("me", None, "partial", True),
            ("me", None, "both", False),
        ):
            with self.subTest(author=author, page=page, mode=mode, complete=complete):
                submissions.cache_submission_query(
                    TASK, [{"id": "query-result", "username": author}],
                    username="me", author=author, page=page, page_size=5, mode=mode, complete=complete,
                )
                self.assertEqual(submissions.cached_owned_submissions(TASK, "me"), [current])
        self.assertIsNone(submissions.cached_submission_snapshot(TASK, "other"))

    def test_full_both_mode_only_promotes_current_users_rows(self) -> None:
        partial = {"id": "same-id", "username": "me", "_mode": "partial", "partialTaskScore": 15}
        complete = {**partial, "_mode": "complete", "completeTaskScore": 92}
        foreign = {"id": "others", "username": "other", "_mode": "partial"}
        with patch.object(
            submissions, "load_submissions", side_effect=[([partial, foreign], 2), ([complete], 2)],
        ) as load:
            result = submissions.cmd_submissions(
                ("cookie", "session"), "token", "org", "comp", "task",
                username="me", author="me", page=None, page_size=50, mode="both",
            )
        self.assertEqual(result, 0)
        self.assertEqual([call.kwargs["mode"] for call in load.call_args_list], ["partial", "complete"])
        expected = [{**partial, "_mode": "partial"}, {**complete, "_mode": "complete"}]
        self.assertEqual(submissions.cached_submission_snapshot(TASK, None), ("me", expected))
        self.assertEqual(submissions.cached_owned_submissions(TASK, "me"), expected)
        self.assertEqual(submissions.cached_owned_submissions(TASK, "other"), [])
        self.assertEqual(
            state.cached_items("submissions", TASK + "?author=me&page=all&page_size=50&mode=both"),
            [expected[0], {**foreign, "_mode": "partial"}, expected[1]],
        )

    def test_empty_snapshot_belongs_only_to_its_owner_and_clears_with_cache(self) -> None:
        submissions.cache_submission_query(
            TASK, [], username="me", author="me", page=None, page_size=50, mode="both",
        )
        self.assertEqual(submissions.cached_submission_snapshot(TASK, "me"), ("me", []))
        self.assertIsNone(submissions.cached_submission_snapshot(TASK, "other"))
        state.clear_context()
        self.assertEqual(submissions.cached_submission_snapshot(TASK, None), ("me", []))
        state.clear_cache("submissions")
        self.assertIsNone(submissions.cached_submission_snapshot(TASK, "me"))

    def test_legacy_modes_and_ambiguous_stale_owner(self) -> None:
        rows = [
            {"id": "one", "author": {"username": "me"}, "completeTaskScore": 90},
            {"id": "two", "author": "me", "completeTaskScore": 50, "partialTaskScore": 20},
            {"id": "three", "username": "me", "_mode": "complete", "completeTaskScore": 82, "partialTaskScore": 40},
        ]
        state.update_cache("submissions", TASK, rows)
        owner, cached = submissions.cached_submission_snapshot(TASK, None)
        self.assertEqual(owner, "me")
        self.assertEqual([item["_mode"] for item in cached], ["complete", "partial", "complete"])
        state.update_cache("submissions", TASK, [*rows, {"id": "unscoped"}])
        self.assertIsNone(submissions.cached_submission_snapshot(TASK, None))

    def test_final_success_updates_owned_copies_and_retains_other_finals(self) -> None:
        chosen = {"id": "submission-one", "username": "me", "isFinal": False}
        other = {"id": "submission-two", "username": "me", "_mode": "complete", "isFinal": True}
        rows = [{**chosen, "_mode": "partial"}, {**chosen, "_mode": "complete"}, other]
        submissions.cache_submission_query(
            TASK, rows, username="me", author="me", page=None, page_size=50, mode="both",
        )
        ambiguous = TASK + "?author=&page=2&page_size=5&mode=partial"
        state.update_cache("submissions", ambiguous, [{"id": "submission-one", "isFinal": False}])
        state.set_contest({"org": "org", "comp": "comp"})
        state.set_task("task")
        state.set_submission({**chosen, "_mode": "complete"})

        with patch.object(submissions, "set_submission_final"):
            result = submissions.cmd_set_final(
                ("", ""), "token", "submission-one", True,
                org="org", comp="comp", task_id="task", username="me",
            )
        self.assertEqual(result, 0)
        context = state.load_context()
        self.assertTrue(context["submission"]["isFinal"])
        bucket = context["cache"]["submissions"]
        self.assertNotIn(ambiguous, bucket)
        expected = [{**rows[0], "isFinal": True}, {**rows[1], "isFinal": True}, other]
        self.assertEqual(bucket[TASK], expected)
        self.assertEqual(bucket[TASK + "?author=me&page=all&page_size=50&mode=both"], expected)

        with patch.object(submissions, "set_submission_final", side_effect=RuntimeError("refused")):
            result = submissions.cmd_set_final(
                ("", ""), "token", "submission-one", False,
                org="org", comp="comp", task_id="task", username="me",
            )
        self.assertEqual(result, 1)
        self.assertEqual(state.load_context(), context)


if __name__ == "__main__":
    unittest.main()
