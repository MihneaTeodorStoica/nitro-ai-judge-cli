from __future__ import annotations

import os
import re
import tarfile
import unittest
import zipfile
from email.parser import Parser
from pathlib import Path


ROOT = Path(__file__).parents[1]
LICENSE_FILES = ("LICENSE", "NOTICE", "LICENSES/Inter-OFL-1.1.txt", "LICENSES/Lexend-OFL-1.1.txt")
FONT_FILES = (
    "inter-latin.woff2",
    "inter-latin-ext.woff2",
    "lexend-deca-latin.woff2",
    "lexend-deca-latin-ext.woff2",
)


def project_version() -> str:
    """Read the version without tomllib, which is unavailable on Python 3.10."""
    match = re.search(
        r'^version\s*=\s*"([^"\n]+)"\s*$',
        ROOT.joinpath("pyproject.toml").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if match is None:
        raise AssertionError("pyproject.toml must define [project].version")
    return match.group(1)


class PackagingMetadataTests(unittest.TestCase):
    def test_pep_639_metadata_covers_project_and_bundled_fonts(self) -> None:
        pyproject = ROOT.joinpath("pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(
            pyproject, re.compile(r'^license\s*=\s*"MIT AND OFL-1\.1"\s*$', re.MULTILINE)
        )
        self.assertRegex(
            pyproject,
            re.compile(
                r'^license-files\s*=\s*\["LICENSE", "NOTICE", "LICENSES/\*\.txt"\]\s*$',
                re.MULTILINE,
            ),
        )

    def test_font_notice_maps_every_bundled_font_to_its_license(self) -> None:
        notice = re.sub(r"\s+", " ", ROOT.joinpath("NOTICE").read_text(encoding="utf-8"))
        inter, lexend = notice.split("* Lexend Deca", 1)
        for font in FONT_FILES:
            self.assertIn(font, inter if font.startswith("inter-") else lexend)
        self.assertIn("https://github.com/rsms/inter", inter)
        self.assertIn("Copyright (c) 2016 The Inter Project Authors", inter)
        self.assertIn("LICENSES/Inter-OFL-1.1.txt", inter)
        self.assertIn("https://github.com/googlefonts/lexend", lexend)
        self.assertIn("Copyright 2018 The Lexend Project Authors", lexend)
        self.assertIn("Reserved Font Name “RevReading Lexend”", lexend)
        self.assertIn("LICENSES/Lexend-OFL-1.1.txt", lexend)
        self.assertTrue(
            ROOT.joinpath("LICENSES/Inter-OFL-1.1.txt").read_text(encoding="utf-8").startswith(
                "Copyright (c) 2016 The Inter Project Authors (https://github.com/rsms/inter)\n"
            )
        )
        self.assertTrue(
            ROOT.joinpath("LICENSES/Lexend-OFL-1.1.txt").read_text(encoding="utf-8").startswith(
                "Copyright 2018 The Lexend Project Authors (https://github.com/googlefonts/lexend), "
                "with Reserved Font Name “RevReading Lexend”.\n"
            )
        )

    def _assert_metadata(self, raw_metadata: bytes, version: str) -> None:
        metadata = Parser().parsestr(raw_metadata.decode("utf-8"))
        self.assertEqual(metadata["Version"], version)
        self.assertEqual(metadata["Requires-Python"], ">=3.10")
        self.assertEqual(metadata["License-Expression"], "MIT AND OFL-1.1")
        self.assertCountEqual(metadata.get_all("License-File", []), LICENSE_FILES)
        self.assertEqual(metadata["Description-Content-Type"], "text/markdown")
        description = metadata.get_payload()
        repository = "MihneaTeodorStoica/nitro-ai-judge-cli"
        assets = f"https://raw.githubusercontent.com/{repository}/v{version}/docs/assets/"
        for asset in (
            "naij.png", "replay.gif", "colab-launcher.png",
            "tui-overview.png", "tui-keyboard.gif", "play-manager.png",
        ):
            self.assertIn(f"]({assets}{asset})", description)
        self.assertIn(
            f"](https://github.com/{repository}/blob/v{version}/docs/assets/README.md)",
            description,
        )
        self.assertNotRegex(description, r"\]\((?!https://)")

    def test_built_distributions_include_release_metadata_and_assets(self) -> None:
        # Distribution inspection is an explicit release check: ordinary unit
        # test runs must not accidentally inspect stale local artifacts.
        if os.environ.get("NAIJ_VERIFY_DIST") != "1":
            self.skipTest("set NAIJ_VERIFY_DIST=1 after building distributions")
        dist = ROOT / "dist"
        version = project_version()
        wheels = list(dist.glob(f"nitro_ai_judge_cli-{version}-*.whl"))
        sdists = list(dist.glob(f"nitro_ai_judge_cli-{version}.tar.gz"))
        if not wheels or not sdists:
            self.fail("NAIJ_VERIFY_DIST=1 requires wheel and sdist in dist/")

        with zipfile.ZipFile(max(wheels, key=lambda path: path.stat().st_mtime)) as wheel:
            names = wheel.namelist()
            metadata_name = next(name for name in names if name.endswith(".dist-info/METADATA"))
            self._assert_metadata(wheel.read(metadata_name), version)
            metadata_dir = metadata_name.rsplit("/", 1)[0]
            for license_file in LICENSE_FILES:
                self.assertEqual(
                    wheel.read(f"{metadata_dir}/licenses/{license_file}"),
                    ROOT.joinpath(license_file).read_bytes(),
                )
            for font_file in FONT_FILES:
                self.assertIn(f"nitro_ai_judge_cli/manager/assets/{font_file}", names)

        with tarfile.open(sdists[0]) as sdist:
            root = sdists[0].name.removesuffix(".tar.gz")
            names = sdist.getnames()
            with sdist.extractfile(f"{root}/PKG-INFO") as metadata:
                self._assert_metadata(metadata.read(), version)
            for license_file in LICENSE_FILES:
                with sdist.extractfile(f"{root}/{license_file}") as license_text:
                    self.assertEqual(license_text.read(), ROOT.joinpath(license_file).read_bytes())
            for font_file in FONT_FILES:
                self.assertIn(f"{root}/src/nitro_ai_judge_cli/manager/assets/{font_file}", names)


if __name__ == "__main__":
    unittest.main()
