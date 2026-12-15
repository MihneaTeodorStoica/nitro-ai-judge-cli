from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nitro_ai_judge_cli import play
from nitro_ai_judge_cli.manager.backend import (
    FALLBACK_IMAGES,
    V3_0_2_FALLBACK_IMAGES,
    V3_2_0_FALLBACK_IMAGES,
)
from nitro_ai_judge_cli.play_protocol import (
    API_VERSION,
    DEFAULT_MANAGER_IMAGE,
    MANAGER_VERSION,
    MINIMUM_CLI_VERSION,
)
from scripts import release_policy


WORKFLOW = Path(__file__).parents[1] / ".github/workflows/publish.yml"


class ReleaseTests(unittest.TestCase):
    def test_release_versions_keep_protocol_compatibility(self) -> None:
        pyproject = Path(__file__).parents[1].joinpath("pyproject.toml").read_text()
        self.assertIn('version = "3.3.1"', pyproject)
        self.assertEqual(MANAGER_VERSION, "3.3.1")
        self.assertEqual(
            DEFAULT_MANAGER_IMAGE,
            "ghcr.io/mihneateodorstoica/naij-play-manager:3.3.1",
        )
        self.assertEqual(API_VERSION, 1)
        self.assertEqual(MINIMUM_CLI_VERSION, "3.0.0")
        for image, repository in zip(
            FALLBACK_IMAGES, ("nitro-contestant-notebook", "nitro-submission-proxy"), strict=True
        ):
            self.assertRegex(
                image,
                rf"^ghcr\.io/mihneateodorstoica/{repository}@sha256:[0-9a-f]{{64}}$",
            )
        self.assertEqual(
            V3_2_0_FALLBACK_IMAGES,
            (
                "nitroai/iaitc_iaitc-test_notebook@sha256:1ffad6c57a2863448108819a0fdbbd72ecd5ef89c5543707a751cd958417260f",
                "nitroai/iaitc_iaitc-test_judge-proxy@sha256:92a95170cbd9d886d28a790496daabd86bf8e979f2d662fdf6968e5bfd36741a",
            ),
        )
        self.assertEqual(
            V3_0_2_FALLBACK_IMAGES,
            (
                "nitroai/nitro-test-notebook@sha256:9dd89d1c276b550c1c9bf05b7cf60761996a3dec0bc3a013400221416d8ec22e",
                "nitroai/nitro-test-judge-proxy@sha256:46542d51497d689b7d57acf85b143dc52e4022246afedae0d04dc1325358fd24",
            ),
        )

    def test_manager_install_and_update_advance_only_older_official_images(self) -> None:
        cases = (
            (
                "update",
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.0.3",
                None,
                DEFAULT_MANAGER_IMAGE,
                True,
            ),
            (
                "install",
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.0.3",
                None,
                DEFAULT_MANAGER_IMAGE,
                True,
            ),
            (
                "install",
                DEFAULT_MANAGER_IMAGE,
                None,
                DEFAULT_MANAGER_IMAGE,
                False,
            ),
            (
                "update",
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.1.0",
                None,
                DEFAULT_MANAGER_IMAGE,
                True,
            ),
            (
                "update",
                "ghcr.io/mihneateodorstoica/naij-play-manager@sha256:" + "1" * 64,
                None,
                "ghcr.io/mihneateodorstoica/naij-play-manager@sha256:" + "1" * 64,
                True,
            ),
            (
                "update",
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.0.3-dev",
                None,
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.0.3-dev",
                True,
            ),
            ("install", "naij-play-manager:dev", None, "naij-play-manager:dev", False),
            (
                "update",
                "ghcr.io/mihneateodorstoica/naij-play-manager:3.0.1",
                "naij-play-manager:override",
                "naij-play-manager:override",
                True,
            ),
        )
        for action, configured, explicit, expected, updates in cases:
            with self.subTest(action=action, configured=configured, explicit=explicit):
                args = SimpleNamespace(
                    manager_action=action,
                    bind=None,
                    port=None,
                    image=explicit,
                    tls_cert=None,
                    tls_key=None,
                    public_url=None,
                )
                with (
                    patch.object(
                        play,
                        "load_manager_config",
                        return_value={"image": configured},
                    ),
                    patch.object(
                        play,
                        "install_manager",
                        return_value={"manager_version": "3.2.0"},
                    ) as install,
                    patch("builtins.print"),
                ):
                    self.assertEqual(play.cmd_manager(args), 0)
                self.assertEqual(install.call_args.kwargs["image"], expected)
                self.assertEqual(install.call_args.kwargs["update"], updates)


