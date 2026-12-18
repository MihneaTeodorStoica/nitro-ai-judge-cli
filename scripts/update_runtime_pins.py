"""Refresh both tested contestant-runtime pins without pulling image layers."""

from __future__ import annotations

import ast
from pathlib import Path
import json
import os
import re
import subprocess
from dataclasses import dataclass


BACKEND = Path(__file__).resolve().parents[1] / "src/nitro_ai_judge_cli/manager/backend.py"
REPOSITORIES = (
    "ghcr.io/mihneateodorstoica/nitro-contestant-notebook",
    "ghcr.io/mihneateodorstoica/nitro-submission-proxy",
)
SOURCE = "https://github.com/MihneaTeodorStoica/contestant-jupyter-server"
DIGEST = r"sha256:[0-9a-f]{64}"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


@dataclass(frozen=True)
class Runtime:
    version: str
    revision: str
    images: tuple[str, str]


def inspect(reference: str, template: str) -> str:
    return subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", reference, "--format", template],
        text=True,
        timeout=120,
    ).strip()


def resolve_runtime() -> Runtime:
    images = []
    identities = []
    for repository in REPOSITORIES:
        digest = inspect(f"{repository}:stable", "{{.Manifest.Digest}}")
        if not re.fullmatch(DIGEST, digest):
            raise ValueError(f"{repository}: invalid manifest digest")
        reference = f"{repository}@{digest}"
        # Inspect the immutable manifest rather than the mutable stable tag.
        config = json.loads(inspect(reference, "{{json .Image}}"))
        if (config.get("os"), config.get("architecture")) != ("linux", "amd64"):
            raise ValueError(f"{repository}: expected a Linux/AMD64 image")
        labels = config.get("config", {}).get("Labels", {})
        version = labels.get("org.opencontainers.image.version", "")
        revision = labels.get("org.opencontainers.image.revision", "")
        if (
            labels.get("org.opencontainers.image.source") != SOURCE
            or not re.fullmatch(VERSION, version)
            or not re.fullmatch(r"[0-9a-f]{40}", revision)
        ):
            raise ValueError(f"{repository}: invalid runtime identity")
        if inspect(f"{repository}:{version}", "{{.Manifest.Digest}}") != digest:
            raise ValueError(f"{repository}: stable does not match the exact release")
        images.append(reference)
        identities.append((version, revision))

    if identities[0] != identities[1]:
        raise ValueError("Stable notebook and proxy are not from the same runtime release")
    # Promotion is sequential upstream. Make sure neither alias moved while inspecting.
    for repository, reference in zip(REPOSITORIES, images, strict=True):
        if inspect(f"{repository}:stable", "{{.Manifest.Digest}}") != reference.split("@")[1]:
            raise ValueError("Stable runtime changed during inspection; retry after publication")
    return Runtime(*identities[0], tuple(images))


def refresh(source: str, runtime: Runtime) -> str:
    """Replace only the active pins, retaining the old pair for saved workspaces."""
    version_line = re.search(r'^FALLBACK_RUNTIME_VERSION = "(' + VERSION + r')"$', source, re.M)
    pins = re.search(r"^FALLBACK_IMAGES = (\(\n.*?^\))$", source, re.M | re.S)
    marker = "PREVIOUS_FALLBACK_IMAGES = (\n"
    if not version_line or not pins or source.count(marker) != 1:
        raise ValueError("Unexpected fallback pin layout")

    old_version = version_line.group(1)
    old = ast.literal_eval(pins.group(1))
    for pair in (old, runtime.images):
        if len(pair) != len(REPOSITORIES) or any(
            not re.fullmatch(re.escape(repo) + "@" + DIGEST, ref)
            for repo, ref in zip(REPOSITORIES, pair, strict=True)
        ):
            raise ValueError("Invalid fallback image pair")
    if not re.fullmatch(VERSION, runtime.version):
        raise ValueError("Invalid runtime version")
    if tuple(map(int, runtime.version.split("."))) < tuple(map(int, old_version.split("."))):
        raise ValueError("Refusing to downgrade the shared runtime")
    if runtime.images == old:
        if runtime.version != old_version:
            raise ValueError("Unexpected version change without new image manifests")
        return source

    previous = "".join(f'        "{ref}",\n' for ref in old)
    current = "".join(f'    "{ref}",\n' for ref in runtime.images)
    source = source.replace(
        marker, f"{marker}    # Runtime {old_version}\n    (\n{previous}    ),\n", 1
    )
    source = source.replace(pins.group(0), f"FALLBACK_IMAGES = (\n{current})", 1)
    return source.replace(version_line.group(0), f'FALLBACK_RUNTIME_VERSION = "{runtime.version}"', 1)


def main() -> None:
    runtime = resolve_runtime()
    before = BACKEND.read_text(encoding="utf-8")
    after = refresh(before, runtime)
    if after != before:
        compile(after, str(BACKEND), "exec")
        BACKEND.write_text(after, encoding="utf-8")
    print(f"Runtime {runtime.version} ({runtime.revision}): {'updated' if after != before else 'already current'}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            print(f"version={runtime.version}", f"revision={runtime.revision}", sep="\n", file=stream)


if __name__ == "__main__":
    main()
