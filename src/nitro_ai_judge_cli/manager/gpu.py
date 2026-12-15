"""Probe and configure NVIDIA access using the same container runtime settings."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from ..play_protocol import ErrorType, WireError


GpuMode = Literal["cdi", "docker", "cdi-unlabeled"]
CDI_DEVICE = "nvidia.com/gpu=all"
DRIVER_CAPABILITIES = "compute,utility"
GPU_LABEL_ENV = "NAIJ_GPU_ALLOW_UNLABELED"
NVML_DENIED = "failed to initialize nvml: insufficient permissions"


def gpu_run_args(mode: GpuMode | None) -> list[str]:
    if mode is None:
        return []
    args = ["--gpus", "all"] if mode == "docker" else ["--device", CDI_DEVICE]
    if mode == "cdi-unlabeled":
        args += ["--security-opt", "label=disable"]
    return [*args, "--env", f"NVIDIA_DRIVER_CAPABILITIES={DRIVER_CAPABILITIES}"]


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
    manager_image: str,
    runtime: str = "docker",
    allow_unlabeled: bool = True,
) -> GpuMode | None:
    if requested is False:
        return None

    async def probe(mode: GpuMode, target: str = image) -> tuple[bool, str]:
        code, stdout, stderr = await run(
            [
                runtime, "run", "--rm", "--pull", "never", "--network", "none",
                "--user", "1000:100", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                *gpu_run_args(mode),
                "--entrypoint", "nvidia-smi", target, "--query-gpu=name", "--format=csv,noheader",
            ],
            check=False, timeout=15,
        )
        if code == 0 and stdout.strip():
            return True, ""
        # Podman can write unrelated warnings to stderr while NVML uses stdout.
        lines = (stdout + "\n" + stderr).strip().splitlines()
        for line in lines:
            if line.strip().lower() == NVML_DENIED:
                return False, NVML_DENIED
        return False, lines[-1] if lines else "no device reported"

    cdi_ok, cdi_error = await probe("cdi")
    if cdi_ok:
        return "cdi"
    docker_ok, docker_error = await probe("docker")
    if docker_ok:
        return "docker"

    denied = cdi_error == NVML_DENIED
    if denied and allow_unlabeled:
        # Never let an untrusted notebook's output alone relax its isolation.
        # Confirm both the denial and its remedy with the local manager image.
        _, control_error = await probe("cdi", manager_image)
        if control_error == NVML_DENIED and (await probe("cdi-unlabeled", manager_image))[0]:
            unlabeled_ok, cdi_error = await probe("cdi-unlabeled")
            if unlabeled_ok:
                return "cdi-unlabeled"
    if requested:
        guidance = (
            f". Allow device access in the host policy or set {GPU_LABEL_ENV}=1 "
            "when updating the manager (reduces SELinux isolation for GPU notebooks only)"
            if denied and not allow_unlabeled else ""
        )
        raise WireError(
            ErrorType.OPERATION_FAILED.value,
            f"GPU requested but unavailable: CDI: {cdi_error}; Docker: {docker_error}{guidance}",
            stage="validating", status=409,
        )
    return None
