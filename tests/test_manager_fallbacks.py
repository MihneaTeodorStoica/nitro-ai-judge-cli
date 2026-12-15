from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

try:
    from nitro_ai_judge_cli.manager.backend import (
        DockerBackend,
        FALLBACK_IMAGES,
        V3_0_2_FALLBACK_IMAGES,
        V3_0_3_FALLBACK_IMAGES,
        V3_2_0_FALLBACK_IMAGES,
        V3_2_1_FALLBACK_IMAGES,
    )
    from nitro_ai_judge_cli.play_protocol import WireError
except ModuleNotFoundError:
    DockerBackend = None
    FALLBACK_IMAGES = ()
    V3_0_2_FALLBACK_IMAGES = ()
    V3_0_3_FALLBACK_IMAGES = ()
    V3_2_0_FALLBACK_IMAGES = ()
    V3_2_1_FALLBACK_IMAGES = ()
    WireError = Exception


PREVIOUS_FALLBACK_PAIRS = (
    V3_0_2_FALLBACK_IMAGES,
    V3_0_3_FALLBACK_IMAGES,
    V3_2_0_FALLBACK_IMAGES,
    V3_2_1_FALLBACK_IMAGES,
)


@unittest.skipIf(DockerBackend is None, "aiohttp manager extra is not installed")
class SharedFallbackImageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.backend = DockerBackend(self.tempdir.name, "manager:test")

    async def asyncTearDown(self) -> None:
        self.tempdir.cleanup()

    def saved_backend(self, suffix: str, images: tuple[str, str]) -> DockerBackend:
        backend = DockerBackend(f"{self.tempdir.name}/{suffix}", "manager:test")
        backend._atomic_compose(
            backend.compose_path("org", "contest"),
            backend._compose(
                "org",
                "contest",
                gpu=None,
                pull_policy="never",
                images=images,
            ),
        )
        return backend

    async def test_pulls_official_names_first_and_legacy_only_if_absent(self) -> None:
        official = (
            "nitroai/org_contest_notebook:latest",
            "nitroai/org_contest_judge-proxy:latest",
        )
        legacy = (
            "nitroai/org-contest-notebook:latest",
            "nitroai/org-contest-judge-proxy:latest",
        )
        for published, expected in (
            (official, official),
            (legacy, (official[0], legacy[0], official[1], legacy[1])),
            ((official[0], legacy[1]), (official[0], official[1], legacy[1])),
            ((legacy[0], official[1]), (official[0], legacy[0], official[1])),
        ):
            with self.subTest(published=published):
                async def pull_image(image: str, *_args) -> None:
                    if image not in published:
                        raise WireError("operation_failed", "manifest unknown")

                self.backend._pull_image = AsyncMock(side_effect=pull_image)
                resolved = await self.backend._pull("org", "contest", "always", AsyncMock())
                self.assertEqual(resolved, published)
                self.assertEqual(
                    tuple(call.args[0] for call in self.backend._pull_image.await_args_list),
                    expected,
                )

    async def test_unavailable_images_try_both_names_then_shared_fallback(self) -> None:
        for message in (
            "Error response from daemon: denied: requested access to the resource is denied",
            "pull access denied: repository does not exist or may require 'docker login'",
            "pull access denied",
            "Error: initializing source docker://nitroai/raise_raise-cup-1_notebook:latest: "
            "reading manifest latest in docker.io/nitroai/raise_raise-cup-1_notebook: "
            "requested access to the resource is denied",
            "manifest for nitroai/raise_raise-cup-1_notebook:latest not found",
            'failed to resolve reference "docker.io/nitroai/raise_raise-cup-1_notebook:latest": '
            "docker.io/nitroai/raise_raise-cup-1_notebook:latest: not found",
            "Error response from daemon: not found",
            "reading manifest latest in docker.io/nitroai/raise-raise-cup-429-notebook: denied",
            "Error response from daemon: denied",
            "NAME_UNKNOWN",
        ):
            with self.subTest(message=message):
                async def pull_image(image: str, *_args) -> None:
                    if image not in FALLBACK_IMAGES:
                        raise WireError("operation_failed", message)

                self.backend._pull_image = AsyncMock(side_effect=pull_image)
                resolved = await self.backend._pull("raise", "raise-cup-1", "always", AsyncMock())
                self.assertEqual(resolved, FALLBACK_IMAGES)
                self.assertEqual(
                    [call.args[0] for call in self.backend._pull_image.await_args_list],
                    [
                        "nitroai/raise_raise-cup-1_notebook:latest",
                        "nitroai/raise-raise-cup-1-notebook:latest",
                        FALLBACK_IMAGES[0],
                        "nitroai/raise_raise-cup-1_judge-proxy:latest",
                        "nitroai/raise-raise-cup-1-judge-proxy:latest",
                        FALLBACK_IMAGES[1],
                    ],
                )

    async def test_fallback_error_is_reported_without_trying_another_image(self) -> None:
        primary, legacy = self.backend.competition_image_pairs("org", "contest")
        denied = WireError("operation_failed", "pull access denied")
        failure = WireError("operation_failed", "manifest unknown", logs=("GHCR failure",))
        self.backend._pull_image = AsyncMock(side_effect=(None, denied, denied, failure))

        with self.assertRaises(WireError) as raised:
            await self.backend._pull("org", "contest", "always", AsyncMock())

        self.assertIs(raised.exception, failure)
        self.assertEqual(
            [call.args[0] for call in self.backend._pull_image.await_args_list],
            [primary[0], primary[1], legacy[1], FALLBACK_IMAGES[1]],
        )

    async def test_authentication_network_and_rate_limits_stop_image_selection(self) -> None:
        for message in (
            "manifest unknown: unauthorized",
            "pull access denied: authentication required",
            "pull access denied: please run docker login",
            "pull access denied: unauthorized: incorrect username or password",
            "denied: requested access to the resource is denied: 403 Forbidden",
            "pull access denied: toomanyrequests: You have reached your pull rate limit",
            "pull access denied: 429 Too Many Requests",
            "Get https://registry-1.docker.io: dial tcp: i/o timeout",
            "pull access denied: Get https://registry-1.docker.io: connection refused",
            "error getting credentials: executable file not found in $PATH",
        ):
            with self.subTest(message=message):
                self.backend._pull_image = AsyncMock(
                    side_effect=WireError("operation_failed", message)
                )
                with self.assertRaises(WireError) as raised:
                    await self.backend._pull("org", "contest", "always", AsyncMock())
                self.assertEqual(raised.exception.message, message)
                self.backend._pull_image.assert_awaited_once()
                self.assertEqual(
                    self.backend._pull_image.await_args.args[0],
                    "nitroai/org_contest_notebook:latest",
                )

    async def test_cache_only_uses_legacy_tags_without_downloading_a_missing_service(self) -> None:
        _, legacy = self.backend.competition_image_pairs("org", "contest")
        cached = set(legacy)
        self.backend._image_present = AsyncMock(side_effect=lambda image: image in cached)
        self.backend._pull_image = AsyncMock()

        self.assertEqual(
            await self.backend._pull("org", "contest", "never", AsyncMock()), legacy
        )
        cached.remove(legacy[1])
        with self.assertRaises(WireError) as raised:
            await self.backend._pull("org", "contest", "never", AsyncMock())
        self.assertEqual(raised.exception.status, 409)
        self.backend._pull_image.assert_not_awaited()

    async def test_competitions_share_pinned_fallback_references(self) -> None:
        cached = {image for pair in PREVIOUS_FALLBACK_PAIRS for image in pair}
        primary_attempts: list[str] = []

        async def pull_image(image: str, *_args) -> None:
            if image not in FALLBACK_IMAGES:
                primary_attempts.append(image)
                raise WireError(
                    "operation_failed",
                    "manifest unknown",
                    stage="pulling",
                )
            cached.add(image)

        self.backend._image_present = AsyncMock(
            side_effect=lambda image: image in cached
        )
        self.backend._pull_image = AsyncMock(side_effect=pull_image)
        self.backend.run = AsyncMock(return_value=(0, "", ""))

        first_resolved = await self.backend._pull(
            "org", "first", "missing", AsyncMock()
        )
        self.backend._atomic_compose(
            self.backend.compose_path("org", "first"),
            self.backend._compose(
                "org",
                "first",
                gpu=None,
                pull_policy="never",
                images=first_resolved,
            ),
        )

        first = await self.backend.images("org", "first")
        second = await self.backend.images("org", "second")
        first_images = (first["notebook"]["name"], first["proxy"]["name"])
        second_images = (second["notebook"]["name"], second["proxy"]["name"])

        self.assertEqual(first_images, FALLBACK_IMAGES)
        self.assertEqual(second_images, self.backend.image_names("org", "second"))
        self.assertEqual(second["notebook"]["state"], "missing")
        self.assertEqual(second["proxy"]["state"], "missing")

        second_resolved = await self.backend._pull(
            "org", "second", "missing", AsyncMock()
        )
        self.assertEqual(
            first_resolved,
            FALLBACK_IMAGES,
        )
        self.assertEqual(second_resolved, FALLBACK_IMAGES)
        expected = []
        for competition in ("first", "second"):
            official, legacy = self.backend.competition_image_pairs("org", competition)
            expected.extend((official[0], legacy[0], official[1], legacy[1]))
        self.assertEqual(primary_attempts, expected)
        self.assertFalse(
            any(
                call.args[0][:2] == ["docker", "tag"]
                for call in self.backend.run.await_args_list
            )
        )

    async def test_pull_persists_fallback_choice_without_creating_an_environment(self) -> None:
        self.backend._pull = AsyncMock(return_value=FALLBACK_IMAGES)
        self.backend._image_present = AsyncMock(
            side_effect=lambda image: image in FALLBACK_IMAGES
        )
        self.backend.run = AsyncMock(return_value=(1, "", ""))

        result = await self.backend.perform(
            "org", "contest", "pull", {"pull": "missing"}, AsyncMock()
        )
        reloaded = DockerBackend(self.tempdir.name, "manager:test")
        reloaded._image_present = AsyncMock(
            side_effect=lambda image: image in FALLBACK_IMAGES
        )
        reloaded.run = AsyncMock(return_value=(1, "", ""))
        later = await reloaded.inspect_competition("org", "contest")
        untouched = await reloaded.inspect_competition("org", "other")

        self.assertEqual(result["image_state"], "ready")
        self.assertEqual(later["image_state"], "ready")
        self.assertEqual(untouched["image_state"], "missing")
        self.assertEqual(
            tuple(later["images"][role]["name"] for role in ("notebook", "proxy")),
            FALLBACK_IMAGES,
        )
        with self.assertRaises(WireError) as missing_environment:
            await reloaded.perform(
                "org", "contest", "start", {}, AsyncMock()
            )
        self.assertEqual(missing_environment.exception.type, "not_found")

    async def test_saved_v3_aliases_resolve_to_pinned_fallbacks(self) -> None:
        legacy = (
            "naij-fallback/org-contest-notebook:latest",
            "naij-fallback/org-contest-judge-proxy:latest",
        )
        self.backend._atomic_compose(
            self.backend.compose_path("org", "contest"),
            self.backend._compose(
                "org", "contest", gpu=None, pull_policy="never", images=legacy
            ),
        )
        self.backend._image_present = AsyncMock(
            side_effect=lambda image: image in FALLBACK_IMAGES
        )

        images = await self.backend.images("org", "contest")

        self.assertEqual(self.backend._saved_images("org", "contest"), legacy)
        self.assertEqual(
            tuple(images[role]["name"] for role in ("notebook", "proxy")),
            FALLBACK_IMAGES,
        )
        self.assertTrue(all(images[role]["fallback"] for role in images))

    async def test_valid_saved_fallback_pair_remains_selected_when_contest_images_are_cached(self) -> None:
        for index, saved in enumerate((FALLBACK_IMAGES, *PREVIOUS_FALLBACK_PAIRS)):
            with self.subTest(saved=saved):
                backend = self.saved_backend(str(index), saved)
                backend._image_present = AsyncMock(return_value=True)

                images = await backend.images("org", "contest")

                for role, name in zip(("notebook", "proxy"), saved):
                    self.assertEqual(images[role]["name"], name)
                    self.assertTrue(images[role]["fallback"])
                    self.assertEqual(images[role]["fallback_source"], name)

    async def test_cache_only_recreate_and_restart_keep_saved_legacy_pair_and_workspace(self) -> None:
        _, legacy = self.backend.competition_image_pairs("org", "contest")
        path = self.backend.compose_path("org", "contest")
        self.backend._atomic_compose(
            path,
            self.backend._compose(
                "org", "contest", gpu=None, pull_policy="never",
                workspace_name="legacy-workspace", images=legacy,
            ),
        )
        # The old container is gone, but its verified workspace and both named image
        # pairs are still cached. Recreate must not switch either mount or images.
        adoption = {
            "verified": True,
            "manifest": {
                "container_id": "old-container",
                "workspace_kind": "volume",
                "workspace_volume": "legacy-workspace",
            },
        }
        self.backend.run = AsyncMock(
            side_effect=lambda command, **_: (
                (1, "", "") if command[:2] == ["docker", "inspect"] else (0, "", "")
            )
        )
        self.backend._volume_details = AsyncMock(
            side_effect=lambda name: {"Name": name} if name == "legacy-workspace" else None
        )
        self.backend._image_present = AsyncMock(return_value=True)
        self.backend._pull_image = AsyncMock()
        self.backend._write_volume_file = AsyncMock()
        self.backend._gpu_mode = AsyncMock(return_value=None)
        self.backend._wait_services_with_proxy_fallback = AsyncMock()

        for action in ("recreate", "restart"):
            with self.subTest(action=action):
                snapshot = await self.backend.perform(
                    "org", "contest", action, {"pull": "never", "gpu": False},
                    AsyncMock(), adoption,
                )
                compose = json.loads(Path(path).read_text(encoding="utf-8"))
                notebook = compose["services"]["jupyter-server"]
                self.assertEqual(snapshot["workspace"], "legacy-workspace")
                self.assertEqual(
                    tuple(snapshot["images"][role]["name"] for role in ("notebook", "proxy")),
                    legacy,
                )
                self.assertEqual(
                    (notebook["image"], compose["services"]["submission-proxy"]["image"]),
                    legacy,
                )
                self.assertIn("legacy-workspace:/home/jovyan", notebook["volumes"])
                self.assertIn(
                    "naij-play-org-contest-jupyter-config:/etc/naij-jupyter:ro",
                    notebook["volumes"],
                )
                self.assertIn(self.backend._colab_mount(), notebook["volumes"])
        self.backend._pull_image.assert_not_awaited()

    async def test_start_and_restart_preserve_saved_fallbacks(self) -> None:
        for index, saved in enumerate(PREVIOUS_FALLBACK_PAIRS):
            for action in ("start", "restart"):
                with self.subTest(saved=saved, action=action):
                    backend = self.saved_backend(f"{index}-{action}", saved)
                    backend._pull = AsyncMock()
                    backend.run = AsyncMock(return_value=(0, "", ""))
                    backend._wait_services_with_proxy_fallback = AsyncMock()
                    backend.inspect_competition = AsyncMock(return_value={})

                    await backend.perform("org", "contest", action, {}, AsyncMock())

                    self.assertEqual(backend._saved_images("org", "contest"), saved)
                    backend._pull.assert_not_awaited()

    async def test_pull_play_recreate_migrate_only_to_cached_current_fallbacks(self) -> None:
        for index, saved in enumerate(PREVIOUS_FALLBACK_PAIRS):
            for cached in ((), FALLBACK_IMAGES):
                for action in ("pull", "play", "recreate"):
                    with self.subTest(saved=saved, cached=bool(cached), action=action):
                        backend = self.saved_backend(f"{index}-{bool(cached)}-{action}", saved)
                        backend._image_present = AsyncMock(side_effect=cached.__contains__)
                        backend._pull_image = AsyncMock()
                        backend.run = AsyncMock(return_value=(0, "", ""))
                        backend.inspect_competition = AsyncMock(return_value={})
                        backend._prepare_legacy = AsyncMock(
                            return_value={
                                "workspace": backend.names("org", "contest")["workspace"]
                            }
                        )
                        backend._write_volume_file = AsyncMock()
                        backend._gpu_mode = AsyncMock(return_value=None)
                        backend._wait_services_with_proxy_fallback = AsyncMock()
                        backend._finish_legacy = AsyncMock()

                        operation = backend.perform(
                            "org",
                            "contest",
                            action,
                            {"pull": "never", "gpu": False},
                            AsyncMock(),
                        )
                        if cached:
                            await operation
                        else:
                            with self.assertRaises(WireError) as raised:
                                await operation
                            self.assertEqual(raised.exception.status, 409)

                        self.assertEqual(
                            backend._saved_images("org", "contest"), cached or saved
                        )
                        backend._pull_image.assert_not_awaited()

    async def test_delete_image_never_removes_shared_fallbacks(self) -> None:
        primary, legacy = self.backend.competition_image_pairs("org", "contest")
        self.backend._assert_owned_containers = AsyncMock()
        self.backend._image_present = AsyncMock(return_value=True)
        self.backend.run = AsyncMock(return_value=(0, "", ""))
        self.backend.inspect_competition = AsyncMock(return_value={})

        await self.backend.perform(
            "org", "contest", "delete-image", {}, AsyncMock()
        )

        removed = [
            call.args[0][-1]
            for call in self.backend.run.await_args_list
            if call.args[0][:3] == ["docker", "image", "rm"]
        ]
        self.assertEqual(removed, [*primary, *legacy])


if __name__ == "__main__":
    unittest.main()
