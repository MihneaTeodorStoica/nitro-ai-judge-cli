from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from nitro_ai_judge_cli.manager.gpu import CDI_DEVICE, detect_gpu, gpu_run_args, gpu_service_options
from nitro_ai_judge_cli.play_protocol import WireError


class ManagerGpuTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_never_starts_a_gpu_probe(self) -> None:
        run = AsyncMock(side_effect=AssertionError("disabled must not probe"))
        self.assertIsNone(await detect_gpu(run, "notebook:test", False, manager_image="manager:test"))
        run.assert_not_called()

    async def test_auto_uses_cdi_for_both_probe_and_notebook(self) -> None:
        run = AsyncMock(return_value=(0, "NVIDIA GPU\n", ""))
        mode = await detect_gpu(run, "notebook:test", None, manager_image="manager:test")
        self.assertEqual(mode, "cdi")
        run.assert_awaited_once()
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--device") + 1], CDI_DEVICE)
        self.assertEqual(command[command.index("--pull") + 1], "never")
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertEqual(gpu_service_options(mode), {"devices": [CDI_DEVICE]})

    async def test_native_docker_uses_gpu_request_if_cdi_is_unavailable(self) -> None:
        run = AsyncMock(side_effect=[(125, "", "unknown CDI device"), (0, "NVIDIA GPU\n", "")])
        mode = await detect_gpu(run, "notebook:test", True, manager_image="manager:test")
        self.assertEqual(mode, "docker")
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--gpus") + 1], "all")
        self.assertEqual(gpu_service_options(mode)["deploy"]["resources"]["reservations"], {
            "devices": [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]
        })

    async def test_auto_falls_back_to_cpu_and_required_reports_the_denial(self) -> None:
        failures = [(4, "", "Failed to initialize NVML: Insufficient Permissions"), (125, "", "no GPU driver")]
        run = AsyncMock(side_effect=failures * 2)
        policy = {"manager_image": "manager:test", "allow_unlabeled": False}
        self.assertIsNone(await detect_gpu(run, "notebook:test", None, **policy))
        with self.assertRaisesRegex(WireError, "NAIJ_GPU_ALLOW_UNLABELED"):
            await detect_gpu(run, "notebook:test", True, **policy)
        self.assertEqual(run.await_count, 4)
        self.assertTrue(all("label=disable" not in call.args[0] for call in run.call_args_list))

    async def test_auto_retries_only_after_confirming_label_denial_and_remedy(self) -> None:
        denied = (4, "Failed to initialize NVML: Insufficient Permissions", "runtime warning")
        success = (0, "NVIDIA GPU\n", "")
        run = AsyncMock(side_effect=[denied, (125, "", "no GPU driver"), denied, success, success])
        mode = await detect_gpu(run, "notebook:test", None, manager_image="manager:test", runtime="podman")
        commands = [call.args[0] for call in run.call_args_list]
        self.assertTrue(all(cmd[0] == "podman" and "1000:100" in cmd for cmd in commands))
        self.assertEqual([cmd[-3] for cmd in commands if "label=disable" in cmd],
                         ["manager:test", "notebook:test"])
        self.assertIn("label=disable", gpu_run_args(mode))
        self.assertEqual(mode, "cdi-unlabeled")
        self.assertIn("label=disable", run.call_args.args[0])
        self.assertEqual(gpu_service_options(mode), {
            "devices": [CDI_DEVICE], "security_opt": ["label=disable"]
        })
        missing = AsyncMock(return_value=(125, "", "unknown CDI device"))
        self.assertIsNone(await detect_gpu(missing, "notebook:test", None, manager_image="manager:test"))
        self.assertEqual(missing.await_count, 2)

    async def test_spoofed_or_unresolved_denial_never_relaxes_notebook(self) -> None:
        denied = (4, "", "Failed to initialize NVML: Insufficient Permissions")
        failure = (125, "", "no GPU driver")
        for control in ([(0, "NVIDIA GPU", "")], [failure], [denied, denied]):
            run = AsyncMock(side_effect=[denied, failure, *control])
            self.assertIsNone(await detect_gpu(run, "contest", None, manager_image="manager:test"))
            for call in run.call_args_list:
                if "contest" in call.args[0]:
                    self.assertNotIn("label=disable", call.args[0])

    async def test_unlabeled_notebook_must_itself_see_a_device(self) -> None:
        denied = (4, "", "Failed to initialize NVML: Insufficient Permissions")
        run = AsyncMock(side_effect=[
            denied, (125, "", "no Docker GPU"), denied, (0, "NVIDIA GPU", ""), (0, "", ""),
        ])
        with self.assertRaisesRegex(WireError, "no device reported"):
            await detect_gpu(run, "notebook:test", True, manager_image="manager:test")