class ReleasePolicyTests(unittest.TestCase):
    def test_candidate_requires_exact_stable_tag_and_nonempty_notes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notes = Path("docs/release-notes-3.2.0.md")
            (root / notes.parent).mkdir()
            (root / notes.with_name("release-notes-3.1.5.md")).write_text("# Prior release\n")
            with self.assertRaisesRegex(ValueError, "Missing release notes"):
                release_policy.validate_candidate("v3.2.0", "3.2.0", root)
            (root / notes).write_text(" \n")
            with self.assertRaisesRegex(ValueError, "Empty release notes"):
                release_policy.validate_candidate("v3.2.0", "3.2.0", root)
            (root / notes).write_text("# Stable candidate\n")
            for tag in ("v3.2.1", "3.2.0", "v3.02.0", "v3.2.0-rc.1"):
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    release_policy.validate_candidate(tag, "3.2.0", root)
            self.assertEqual(release_policy.validate_candidate("v3.2.0", "3.2.0", root), notes)

    def test_github_release_reruns_only_promote_numeric_latest_stable(self) -> None:
        def entry(tag: str, *, draft: bool = False, prerelease: bool = False) -> dict:
            return {"tag_name": tag, "draft": draft, "prerelease": prerelease}

        pages = [
            [entry("v5.0.0", draft=True), entry("v4.0.0", prerelease=True), entry("v3.9.9")],
            [entry("v3.10.0"), entry("v6.0.0-preview")],
        ]
        for tag, action, promote in (
            ("v3.9.8", "create", False),
            ("v3.9.9", "edit", False),
            ("v3.10.0", "edit", True),
            ("v3.10.1", "create", True),
        ):
            with self.subTest(tag=tag):
                notes = Path(f"docs/release-notes-{tag[1:]}.md")
                history = subprocess.CompletedProcess([], 0, stdout=json.dumps(pages))
                with patch.object(release_policy.subprocess, "run", side_effect=[history, None]) as run:
                    release_policy.publish_github_release(tag, notes)
                command = run.call_args.args[0]
                self.assertEqual(command[:4], ["gh", "release", action, tag])
                self.assertEqual(command[-3:], ["--notes-file", str(notes), f"--latest={str(promote).lower()}"])
                self.assertEqual("--verify-tag" in command, action == "create")

    def test_exact_image_rerun_cannot_replace_an_unverified_manifest(self) -> None:
        reference = "example.invalid/play-manager:3.2.0"
        revision = "a" * 40
        index = {
            "annotations": {release_policy.REVISION_LABEL: revision},
            "manifests": [
                {"platform": {"os": "linux", "architecture": arch}}
                for arch in ("amd64", "arm64", "unknown")
            ],
        }
        with patch.object(release_policy.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(index))
            self.assertTrue(release_policy.exact_image_exists(reference, revision))
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                release_policy.exact_image_exists(reference, "b" * 40)
            index["manifests"].pop(1)
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(index))
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                release_policy.exact_image_exists(reference, revision)
            run.return_value = subprocess.CompletedProcess([], 1, stderr=f"ERROR: {reference}: not found")
            self.assertFalse(release_policy.exact_image_exists(reference, revision))
            run.return_value = subprocess.CompletedProcess([], 1, stderr="ERROR: denied")
            with self.assertRaisesRegex(RuntimeError, "denied"):
                release_policy.exact_image_exists(reference, revision)

    def test_mutable_image_tags_do_not_rollback_after_partial_publication(self) -> None:
        image = "example.invalid/play-manager"
        for published, alias_version, promote in (
            ((3, 10, 1), None, False),
            ((3, 9, 0), "3.10.1", False),
            ((3, 9, 0), "3.9.0", True),
            ((3, 10, 0), "3.10.0", True),
        ):
            with self.subTest(published=published, alias=alias_version):
                index = (
                    None if alias_version is None else
                    {"annotations": {release_policy.VERSION_LABEL: alias_version}}
                )
                with (
                    patch.object(release_policy, "_github_release_state", return_value=(published, False)),
                    patch.object(release_policy, "_image_index", return_value=index),
                    patch.object(release_policy.subprocess, "run") as docker,
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    release_policy.promote_image(image, "v3.10.0")
                if promote:
                    docker.assert_called_once_with(
                        [
                            "docker", "buildx", "imagetools", "create",
                            "--tag", f"{image}:3.10", "--tag", f"{image}:stable", f"{image}:3.10.0",
                        ],
                        check=True,
                    )
                else:
                    docker.assert_not_called()

    def test_upstream_failures_block_every_dependent_publication(self) -> None:
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is installed by the host CI test setup")
        jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]

        def can_run(name: str, failed: str) -> bool:
            if name == failed:
                return False
            job = jobs[name]
            # By default GitHub jobs require successful dependencies. Status
            # functions other than success() can bypass that requirement.
            if re.search(r"\b(always|failure|cancelled)\s*\(", job.get("if", "")):
                return True
            needs = job.get("needs", [])
            return all(can_run(dep, failed) for dep in ([needs] if isinstance(needs, str) else needs))

        stable = ("manager-publish", "publish-pypi", "github-release")
        for failed, blocked in (
            ("host-test", ("edge", *stable)),
            ("build", ("edge", *stable)),
            ("manager-build", ("edge", *stable)),
            ("docker-integration", ("edge", *stable)),
            ("manager-publish", stable[1:]),
            ("publish-pypi", stable[2:]),
        ):
            for name in blocked:
                with self.subTest(failed=failed, blocked=name):
                    self.assertFalse(can_run(name, failed))


if __name__ == "__main__":
    unittest.main()
