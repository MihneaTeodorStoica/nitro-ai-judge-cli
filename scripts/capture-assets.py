#!/usr/bin/env python3
"""Capture real UI pixels from entirely fictional, offline fixtures.

See docs/assets/README.md for dependencies and capture commands.
Does not contact Nitro, Docker, a registry, or any public service. Not an E2E
runtime recording: the release MP4 still requires a real local notebook demo.
"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
from io import BytesIO
import os
from pathlib import Path
import secrets
from shutil import copyfile
import tempfile
import time
from urllib.parse import urlsplit
from unittest.mock import patch

from aiohttp.test_utils import TestServer
import cairosvg
from PIL import Image
from playwright.async_api import async_playwright, expect
from nitro_ai_judge_cli import state, tui
from nitro_ai_judge_cli.manager import app as manager_app
from nitro_ai_judge_cli.manager.store import ManagerStore

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "assets"
ORG = "demo-lab"
SCENARIOS = (
    ("spring-challenge", "Spring Challenge", "ready", "running", "healthy"),
    ("vision-lab", "Vision Lab", "ready", "stopped", "stopped"),
    ("signal-sprint", "Signal Sprint", "missing", "missing", "unknown"),
)
CONTESTS = [
    {"organizationSlug": ORG, "competitionSlug": slug, "title": title}
    for slug, title, *_ in SCENARIOS
]
TASKS = [
    {
        "id": 73,
        "title": "Forest Forecast",
        "synopsis": "Predict tomorrow. Learn from yesterday.",
        "statement": (
            "# Forest Forecast\n\n"
            "Build a model that predicts the next day’s canopy temperature.\n\n"
            "## Your dataset\n\n"
            "- Daily weather observations\n"
            "- Soil moisture and canopy measurements\n\n"
            "## Evaluation\n\n"
            "Submissions are scored using mean absolute error. Lower is better.\n\n"
            "## Getting started\n\n"
            "Download the training data, open a notebook with Play, and submit your predictions."
        ),
    },
    {"id": 74, "title": "River Signals", "synopsis": "Find patterns in a fictional sensor network."},
]
CATEGORIES = ["statement", "train_data", "test_data", "sample_output"]


class SeededBackend:
    async def discover(self):
        return [
            {
                "organization": ORG,
                "competition": slug,
                "reference": f"{ORG}/{slug}",
                "title": title,
                "image_state": image,
                "workspace_state": workspace,
                "service_health": health,
                "containers": 0 if workspace == "missing" else 2,
            }
            for slug, title, image, workspace, health in SCENARIOS
        ]


async def capture_tui(output: Path) -> None:
    state.update_cache("contests", "all", CONTESTS)
    state.set_contest(CONTESTS[0])
    state.update_cache("tasks", f"{ORG}/{SCENARIOS[0][0]}", TASKS)
    state.set_task(TASKS[0])
    account = {"username": "demo", "access_token": "offline-fixture"}
    with ExitStack() as stack:
        for name, value in {
            "load_state": account,
            "ensure_fresh_state": account,
            "get_auth": ("", "", "offline-fixture"),
            "load_competitions": CONTESTS,
            "load_tasks": TASKS,
            "load_task_view": {"task": TASKS[0]},
            "load_task_file_categories": CATEGORIES,
        }.items():
            stack.enter_context(patch.object(tui, name, return_value=value))
        app = tui.NitroTUI()
        async with app.run_test(size=(120, 34)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.press("1")
            await pilot.pause()

            def frame() -> Image.Image:
                svg = app.export_screenshot(title="NAIJ 3.2 · fictional offline demo")
                with Image.open(BytesIO(cairosvg.svg2png(bytestring=svg.encode()))) as png:
                    return png.convert("RGB")

            if app.session.username != "demo" or app.active_view != 1 or app.active_pane != "right":
                raise RuntimeError("The seeded Overview did not open")
            frames = [frame()]
            frames[0].save(output / "tui-overview.png", optimize=True)
            await pilot.press("shift+tab")
            await pilot.pause()
            frames.append(frame())
            await pilot.press("/", "r", "i", "v")
            await pilot.pause()
            if [task["id"] for task in app.visible_tasks] != [74]:
                raise RuntimeError("The keyboard filter did not narrow the task list")
            frames.append(frame())
            await pilot.press("escape", "2")
            await pilot.pause()
            if app.active_view != 2 or not app.categories:
                raise RuntimeError("The seeded Data view did not open")
            frames.append(frame())
            await pilot.press("question_mark")
            await pilot.pause()
            if not isinstance(app.screen, tui.HelpScreen) or app.screen.context != "Data":
                raise RuntimeError("The contextual Data help did not open")
            frames.append(frame())
            await pilot.press("escape", "1")
            await pilot.pause()
            frames.append(frame())
            frames[0].save(
                output / "tui-keyboard.gif",
                save_all=True,
                append_images=frames[1:],
                duration=[1600, 1200, 1800, 1500, 2300, 1500],
                loop=0,
                optimize=True,
            )


async def capture_manager(output: Path) -> None:
    now_ms = time.time_ns() // 1_000_000
    day_ms = 86_400_000
    schedule = ((-1, 1), (1, 2), (-2, -1))
    contests = [
        {
            **contest,
            "competitionStart": now_ms + start * day_ms,
            "competitionEnd": now_ms + end * day_ms,
        }
        for contest, (start, end) in zip(CONTESTS, schedule, strict=True)
    ]
    store = ManagerStore(str(output / "manager.db"))
    app = manager_app.create_app(
        store=store,
        backend=SeededBackend(),
        api_token=secrets.token_hex(32),
        dashboard_token="",
        public_url="http://127.0.0.1",
        lan=False,
    )
    with (
        patch.object(store, "credentials", return_value={"fixture_connected": True}),
        patch.object(manager_app, "_remote_competitions", return_value=(contests, False)),
    ):
        async with TestServer(app) as server:
            origin = str(server.make_url("/")).rstrip("/")
            app["allowed_hosts"].add(urlsplit(origin).netloc)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=True, args=["--no-proxy-server"])
                context = await browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    device_scale_factor=1,
                    service_workers="block",
                )
                blocked = []

                async def local_requests_only(route):
                    if route.request.method == "GET" and route.request.url.startswith(origin + "/"):
                        await route.continue_()
                    else:
                        blocked.append(route.request.resource_type)
                        await route.abort()

                await context.route("**/*", local_requests_only)
                page = await context.new_page()
                await page.goto(origin + "/nitro/")
                await expect(page.locator(".competition-row")).to_have_count(len(SCENARIOS))
                await expect(page.locator('th[scope="rowgroup"]')).to_have_text(
                    ["Running", "Future", "Past"]
                )
                for slug, _, image, workspace, health in SCENARIOS:
                    row = page.locator(f'.competition-row[data-reference="{ORG}/{slug}"]')
                    await expect(row.locator(".image-status")).to_have_text(image, ignore_case=True)
                    await expect(row.locator(".workspace-status")).to_have_text(workspace, ignore_case=True)
                    await expect(row.locator(".health-status")).to_have_text(health, ignore_case=True)
                await expect(page.locator("#manager-status")).to_have_text("Manager healthy")
                await page.evaluate("document.fonts.ready")
                footer = await page.locator(".site-footer").bounding_box()
                if footer is None:
                    raise RuntimeError("The dashboard attribution footer was not found")
                screenshot = await page.screenshot()
                await browser.close()
                if blocked:
                    raise RuntimeError(f"Unexpected browser requests blocked: {', '.join(blocked)}")
    with Image.open(BytesIO(screenshot)) as image:
        # Keep the footer's border and background, but omit attribution from the image.
        blank = image.getpixel((0, image.height - 1))
        image.paste(blank, (0, int(footer["y"]) + 1, image.width, image.height))
        image.save(output / "play-manager.png", optimize=True)


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory)
        with patch.dict(os.environ, {"NAIJ_STATE_DIR": str(output / "state")}):
            for name in ("NO_COLOR", "NAIJ_API_BASE_URL", "NITRO_API_BASE_URL", "PROXY_URL"):
                os.environ.pop(name, None)
            state.configure_state_dir(None)
            state.reset_state_paths()
            try:
                await capture_tui(output)
                await capture_manager(output)
            finally:
                state.reset_state_paths()

        names = ("tui-overview.png", "tui-keyboard.gif", "play-manager.png")
        if sum((output / name).stat().st_size for name in names) > 5_000_000:
            raise RuntimeError("Capture exceeds the 5 MB combined media limit")
        for name in names:
            asset = ASSETS / name
            copyfile(output / name, asset)
            print(f"{asset.relative_to(ROOT)}: {asset.stat().st_size:,} bytes")


if __name__ == "__main__":
    asyncio.run(main())
