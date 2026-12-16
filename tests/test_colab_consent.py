import asyncio
import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from nitro_ai_judge_cli.manager.colab_consent import _Consent, _save, _take_callback


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.consent = _Consent()
        self.flow = Mock()
        self.flow.authorization_url.return_value = ("https://accounts.google.com/first", "first")
        self.login = asyncio.create_task(self.consent.authorize("owner", "tab1", self.flow))
        await asyncio.wait_for(self.consent.link("owner", "tab1"), 1)

    async def test_only_one_unambiguous_callback_from_the_owner_can_exchange_a_code(self):
        attempt = self.consent.pending
        response = {"state": [b"first"], "code": [b"4/valid"]}
        self.assertFalse(attempt.complete("other", response))
        for invalid in (
            {"state": []}, {"state": [b"stale"]}, {"state": [b"first", b"first"]},
            {"code": [b""]}, {"code": [b"a", b"b"]}, {"code": [b"a\nb"]},
            {"error": [b"denied"]},
        ):
            with self.subTest(invalid=invalid):
                self.assertFalse(attempt.complete("owner", response | invalid))
        self.assertTrue(attempt.complete("owner", response))
        self.assertFalse(attempt.complete("owner", response))
        self.assertIs(await self.login, self.flow.credentials)
        self.assertEqual(self.flow.fetch_token.call_count, 1)
        self.assertEqual(self.flow.fetch_token.call_args.kwargs["code"], "4/valid")
        self.assertIsNone(self.consent.pending)

    async def test_waiting_tab_never_gets_another_tabs_link_or_denial(self):
        next_link = asyncio.create_task(self.consent.link("owner", "tab2"))
        self.assertEqual(await asyncio.wait_for(self.consent.link("owner", "tab1"), 1),
                         "https://accounts.google.com/first")
        self.assertTrue(self.consent.pending.complete("owner", {
            "state": [b"first"], "error": [b"access_denied"],
        }))
        self.assertIsNone(await self.login)
        self.flow.fetch_token.assert_not_called()
        self.flow.authorization_url.return_value = ("https://accounts.google.com/second", "second")
        login = asyncio.create_task(self.consent.authorize("owner", "tab2", self.flow))
        self.assertEqual(await asyncio.wait_for(next_link, 1), "https://accounts.google.com/second")
        attempt = self.consent.pending
        self.assertFalse(attempt.complete("owner", {"state": [b"first"], "code": [b"late"]}))
        self.assertTrue(attempt.complete("owner", {"state": [b"second"], "code": [b"ok"]}))
        await login
        self.assertEqual(self.flow.fetch_token.call_args.kwargs["code"], "ok")

    async def test_abandoned_login_rejects_late_callback(self):
        attempt = self.consent.pending
        self.login.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.login
        self.assertIsNone(self.consent.pending)
        self.assertFalse(attempt.complete("owner", {"state": [b"first"], "code": [b"late"]}))
        self.flow.fetch_token.assert_not_called()


class ConsentPrivacyTests(unittest.TestCase):
    def test_request_has_no_callback_secrets_left_for_auth_or_access_logs(self):
        query = "state=nonce&code=secret&token=untrusted"
        args = {"code": [b"secret"], "state": [b"nonce"], "token": [b"untrusted"]}
        request = SimpleNamespace(
            path="/lab/callback", uri="/lab/callback?" + query, query=query,
            arguments=args, query_arguments=args, headers={"Referer": "https://example.org/?" + query},
        )
        response = _take_callback(request)
        self.assertEqual(response, {"code": [b"secret"], "state": [b"nonce"]})
        for value in ("secret", "nonce", "untrusted"):
            self.assertNotIn(value, repr(vars(request)))


@unittest.skipUnless(os.open in os.supports_dir_fd, "The notebook uses POSIX directory descriptors")
class CredentialFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = os.open(tmp.name, os.O_DIRECTORY)
        self.addCleanup(os.close, self.directory)
        self.destination = Path(tmp.name) / "google-credentials.json"
        self.data = {"client_id": "client", "client_secret": "app", "refresh_token": "renew"}
        self.credentials = SimpleNamespace(to_json=lambda: json.dumps(self.data))

    def test_renewable_credentials_replace_the_link_not_its_target(self):
        target = self.destination.with_name("other")
        target.write_text("unrelated")
        self.destination.symlink_to(target)
        _save(self.directory, self.destination.name, self.credentials)
        self.assertEqual(target.read_text(), "unrelated")
        self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.destination.read_text()), self.data | {"type": "authorized_user"})

    def test_no_refresh_token_preserves_previous_sign_in(self):
        self.destination.write_text("previous")
        self.data["refresh_token"] = None
        with self.assertRaises(ValueError):
            _save(self.directory, self.destination.name, self.credentials)
        self.assertEqual(self.destination.read_text(), "previous")

    def test_replace_failure_removes_private_temporary_file(self):
        self.destination.mkdir()
        with self.assertRaises(OSError):
            _save(self.directory, self.destination.name, self.credentials)
        self.assertEqual(list(self.destination.parent.iterdir()), [self.destination])
