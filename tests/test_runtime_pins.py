from __future__ import annotations

import ast
import json
import unittest
from unittest.mock import patch

from scripts import update_runtime_pins as updater


def image_pair(character: str) -> tuple[str, str]:
    return tuple(
        f"{repo}@sha256:{character * 64}" for repo in updater.REPOSITORIES
    )


def assignment(source: str, name: str):
    return next(
        node.value for node in ast.parse(source).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
    )


class RuntimePinTests(unittest.TestCase):
    def setUp(self):
        self.images = image_pair("a")
        self.runtime = updater.Runtime("1.4.0", "b" * 40, self.images)
        self.source = updater.BACKEND.read_text(encoding="utf-8")
        self.old = ast.literal_eval(assignment(self.source, "FALLBACK_IMAGES"))
        self.old_version = ast.literal_eval(assignment(self.source, "FALLBACK_RUNTIME_VERSION"))

    def fake_registry(self, ref, template):
        if template == "{{json .Image}}":
            return json.dumps({
                "os": "linux",
                "architecture": "amd64",
                "config": {"Labels": {
                    "org.opencontainers.image.source": updater.SOURCE,
                    "org.opencontainers.image.version": self.runtime.version,
                    "org.opencontainers.image.revision": self.runtime.revision,
                }},
            })
        return "sha256:" + "a" * 64

    def test_resolve_matching_stable_release(self):
        with patch.object(updater, "inspect", side_effect=self.fake_registry) as inspect:
            self.assertEqual(updater.resolve_runtime(), self.runtime)
        for repo, image in zip(updater.REPOSITORIES, self.images, strict=True):
            inspect.assert_any_call(image, "{{json .Image}}")
            inspect.assert_any_call(f"{repo}:1.4.0", "{{.Manifest.Digest}}")

    def test_reject_mixed_revisions_or_untrusted_platform(self):
        for field in ("revision", "source", "platform"):
            def mismatched(ref, template):
                result = self.fake_registry(ref, template)
                if template != "{{json .Image}}" or not ref.startswith(updater.REPOSITORIES[1]):
                    return result
                data = json.loads(result)
                if field == "platform":
                    data["architecture"] = "arm64"
                else:
                    data["config"]["Labels"][f"org.opencontainers.image.{field}"] = "c" * 40
                return json.dumps(data)

            with self.subTest(field=field), patch.object(updater, "inspect", side_effect=mismatched):
                with self.assertRaises(ValueError):
                    updater.resolve_runtime()

    def test_reject_stable_that_disagrees_with_exact_tag(self):
        def partial(ref, template):
            if ref == f"{updater.REPOSITORIES[1]}:1.4.0":
                return "sha256:" + "d" * 64
            return self.fake_registry(ref, template)

        with patch.object(updater, "inspect", side_effect=partial):
            with self.assertRaisesRegex(ValueError, "exact release"):
                updater.resolve_runtime()

    def test_reject_alias_change_mid_inspection(self):
        seen = set()

        def moving(ref, template):
            if ref.endswith(":stable"):
                if ref in seen:
                    return "sha256:" + "d" * 64
                seen.add(ref)
            return self.fake_registry(ref, template)

        with patch.object(updater, "inspect", side_effect=moving):
            with self.assertRaisesRegex(ValueError, "changed during inspection"):
                updater.resolve_runtime()

    def test_refresh_archives_old_pair_and_is_idempotent(self):
        # Generate versions relative to the checked-out pins so tests remain
        # valid when this updater actually advances the runtime.
        major = int(self.old_version.split(".")[0])
        runtime = updater.Runtime(f"{major + 1}.0.0", self.runtime.revision, self.images)
        if runtime.images == self.old:
            runtime = updater.Runtime(runtime.version, runtime.revision, image_pair("c"))
        previous = assignment(self.source, "PREVIOUS_FALLBACK_IMAGES")
        updated = updater.refresh(self.source, runtime)
        self.assertEqual(ast.literal_eval(assignment(updated, "FALLBACK_IMAGES")), runtime.images)
        self.assertEqual(ast.literal_eval(assignment(updated, "FALLBACK_RUNTIME_VERSION")), runtime.version)
        history = assignment(updated, "PREVIOUS_FALLBACK_IMAGES").elts
        self.assertEqual(ast.literal_eval(history[0]), self.old)
        self.assertEqual(
            [ast.dump(node) for node in history[1:]], [ast.dump(node) for node in previous.elts]
        )
        self.assertEqual(updater.refresh(updated, runtime), updated)

    def test_refuse_downgrade_and_invalid_digest(self):
        with self.assertRaisesRegex(ValueError, "downgrade"):
            updater.refresh(self.source, updater.Runtime("0.0.0", self.runtime.revision, self.images))
        invalid = updater.Runtime(self.old_version, self.runtime.revision, ("not-a-pin", self.images[1]))
        with self.assertRaisesRegex(ValueError, "Invalid fallback"):
            updater.refresh(self.source, invalid)


if __name__ == "__main__":
    unittest.main()
