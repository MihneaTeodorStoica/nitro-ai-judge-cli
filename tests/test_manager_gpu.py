from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from nitro_ai_judge_cli.manager.gpu import CDI_DEVICE, detect_gpu, gpu_service_options
from nitro_ai_judge_cli.play_protocol import WireError


class ManagerGpuTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_never_starts_a_gpu_probe(self) -> None:
        run = AsyncMock(side_effect=AssertionError("disabled must not probe"))
        self.assertIsNone(await detect_gpu(run, "notebook:test", False))
        run.assert_not_called()

    async def test_auto_uses_cdi_for_both_probe_and_notebook(self) -> None:
        run = AsyncMock(return_value=(0, "NVIDIA GPU\n", ""))
        mode = await detect_gpu(run, "notebook:test", None)
        self.assertEqual(mode, "cdi")
        run.assert_awaited_once()
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--device") + 1], CDI_DEVICE)
        self.assertEqual(command[command.index("--pull") + 1], "never")
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertEqual(gpu_service_options(mode), {"devices": [CDI_DEVICE]})

    async def test_native_docker_uses_gpu_request_if_cdi_is_unavailable(self) -> None:
        run = AsyncMock(side_effect=[(125, "", "unknown CDI device"), (0, "NVIDIA GPU\n", "")])
        mode = await detect_gpu(run, "notebook:test", True)
        self.assertEqual(mode, "docker")
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--gpus") + 1], "all")
        self.assertEqual(gpu_service_options(mode)["deploy"]["resources"]["reservations"], {
            "devices": [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]
        })

    async def test_auto_falls_back_to_cpu_and_required_reports_the_denial(self) -> None:
        failures = [(4, "", "Failed to initialize NVML: Insufficient Permissions"), (125, "", "no GPU driver")]
        run = AsyncMock(side_effect=failures * 2)
        self.assertIsNone(await detect_gpu(run, "notebook:test", None))
        with self.assertRaisesRegex(WireError, "NAIJ_GPU_ALLOW_UNLABELED"):
            await detect_gpu(run, "notebook:test", True)
        self.assertEqual(run.await_count, 4)
        self.assertTrue(all("label=disable" not in call.args[0] for call in run.call_args_list))

    async def test_unlabeled_cdi_requires_opt_in_and_actual_device_access(self) -> None:
        failures = [(4, "", "Failed to initialize NVML: Insufficient Permissions"), (125, "", "no GPU driver")]
        run = AsyncMock(side_effect=[*failures, (0, "NVIDIA GPU\n", "")])
        mode = await detect_gpu(run, "notebook:test", None, allow_unlabeled=True)
        self.assertEqual(mode, "cdi-unlabeled")
        self.assertIn("label=disable", run.call_args.args[0])
        self.assertEqual(gpu_service_options(mode), {
            "devices": [CDI_DEVICE], "security_opt": ["label=disable"]
        })
        missing = AsyncMock(return_value=(125, "", "unknown CDI device"))
        self.assertIsNone(await detect_gpu(missing, "notebook:test", None, allow_unlabeled=True))
        self.assertEqual(missing.await_count, 2)
