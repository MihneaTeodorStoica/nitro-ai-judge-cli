from __future__ import annotations

import base64
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nitro_ai_judge_cli import diagnostics, state  # noqa: E402
from nitro_ai_judge_cli.config import RuntimeConfig  # noqa: E402


BASE = "https://example.test/api"
FIXTURE_BEARER = "fixture-only-not-a-real-credential"


def status_response(status):
    return contextlib.nullcontext(
        SimpleNamespace(status=status, read=Mock(side_effect=AssertionError("unexpected body read")))
    )


def json_response(data):
    response = io.BytesIO(json.dumps(data).encode("utf-8"))
    response.status = 200
    return response


def snapshot(*paths):
    return tuple(
        (path.stat().st_mode, path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
        for path in paths
    )


class DiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"HOME": str(self.home)}, clear=True))
        stack.enter_context(patch.object(state, "_cli_state_dir", None))
        stack.enter_context(patch.object(state, "_cached_paths", None))
        stack.enter_context(patch.object(state, "_cached_key", None))
        self.which = stack.enter_context(
            patch.object(diagnostics.shutil, "which", return_value=None)
        )
        self.run = stack.enter_context(patch.object(diagnostics.subprocess, "run"))
        self.open = stack.enter_context(patch.object(diagnostics.api, "_open_once", return_value=status_response(405)))
        self.runtime = stack.enter_context(
            patch.object(diagnostics, "runtime", return_value=RuntimeConfig(BASE, False, "--api-url", "default"))
        )

    def collect_with(self, tokens):
        read_state = diagnostics._json_state
        with patch.object(
            diagnostics, "_json_state",
            side_effect=lambda path: ("present", tokens) if path.name == "state.json" else read_state(path),
        ):
            return diagnostics.collect_diagnostics()

    @contextlib.contextmanager
    def forbid_state_mutations(self):
        with contextlib.ExitStack() as stack:
            for name in ("chmod", "mkdir", "makedirs", "rename", "replace"):
                stack.enter_context(
                    patch.object(os, name, side_effect=AssertionError(f"unexpected {name}"))
                )
            stack.enter_context(
                patch.object(
                    diagnostics.shutil, "move", side_effect=AssertionError("unexpected move")
                )
            )
            yield

    def test_legacy_state_is_inspected_without_migration_or_chmod(self) -> None:
        legacy = self.home / ".nitro-cli"
        legacy.mkdir(mode=0o755)
        paths = state.inspect_state_paths()
        credentials = Path(paths.credentials)
        credentials.write_text('{"token":"legacy-secret"}', encoding="utf-8")
        credentials.chmod(0o644)
        before = snapshot(legacy, credentials)

        with self.forbid_state_mutations():
            inspected = state.inspect_state_paths()
            report = diagnostics.collect_diagnostics()

        self.assertEqual(inspected.root, str(legacy))
        self.assertEqual(report["state_dir"], str(legacy))
        self.assertEqual(report["credentials_file"], "present")
        self.assertEqual(report["state_permissions"], oct(stat.S_IMODE(before[0][0])))
        self.assertEqual(report["credential_freshness"]["access"], "missing")
        self.assertEqual(report["exit_status"], 1)
        self.assertFalse((self.home / ".naij").exists())
        self.assertEqual(before, snapshot(legacy, credentials))
        self.run.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Unix mode bits")
    def test_cloud_session_permissions_are_checked_without_reading_session(self) -> None:
        root = self.home / ".naij"
        root.mkdir(mode=0o700)
        cloud = Path(state.inspect_state_paths().cloud_session)
        cloud.write_text("opaque notebook session fixture", encoding="utf-8")
        cloud.chmod(0o640)
        before = snapshot(root, cloud)

        def open_path(path, *args, **kwargs):
            if path == cloud:
                raise AssertionError("doctor must not read Cloud session data")
            return original_open(path, *args, **kwargs)

        original_open = Path.open
        with self.forbid_state_mutations(), patch.object(Path, "open", open_path):
            report = self.collect_with({"accessToken": FIXTURE_BEARER})
        self.assertEqual(report["file_permissions"]["cloud-session.json"], "0o640")
        self.assertEqual(report["exit_status"], 1)
        self.assertNotIn("opaque notebook session fixture", json.dumps(report))
        self.assertEqual(before, snapshot(root, cloud))

    def test_missing_state_is_not_created(self) -> None:
        for override in (None, str(self.home / "custom" / "state")):
            with self.subTest(override=override), patch.dict(
                os.environ, {} if override is None else {"NAIJ_STATE_DIR": override}
            ):
                with self.forbid_state_mutations():
                    paths = state.inspect_state_paths()
                    report = diagnostics.collect_diagnostics()
                self.assertEqual(paths.root, override or str(self.home / ".naij"))
                self.assertEqual(report["state_dir"], paths.root)
                self.assertEqual(report["credentials_file"], "missing")
                self.assertFalse(Path(paths.root).exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_inspection_prefers_canonical_without_modifying_legacy(self) -> None:
        for name in (".naij", ".nitro-cli"):
            (self.home / name).mkdir()
        with self.forbid_state_mutations():
            self.assertEqual(state.inspect_state_paths().root, str(self.home / ".naij"))
        self.assertTrue((self.home / ".nitro-cli").is_dir())

    def test_invalid_credentials_are_reported_without_exposing_contents(self) -> None:
        root = self.home / ".naij"
        root.mkdir()
        credentials = Path(state.inspect_state_paths().credentials)
        for content in ('{"ignored":"private-broken-json"', '["private-list-token"]', "null", "{}",
                        "[" * 1500 + "]" * 1500):
            with self.subTest(content=content):
                credentials.write_text(content, encoding="utf-8")
                with self.forbid_state_mutations():
                    report = diagnostics.collect_diagnostics()
                self.assertEqual(report["credentials_file"], "invalid")
                self.assertEqual(report["exit_status"], 1)
                self.assertEqual(report["api_reachability"]["authenticated"], "not tested")
                self.assertNotIn("private-", json.dumps(report))
                self.assertEqual(credentials.read_text(), content)

    def test_authentication_probe_has_its_own_status_and_never_reads_bodies(self) -> None:
        tokens = {"accessToken": FIXTURE_BEARER, "refreshToken": "opaque-refresh-fixture",
                  "api_base_url": "https://EXAMPLE.test:443/api/"}
        for status, expected, exit_status in [
            (200, "accepted", 0), (401, "rejected", 1), (403, "inconclusive", 0),
            (404, "inconclusive", 0), (302, "inconclusive", 0), (None, "inconclusive", 0),
        ]:
            with self.subTest(status=status):
                body = io.BytesIO(b"private-cookie-in-remote-error")
                head = status_response(405)
                error = HTTPError(
                    f"{BASE}/auth/antiCheat", status, "private-error", {"Location": "https://foreign.test"}, body
                )
                response = (
                    status_response(200) if status == 200 else
                    TimeoutError("private-token-in-timeout") if status is None else error
                )
                self.open.reset_mock()
                self.open.side_effect = [head, response]
                report = self.collect_with(tokens)
                self.assertEqual(report["api_reachability"], {
                    "reachable": True, "http_status": 405, "authenticated": expected,
                })
                self.assertEqual(report["credential_freshness"], {"access": "unknown", "refresh": "unknown"})
                self.assertEqual(report["manager_live"], {"status": "not installed"})
                self.assertEqual(report["exit_status"], exit_status)
                self.assertNotIn("private-", json.dumps(report))
                self.assertNotIn(FIXTURE_BEARER, json.dumps(report))
                (head_request, head_timeout), (auth_request, auth_timeout) = (
                    args for args, _ in self.open.call_args_list
                )
                self.assertEqual((head_request.get_method(), head_request.full_url, head_timeout), ("HEAD", BASE, 2))
                self.assertFalse(head_request.has_header("Authorization"))
                self.assertEqual(
                    (auth_request.get_method(), auth_request.full_url, auth_timeout),
                    ("GET", f"{BASE}/auth/antiCheat", 2),
                )
                self.assertEqual(auth_request.unredirected_hdrs.get("Authorization"), f"Bearer {FIXTURE_BEARER}")
                self.assertFalse(auth_request.has_header("Cookie"))
                if response is error:
                    self.assertTrue(body.closed)
                else:
                    body.close()

    def test_no_credentials_sent_to_unsafe_or_unscoped_endpoints(self) -> None:
        for config, saved in (
            (RuntimeConfig(BASE, False), None),
            (RuntimeConfig(BASE, False), "https://foreign.test/api"),
            (RuntimeConfig(BASE, False), "https://example.test/other"),
            (RuntimeConfig(BASE, True, "--api-url"), BASE),
            (RuntimeConfig(BASE, False, "PROXY_URL"), BASE),
            (RuntimeConfig("http://example.test/api", False, "--api-url"), "http://example.test/api"),
            (RuntimeConfig("http://127.0.0.1/api", False), "http://127.0.0.1/api"),
            (RuntimeConfig("http://127.0.0.1/api", False, "--api-url"), "http://localhost/api"),
            (RuntimeConfig("https://example.test/nitro/competitions/org/contest/proxy", False),
             "https://example.test/nitro/competitions/org/contest/proxy"),
            (RuntimeConfig(f"{BASE}?unexpected", False), BASE),
        ):
            with self.subTest(config=config, saved=saved):
                self.runtime.return_value = config
                self.open.reset_mock()
                tokens = {"access_token": FIXTURE_BEARER}
                if saved is not None:
                    tokens["api_base_url"] = saved
                report = self.collect_with(tokens)
                self.assertEqual(report["api_reachability"]["authenticated"], "not tested")
                (request, _), _ = self.open.call_args
                self.assertEqual(request.get_method(), "HEAD")
                self.assertFalse(request.has_header("Authorization"))
                self.assertEqual(self.open.call_count, 1)

    def test_scoped_explicit_loopback_can_probe(self) -> None:
        base = "http://127.0.0.1:8085/api"
        self.runtime.return_value = RuntimeConfig(base, False, "NAIJ_API_BASE_URL")
        self.open.side_effect = [status_response(200), status_response(200)]
        report = self.collect_with({"access_token": FIXTURE_BEARER, "api_base_url": base})
        self.assertEqual(report["api_source"], "NAIJ_API_BASE_URL")
        self.assertEqual(report["api_reachability"]["authenticated"], "accepted")
        self.assertEqual(report["exit_status"], 0)

    def test_unreachable_api_is_unhealthy_even_with_locally_usable_token(self) -> None:
        self.open.side_effect = OSError("private-error-url")
        report = self.collect_with({"access_token": FIXTURE_BEARER})
        self.assertEqual(report["api_reachability"], {"reachable": False, "authenticated": "not tested"})
        self.assertEqual(report["exit_status"], 1)
        self.assertNotIn("private-error-url", json.dumps(report))

    def test_bad_or_expired_access_tokens_are_not_sent(self) -> None:
        encoded = base64.urlsafe_b64encode(b'{"exp": 9}').decode("ascii").rstrip("=")
        for tokens, expected in (
            ({"refresh_token": "fixture-only"}, "missing"),
            ({"accessToken": ["fixture-only"]}, "invalid"),
            ({"access_token": "invalid header\r\nCookie: fixture-only"}, "invalid"),
            ({"accessToken": FIXTURE_BEARER, "accessTokenExp": 10}, "expired"),
            ({"access_token": f"fixture.{encoded}.fixture"}, "expired"),
        ):
            with self.subTest(expected=expected), patch.object(diagnostics.time, "time", return_value=10):
                self.open.reset_mock()
                report = self.collect_with({**tokens, "api_base_url": BASE})
                self.assertEqual(report["credential_freshness"]["access"], expected)
                self.assertEqual(report["api_reachability"]["authenticated"], "not tested")
                self.assertEqual(report["exit_status"], 1)
                self.assertEqual(self.open.call_count, 1)

    def test_freshness_keeps_expiry_hints_separate_from_server_validation(self) -> None:
        with patch.object(diagnostics.time, "time", return_value=10):
            report = self.collect_with({
                "access_token": FIXTURE_BEARER, "access_token_exp": 100,
                "refreshToken": "opaque-refresh-fixture", "refreshTokenExp": 5,
            })
        self.assertEqual(report["credential_freshness"], {"access": "unexpired", "refresh": "expired"})
        self.assertEqual(report["api_reachability"]["authenticated"], "not tested")
        self.assertEqual(report["exit_status"], 1)

    def test_secrets_are_absent_from_report_and_output(self) -> None:
        (self.home / ".naij").mkdir()
        secrets = ["private-token", "private-cookie", "private-user", "private-password",
                   "private-query", "private-fragment"]
        # Inject sensitive fixtures in memory instead of persisting clear-text
        # secrets, even in a temporary test directory.
        loaded = {"access_token": secrets[0], "cookies": secrets[1]}
        runtime = SimpleNamespace(
            api_base_url="https://private-user:private-password@example.test/api"
                         "?token=private-query#private-fragment",
            submission_proxy=False,
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(diagnostics, "runtime", return_value=runtime),
            patch.object(diagnostics, "_json_state", side_effect=lambda path: ("present", loaded) if path.name == "state.json" else ("missing", {})),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            report = diagnostics.collect_diagnostics()
        self.assertEqual(report["credentials_file"], "present")
        self.assertEqual(report["api_url"], "https://example.test/api")
        output = json.dumps(report) + stdout.getvalue() + stderr.getvalue()
        for secret in secrets:
            self.assertNotIn(secret, output)

    def test_manager_probes_require_verified_identity_and_report_health(self) -> None:
        paths = state.inspect_state_paths()
        Path(paths.root).mkdir(mode=0o700)
        manager_root = Path(paths.play_manager)
        manager_root.mkdir(mode=0o700)
        config = manager_root / "manager.json"
        config.write_text('{"bind": "127.0.0.1", "port": 51123}', encoding="utf-8")
        config.chmod(0o600)
        before = snapshot(Path(paths.root), manager_root, config)
        info = {
            "identity": "naij-play-manager", "manager_version": "3.2.0",
            "minimum_cli_version": "3.0.0", "api_version": 1,
        }
        for metadata, health, expected in (
            (info, json_response({"status": "healthy"}), "healthy"),
            (info, HTTPError("http://127.0.0.1", 503, "not healthy", {}, None), "unhealthy"),
            (info, json_response({"status": "private-unexpected-health"}), diagnostics._MANAGER_UNAVAILABLE),
            ({**info, "identity": "private-foreign-service"}, None, diagnostics._MANAGER_UNAVAILABLE),
        ):
            with self.subTest(expected=expected):
                self.open.reset_mock()
                responses = [status_response(405), json_response(metadata)]
                if health is not None:
                    responses.append(health)
                self.open.side_effect = responses
                with self.forbid_state_mutations():
                    report = self.collect_with({"access_token": FIXTURE_BEARER})
                self.assertEqual(report["manager_live"]["status"], expected)
                self.assertEqual(report["exit_status"], int(expected != "healthy"))
                self.assertNotIn("private-", json.dumps(report))
                if health is not None:
                    self.assertEqual(report["manager_live"]["identity"], "naij-play-manager")
                    self.assertEqual(report["manager_live"]["version"], "3.2.0")
                    self.assertEqual(report["manager_live"]["api_version"], 1)
                requests = [args for args, _ in self.open.call_args_list][1:]
                self.assertEqual([request.full_url for request, _ in requests], [
                    f"http://127.0.0.1:51123/nitro/api/v1/{operation}"
                    for operation in (("info", "health") if health is not None else ("info",))
                ])
                for request, timeout in requests:
                    self.assertEqual((request.get_method(), timeout), ("GET", 2))
                    self.assertFalse(request.has_header("Authorization"))
                    self.assertFalse(request.has_header("Cookie"))
                self.assertEqual(before, snapshot(Path(paths.root), manager_root, config))

    def test_container_probes_are_bounded_and_discard_output(self) -> None:
        self.which.side_effect = lambda name: f"/mock/bin/{name}"
        self.run.side_effect = [
            SimpleNamespace(returncode=0), SimpleNamespace(returncode=1),
            SimpleNamespace(returncode=0, stdout="private-custom-context\n"),
        ]
        report = diagnostics.collect_diagnostics()
        self.assertEqual(report["container_tools"], {
            "podman": "compose available", "docker": "compose unavailable"
        })
        self.assertEqual(report["docker_context"], "custom (name withheld)")
        self.assertEqual(self.run.call_args_list, [
            *[
                call([f"/mock/bin/{name}", "compose", "version"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
                for name in ("podman", "docker")
            ],
            call(["/mock/bin/docker", "context", "show"], capture_output=True,
                 timeout=2, check=False, text=True, errors="replace"),
        ])

    def test_probe_timeout_and_oserror_are_handled(self) -> None:
        self.which.side_effect = lambda name: f"/mock/bin/{name}"
        self.run.side_effect = [
            subprocess.TimeoutExpired("compose", 5), OSError("unavailable"),
            subprocess.TimeoutExpired("context", 2),
        ]
        report = diagnostics.collect_diagnostics()
        self.assertEqual(report["container_tools"], {"podman": "unavailable", "docker": "unavailable"})
        self.assertEqual(report["docker_context"], "unavailable")

    def test_missing_tools_are_not_executed(self) -> None:
        report = diagnostics.collect_diagnostics()
        self.assertEqual(report["container_tools"], {"podman": "missing", "docker": "missing"})
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
