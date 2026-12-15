"""Probe and configure NVIDIA access using the same container runtime settings."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from ..play_protocol import ErrorType, WireError


GpuMode = Literal["cdi", "docker", "cdi-unlabeled"]
CDI_DEVICE = "nvidia.com/gpu=all"
DRIVER_CAPABILITIES = "compute,utility"
GPU_LABEL_OPT_IN = "NAIJ_GPU_ALLOW_UNLABELED"


def gpu_service_options(mode: GpuMode) -> dict[str, Any]:
    if mode == "docker":
        return {
            "deploy": {"resources": {"reservations": {"devices": [
                {"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}
            ]}}}
        }
    options: dict[str, Any] = {"devices": [CDI_DEVICE]}
    if mode == "cdi-unlabeled":
        options["security_opt"] = ["label=disable"]
    return options


async def detect_gpu(
    run: Callable[..., Awaitable[tuple[int, str, str]]],
    image: str,
    requested: bool | None,
    *,
    allow_unlabeled: bool = False,
) -> GpuMode | None:
    if requested is False:
        return None

    async def probe(mode: GpuMode) -> tuple[bool, str]:
        device_args = ["--gpus", "all"] if mode == "docker" else ["--device", CDI_DEVICE]
        if mode == "cdi-unlabeled":
            device_args += ["--security-opt", "label=disable"]
        code, stdout, stderr = await run(
            [
                "docker", "run", "--rm", "--pull", "never", "--network", "none",
                *device_args, "--env", f"NVIDIA_DRIVER_CAPABILITIES={DRIVER_CAPABILITIES}",
                "--entrypoint", "nvidia-smi", image, "--query-gpu=name", "--format=csv,noheader",
            ],
            check=False, timeout=15,
        )
        reason = ((stderr or stdout).strip().splitlines() or ["no device reported"])[-1]
        return code == 0 and bool(stdout.strip()), reason

    cdi_ok, cdi_error = await probe("cdi")
    if cdi_ok:
        return "cdi"
    docker_ok, docker_error = await probe("docker")
    if docker_ok:
        return "docker"

    denied = "insufficient permissions" in cdi_error.lower()
    if denied and allow_unlabeled:
        unlabeled_ok, cdi_error = await probe("cdi-unlabeled")
        if unlabeled_ok:
            return "cdi-unlabeled"
    if requested:
        guidance = (
            f". Allow device access in the host policy or explicitly set {GPU_LABEL_OPT_IN}=1 "
            "when updating the manager (reduces SELinux isolation for GPU notebooks only)"
            if denied and not allow_unlabeled else ""
        )
        raise WireError(
            ErrorType.OPERATION_FAILED.value,
            f"GPU requested but unavailable: CDI: {cdi_error}; Docker: {docker_error}{guidance}",
            stage="validating", status=409,
        )
    return None
