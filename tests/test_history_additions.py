from __future__ import annotations

import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nitro_ai_judge_cli.manager.store import ManagerStore

try:
    from nitro_ai_judge_cli.manager.app import operations
    from nitro_ai_judge_cli.play_protocol import WireError
except ImportError:  # pragma: no cover - host-only installs omit aiohttp
    operations = WireError = None


class ManagerStoreOperationsTests(unittest.TestCase):
    def test_operations_orders_by_creation_and_clamps_lower_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ManagerStore(f"{directory}/manager.db")
            try:
                with patch(
                    "nitro_ai_judge_cli.manager.store.time.time",
                    side_effect=(10, 20, 30, 40),
                ):
                    store.create_operation("alpha", "org/contest", "pull", {})
                    store.create_operation("bravo", "org/contest", "play", {})
                    store.create_operation("charlie", "org/contest", "start", {})
                    store.event("alpha", "pulling", "Updated last")

                self.assertEqual(
                    [item["id"] for item in store.operations(limit=2)],
                    ["charlie", "bravo"],
                )
                self.assertEqual(
                    [item["id"] for item in store.operations(limit=0)], ["charlie"]
                )
            finally:
                store.close()

    def test_operations_breaks_creation_time_ties_by_descending_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ManagerStore(f"{directory}/manager.db")
            try:
                with patch("nitro_ai_judge_cli.manager.store.time.time", return_value=10):
                    for operation_id in ("charlie", "alpha", "bravo"):
                        store.create_operation(operation_id, "org/contest", "pull", {})

                self.assertEqual(
                    [item["id"] for item in store.operations()],
                    ["charlie", "bravo", "alpha"],
                )
            finally:
                store.close()

    def test_operations_uses_first_running_event_not_terminal_or_lowest_clock_time(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ManagerStore(f"{directory}/manager.db")
            try:
                with patch(
                    "nitro_ai_judge_cli.manager.store.time.time",
                    side_effect=(10, 20, 15, 25, 30, 35, 40, 45, 50, 49, 48, 55, 60),
                ):
                    store.create_operation("finished", "org/contest", "pull", {})
                    store.event("finished", "validating", "First running event")
                    store.event("finished", "pulling", "Clock moved back")
                    store.fail("finished", {"stage": "pulling", "message": "Pull failed"})
                    store.create_operation("never-ran", "org/contest", "play", {})
                    store.fail("never-ran", {"stage": "validating", "message": "Could not start"})
                    store.create_operation("active", "org/contest", "pull", {})
                    store.event("active", "pulling", "Pulling")
                    store.create_operation("clock-skew", "org/contest", "pull", {})
                    store.event("clock-skew", "validating", "Clock moved back again")
                    store.finish("clock-skew", {})
                    store.create_operation("queued", "org/contest", "pull", {})
                    values = {item["id"]: item for item in store.operations()}

                self.assertEqual(
                    {key: (item["started_at"], item["finished_at"], item["duration"])
                     for key, item in values.items()},
                    {
                        "finished": (20, 25, 5),
                        "never-ran": (None, 35, 0),
                        "active": (45, None, 15),
                        "clock-skew": (49, 48, 0),
                        "queued": (None, None, 0),
                    },
                )
            finally:
                store.close()

    def test_operations_clamps_upper_limit_to_two_hundred(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ManagerStore(f"{directory}/manager.db")
            try:
                for number in range(201):
                    store.create_operation(
                        f"operation-{number:03d}", "org/contest", "pull", {}
                    )

                values = store.operations(limit=999)
                self.assertEqual(len(values), 200)
                self.assertNotIn("operation-000", [item["id"] for item in values])
            finally:
                store.close()


@unittest.skipIf(operations is None, "aiohttp manager extra is not installed")
class OperationsHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ManagerStore(f"{directory.name}/manager.db")
        self.addCleanup(self.store.close)

    async def history(self, **query: str) -> dict:
        response = await operations(SimpleNamespace(query=query, app={"store": self.store}))
        return json.loads(response.text)

    async def test_summary_excludes_private_payloads_and_includes_nullable_times(self) -> None:
        with patch("nitro_ai_judge_cli.manager.store.time.time", side_effect=(10, 20)):
            self.store.create_operation("operation-1", "org/contest", "pull", {"token": "saved-secret"})
            self.store.finish("operation-1", {"access_token": "result-secret"})

        self.assertEqual(
            await self.history(limit="1"),
            {
                "operations": [
                    {
                        "id": "operation-1",
                        "competition": "org/contest",
                        "action": "pull",
                        "status": "complete",
                        "stage": "complete",
                        "message": "Operation complete",
                        "created_at": 10,
                        "updated_at": 20,
                        "started_at": None,
                        "finished_at": 20,
                        "duration": 0,
                    }
                ],
                "next_offset": None,
            },
        )

    async def test_summary_bounds_and_redacts_messages_and_failure(self) -> None:
        self.store.create_operation("operation", "org/contest", "pull", {})
        self.store.fail(
            "operation",
            {
                "type": "secret=private-type " + "t" * 200,
                "message": "Authorization: Bearer private-message\n" + "m" * 3000,
                "logs": ["private log"],
            },
        )

        item, = (await self.history())["operations"]
        self.assertNotIn("error", item)
        failure = item["failure"]
        self.assertTrue(failure["type"].startswith("secret=[redacted] "))
        self.assertNotIn("private-type", failure["type"])
        self.assertLessEqual(len(failure["type"]), 128)
        self.assertEqual(failure["message"], item["message"])
        self.assertTrue(item["message"].startswith("Authorization: [redacted]\n"))
        self.assertNotIn("private-message", item["message"])
        self.assertLessEqual(len(item["message"]), 2048)

    async def test_full_size_page_reports_more_only_when_an_extra_row_exists(self) -> None:
        with patch("nitro_ai_judge_cli.manager.store.time.time", return_value=10):
            for number in range(201):
                self.store.create_operation(f"operation-{number:03d}", "org/contest", "pull", {})

        first = await self.history(limit="200")
        self.assertEqual(
            [item["id"] for item in first["operations"]],
            [f"operation-{number:03d}" for number in range(200, 0, -1)],
        )
        self.assertEqual(first["next_offset"], 200)
        last = await self.history(limit="1", offset=str(first["next_offset"]))
        self.assertEqual([item["id"] for item in last["operations"]], ["operation-000"])
        self.assertIsNone(last["next_offset"])
        self.assertEqual(await self.history(offset="100000"), {"operations": [], "next_offset": None})

    async def test_next_offset_stops_at_maximum_even_if_more_rows_exist(self) -> None:
        with patch("nitro_ai_judge_cli.manager.store.time.time", return_value=10):
            for operation_id in ("alpha", "bravo", "charlie"):
                self.store.create_operation(operation_id, "org/contest", "pull", {})

        with patch("nitro_ai_judge_cli.manager.app.HISTORY_MAX_OFFSET", 1):
            first = await self.history(limit="1")
            self.assertEqual(first["next_offset"], 1)
            last = await self.history(limit="1", offset="1")

        self.assertEqual([item["id"] for item in last["operations"]], ["bravo"])
        self.assertIsNone(last["next_offset"])

    async def test_malformed_or_out_of_range_pagination_is_rejected(self) -> None:
        for name, values in (
            ("limit", ("not-a-number", "", "0", "-1", "201")),
            ("offset", ("not-a-number", "", "-1", "100001")),
        ):
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaises(WireError) as raised:
                        await self.history(**{name: value})
                    self.assertEqual(raised.exception.status, 400)
