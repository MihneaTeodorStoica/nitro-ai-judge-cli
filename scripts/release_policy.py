from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


Version = tuple[int, int, int]
STABLE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
REVISION_LABEL = "org.opencontainers.image.revision"
VERSION_LABEL = "org.opencontainers.image.version"


def _version(tag: str) -> Version | None:
    match = STABLE_TAG.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def _stable_version(tag: str) -> Version:
    version = _version(tag)
    if version is None:
        raise ValueError(f"Expected a stable tag of the form vX.Y.Z, got {tag!r}")
    return version


def validate_candidate(tag: str, package_version: str, root: Path = Path(".")) -> Path:
    _stable_version(tag)
    if tag != f"v{package_version}":
        raise ValueError(f"Tag {tag} does not match pyproject.toml version {package_version}")
    notes = Path("docs") / f"release-notes-{package_version}.md"
    try:
        content = (root / notes).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"Missing release notes: {notes}") from None
    if not content.strip():
        raise ValueError(f"Empty release notes: {notes}")
    return notes


def _github_release_state(tag: str) -> tuple[Version | None, bool]:
    result = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", "repos/{owner}/{repo}/releases?per_page=100"],
        check=True,
        capture_output=True,
    )
    latest = None
    exists = False
    for page in json.loads(result.stdout):
        for release in page:
            release_tag = release["tag_name"]
            exists |= release_tag == tag
            if not release["draft"] and not release["prerelease"]:
                version = _version(release_tag)
                if version is not None and (latest is None or version > latest):
                    latest = version
    return latest, exists


def _image_index(reference: str) -> dict[str, Any] | None:
    result = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", "--raw", reference],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        error = result.stderr.strip()
        if error.lower().endswith((f"{reference.lower()}: not found", "manifest unknown")):
            return None
        raise RuntimeError(f"Could not inspect {reference}: {error}")
    return json.loads(result.stdout)


def exact_image_exists(reference: str, revision: str) -> bool:
    index = _image_index(reference)
    if index is None:
        return False
    platforms = {
        (platform.get("os"), platform.get("architecture"))
        for manifest in index.get("manifests", [])
        if (platform := manifest.get("platform"))
    }
    if (
        index.get("annotations", {}).get(REVISION_LABEL) != revision
        or not {("linux", "amd64"), ("linux", "arm64")} <= platforms
    ):
        raise ValueError(
            f"Immutable image {reference} already exists but does not match the "
            f"expected amd64/arm64 build at {revision}; refusing to overwrite it"
        )
    return True


def promote_image(image: str, tag: str) -> None:
    candidate = _stable_version(tag)
    latest, _ = _github_release_state(tag)
    if latest is not None and candidate < latest:
        print(f"Keeping mutable manager tags: GitHub already has a newer stable release than {tag}")
        return

    minor = f"{image}:{candidate[0]}.{candidate[1]}"
    stable = f"{image}:stable"
    for alias in (stable, minor):
        index = _image_index(alias)
        version = None if index is None else index.get("annotations", {}).get(VERSION_LABEL)
        # An image from a newer run can exist before its PyPI and GitHub jobs finish.
        # Legacy images lack this annotation; the published release is their version floor.
        if version is not None and candidate < _stable_version(f"v{version}"):
            print(f"Keeping mutable manager tags: {alias} already points to v{version}")
            return

    subprocess.run(
        ["docker", "buildx", "imagetools", "create", "--tag", minor, "--tag", stable, f"{image}:{tag[1:]}"],
        check=True,
    )


def publish_github_release(tag: str, notes: Path) -> None:
    candidate = _stable_version(tag)
    latest, exists = _github_release_state(tag)
    promote = latest is None or candidate >= latest
    command = ["gh", "release", "edit" if exists else "create", tag]
    command += ["--draft=false", "--prerelease=false"] if exists else ["--verify-tag"]
    command += ["--notes-file", str(notes), f"--latest={str(promote).lower()}"]
    subprocess.run(command, check=True)


def _outputs(**values: str) -> None:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        for key, value in values.items():
            print(f"{key}={value}", file=output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Release policy for the tagged CI workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, args in (
        ("validate", ("tag", "version")),
        ("inspect-image", ("reference", "revision")),
        ("promote-image", ("image", "tag")),
        ("publish-release", ("tag", "notes")),
    ):
        subparser = commands.add_parser(command)
        for arg in args:
            subparser.add_argument(arg)
    args = parser.parse_args()

    if args.command == "validate":
        notes = validate_candidate(args.tag, args.version)
        _outputs(version=args.version, notes=notes.as_posix())
    elif args.command == "inspect-image":
        exists = exact_image_exists(args.reference, args.revision)
        _outputs(exists=str(exists).lower())
    elif args.command == "promote-image":
        promote_image(args.image, args.tag)
    else:
        publish_github_release(args.tag, Path(args.notes))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
