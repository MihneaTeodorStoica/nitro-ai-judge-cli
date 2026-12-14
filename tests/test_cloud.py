from __future__ import annotations

import base64
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nitro_ai_judge_cli import api, cloud, config, state  # noqa: E402


FORM = b'<form method="post"><input name="username"><input type="password" name="password">%s</form>'
SESSION = "notebook-session|only-this-cookie+"
PASSWORD = "a+b & p\u00e4ssword"


def _jwt(subject: str | int, signature: str, **claims: object) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"sub": subject, **claims}).encode()).rstrip(b"=")
    return "eyJhbGciOiJIUzI1NiJ9." + payload.decode() + "." + signature


JUDGE_TOKEN = _jwt("73", "judge-secret")
NOTEBOOK_TOKEN = _jwt("73", "notebook-secret")


class _Endpoint:
    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], tuple[int, bytes, list[tuple[str, str]]]] = {}
        self.requests: list[tuple[str, str, dict[str, str], bytes]] = []
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def handle_request(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                headers = {key.lower(): value for key, value in self.headers.items()}
                endpoint.requests.append((self.command, self.path, headers, body))
                status, payload, response_headers = endpoint.routes.get((self.command, self.path), (404, b"", []))
                self.send_response(status)
                for name, value in response_headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if payload:
                    self.wfile.write(payload)

            do_GET = do_POST = handle_request

            def log_message(self, fmt: str, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()

    def reply(
        self, method: str, path: str, status: int, body: bytes = b"", *, headers: tuple[tuple[str, str], ...] = ()
    ) -> None:
        self.routes[method, path] = status, body, list(headers)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def calls(self) -> list[tuple[str, str]]:
        return [(method, path) for method, path, _, _ in self.requests]


class CloudTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enter_temp_state()
        self.session_file = Path(directory, "cloud-session.json")

    def enter_temp_state(self) -> str:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for name, value in (("_cli_state_dir", directory.name), ("_cached_key", None), ("_cached_paths", None)):
            patcher = patch.object(state, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return directory.name

    def endpoint(self) -> _Endpoint:
        endpoint = _Endpoint()
        self.addCleanup(endpoint.close)
        return endpoint

    def notebook(
        self, server: _Endpoint, path: str, proxy: str, *, login_cookie: str | None = None
    ) -> None:
        server.reply("GET", path + "/login", 200, FORM % b"")
        server.reply("POST", path + "/login", 302, headers=(
            ("Location", path + "/"),
            ("Set-Cookie", login_cookie or f"jupyter_login={SESSION}; Path={path}/; HttpOnly"),
        ))
        server.reply("GET", path + "/judge-config", 200, json.dumps({
            "proxyUrl": proxy, "accessToken": NOTEBOOK_TOKEN,
        }).encode())

    def signed_in(self, server: _Endpoint, path: str = "/workspace") -> cloud.CloudPair:
        proxy_url = server.url + "/cloud-proxy"
        self.notebook(server, path, proxy_url)
        pair = cloud.validate_pair(server.url + path, proxy_url)
        cloud.sign_in(pair, "alice", PASSWORD, JUDGE_TOKEN)
        return pair

    def test_explicit_login_uses_managed_paths_xsrf_and_a_dedicated_cookie(self) -> None:
        server = self.endpoint()
        prefix = "/nitro/competitions/league/round-1"
        notebook_path, proxy_path = prefix + "/jupyter", prefix + "/proxy"
        proxy, notebook = server.url + proxy_path, server.url + notebook_path
        server.reply("POST", proxy_path + "/auth/login", 200, json.dumps({
            "accessToken": JUDGE_TOKEN, "refreshToken": "judge-refresh-secret",
        }).encode(), headers=(("x-username", "alice"), ("x-user-roles", "user")))
        self.notebook(server, notebook_path, proxy_path + "/")
        server.reply("GET", notebook_path + "/login", 200, FORM % b'<input type="hidden" name="_xsrf" value="2|masked|form">', headers=(
            ("Set-Cookie", f"_xsrf=2|masked|cookie; Path={notebook_path}/"),
        ))
        server.reply("POST", notebook_path + "/login", 302, headers=(
            ("Location", notebook_path + "/"),
            ("Set-Cookie", f'jupyter_login="{SESSION}"; HttpOnly; Path={prefix}/; Max-Age=600; Expires=Sat, 01 Jan 2000 00:00:00 GMT'),
            ("set-cookie", "oauth_tokens=legacy-oauth-secret; Path=/"),
            ("Set-Cookie", f"_xsrf=rotated-xsrf-secret; Path={notebook_path}/"),
        ))

        output = io.StringIO()
        runtime = config.RuntimeConfig(proxy + "/", True, "PROXY_URL")
        with patch.object(config, "_runtime", runtime), contextlib.redirect_stdout(output):
            self.assertEqual(api.cmd_login("alice@example.test", PASSWORD, jupyter_url=notebook + "/"), 0)
        self.assertIn("Login OK | user=alice", output.getvalue())
        self.assertEqual(server.calls(), [
            ("POST", proxy_path + "/auth/login"), ("GET", notebook_path + "/login"),
            ("POST", notebook_path + "/login"), ("GET", notebook_path + "/judge-config"),
        ])
        _, _, judge_headers, judge_form = server.requests[0]
        self.assertEqual(judge_headers["origin"], server.url)
        self.assertNotIn("cookie", judge_headers)
        password_digest = base64.b64encode(hashlib.sha256(PASSWORD.encode()).digest()).decode()
        self.assertEqual(parse_qs(judge_form.decode()), {
            "username": ["alice@example.test"], "password": [password_digest],
        })
        self.assertNotIn("cookie", server.requests[1][2])
        _, _, login_headers, form = server.requests[2]
        self.assertEqual(login_headers["origin"], server.url)
        self.assertEqual(login_headers["content-type"], "application/x-www-form-urlencoded")
        self.assertEqual(login_headers["cookie"], "_xsrf=2|masked|cookie")
        self.assertEqual(parse_qs(form.decode()), {
            "username": ["alice"], "password": [PASSWORD], "_xsrf": ["2|masked|form"],
        })
        self.assertNotIn("authorization", login_headers)
        config_headers = server.requests[3][2]
        self.assertEqual(config_headers["cookie"], f"jupyter_login={SESSION}")
        self.assertNotIn("authorization", config_headers)

        self.assertIsNotNone(session := cloud.load_session(proxy + "/", "alice"))
        assert session is not None
        self.assertEqual(session.pair.notebook_url, notebook)
        self.assertEqual(session.workspace, "/home/jovyan")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.session_file.stat().st_mode), 0o600)
        saved = self.session_file.read_text()
        for secret in (JUDGE_TOKEN, NOTEBOOK_TOKEN, "judge-refresh-secret", "legacy-oauth-secret", "rotated-xsrf-secret", PASSWORD):
            self.assertNotIn(secret, saved)
            self.assertNotIn(secret, output.getvalue())
        judge_state = Path(state.resolve_state_paths().credentials).read_text()
        self.assertNotIn(SESSION, judge_state)
        self.assertNotIn(NOTEBOOK_TOKEN, judge_state)
        self.assertNotIn(SESSION, repr(session))

        rotated = _jwt("73", "rotated-judge-secret")
        server.reply("POST", proxy_path + "/auth/refreshToken", 200, json.dumps({
            "accessToken": rotated, "refreshToken": "rotated-refresh-secret",
        }).encode())
        with patch.object(config, "_runtime", runtime):
            self.assertEqual(api.refresh_saved_tokens(state.load_state() or {})["access_token"], rotated)
        _, _, refresh_headers, refresh_form = server.requests[-1]
        self.assertEqual(refresh_headers["origin"], server.url)
        self.assertEqual(parse_qs(refresh_form.decode()), {"refreshToken": ["judge-refresh-secret"]})
        self.assertNotIn("cookie", refresh_headers)
        cloud.revalidate_session(session, rotated)
        self.assertEqual(server.requests[-1][2]["cookie"], f"jupyter_login={SESSION}")

    def test_split_loopback_ports_use_the_explicit_proxy_and_cookie_default_path(self) -> None:
        notebook, proxy = self.endpoint(), self.endpoint()
        pair = cloud.validate_pair(notebook.url + "/users/alice/", proxy.url + "/")
        self.notebook(notebook, "/users/alice", proxy.url + "/", login_cookie=f"jupyter_login={SESSION}; HttpOnly")
        cloud.sign_in(pair, "alice", PASSWORD, JUDGE_TOKEN)
        self.assertIsNotNone(cloud.load_session(proxy.url, "alice"))
        self.assertEqual(notebook.requests[-1][2]["cookie"], f"jupyter_login={SESSION}")
        self.assertEqual(proxy.requests, [])

    def test_pair_validation_and_sign_in_guidance_do_not_disclose_url_secrets(self) -> None:
        https_pair = cloud.validate_pair("HTTPS://NB.example:443/jupyter/", "https://px.example/proxy/")
        self.assertEqual(https_pair, cloud.CloudPair("https://nb.example/jupyter", "https://px.example/proxy"))
        for notebook, proxy in (
            ("http://nb.example", "http://nb.example:9000"),
            ("http://localhost:8888", "http://127.0.0.1:9000"),
            ("https://nb.example", "http://nb.example:9000"),
            ("https://SECRET@nb.example", "https://px.example"),
            ("https://nb.example", "https://px.example?password=SECRET"),
            ("https://nb.example/#SECRET", "https://px.example"),
            ("https://nb.example/w/%2e%2e/jupyter", "https://px.example"),
            ("https://nb.example/nitro/competitions/org/a/jupyter", "https://nb.example/nitro/competitions/org/b/proxy"),
            ("https://nb.example/nitro/competitions/org/a/jupyter", "https://nb.example:8443/nitro/competitions/org/a/proxy"),
            ("https://nb.example/%6eitro/competitions/org/a/jupyter", "https://px.example"),
        ):
            with self.subTest(notebook=notebook, proxy=proxy), self.assertRaises(cloud.CloudSessionRequired) as error:
                cloud.validate_pair(notebook, proxy)
            self.assertNotIn("SECRET", str(error.exception))
            self.assertIn("--jupyter-url 'NOTEBOOK_BASE'", str(error.exception))
        command = cloud.sign_in_command("https://px.example/it's;safe", "https://nb.example/$work")
        self.assertEqual(shlex.split(command), [
            "naij", "--api-url", "https://px.example/it's;safe", "--submission-proxy", "login", "--jupyter-url",
            "https://nb.example/$work",
        ])
        self.assertIn("--jupyter-url 'NOTEBOOK_BASE'", cloud.sign_in_command("https://px.example"))

    def test_invalid_opt_in_never_prompts_or_sends_judge_credentials(self) -> None:
        for runtime, notebook in (
            (config.RuntimeConfig(config.DEFAULT_API_BASE_URL, True, "default"), "https://nb.example"),
            (config.RuntimeConfig("https://px.example", False), "https://nb.example"),
            (config.RuntimeConfig("https://px.example", True), "https://alice:SECRET@nb.example"),
        ):
            with (
                self.subTest(runtime=runtime),
                patch.object(config, "_runtime", runtime),
                patch.object(api, "do_login") as judge,
                patch.object(api.getpass, "getpass") as prompt,
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(api.cmd_login("alice", None, jupyter_url=notebook), 1)
            judge.assert_not_called()
            prompt.assert_not_called()
            self.assertNotIn("SECRET", output.getvalue())

    def test_refusal_and_redirects_do_not_replay_notebook_credentials(self) -> None:
        server, foreign = self.endpoint(), self.endpoint()
        pair = cloud.validate_pair(server.url + "/workspace", server.url + "/proxy")
        path = "/workspace/login"
        for method, status, headers, body in (
            ("GET", 302, (("Location", foreign.url + "/sso"),), b""),
            ("GET", 200, (), f'<form method="post" action="{foreign.url}/sso"><input name="username"><input name="password"></form>'.encode()),
            ("GET", 200, (), b"<![not-a-form]>"),
            ("POST", 401, (), (PASSWORD + " notebook-error-secret").encode()),
            ("POST", 302, (("Location", foreign.url + "/capture"),), b""),
            ("POST", 307, (("Location", "/workspace/"),), b""),
            ("POST", 302, (("Location", foreign.url + "/capture"), ("location", "/workspace/")), b""),
        ):
            with self.subTest(method=method, status=status, headers=headers):
                server.requests.clear()
                self.notebook(server, "/workspace", pair.proxy_url)
                server.reply(method, path, status, body, headers=headers)
                with self.assertRaises(cloud.CloudSessionRequired) as error:
                    cloud.sign_in(pair, "alice", PASSWORD, JUDGE_TOKEN)
                self.assertEqual(server.calls(), [("GET", path)] + ([("POST", path)] if method == "POST" else []))
                self.assertIn(cloud.sign_in_command(pair.proxy_url, pair.notebook_url), str(error.exception))
                self.assertNotIn(PASSWORD, str(error.exception))
                self.assertNotIn("notebook-error-secret", str(error.exception))
                self.assertFalse(self.session_file.exists())
        self.assertEqual(foreign.requests, [])

    def test_ambiguous_expired_or_out_of_scope_cookies_never_reach_judge_config(self) -> None:
        server = self.endpoint()
        pair = cloud.validate_pair(server.url + "/workspace", server.url + "/proxy")
        self.notebook(server, "/workspace", pair.proxy_url)
        for cookies in (
            ("oauth_tokens=extra-secret; Path=/workspace/",),
            ("jupyter_login=first; Path=/workspace/", "jupyter_login=second; Path=/workspace/"),
            ("jupyter_login=first; Path=/workspace/, jupyter_login=second; Path=/workspace/",),
            ("jupyter_login=extra-secret; Path=/workspace-extra/",),
            ("jupyter_login=extra-secret; Path=/workspace/; Domain=other.example",),
            ("jupyter_login=extra-secret; Path=/workspace/; Secure",),
            ("jupyter_login=extra-secret; Path=/workspace/; Max-Age=0; Expires=Fri, 01 Jan 2100 00:00:00 GMT",),
            ("jupyter_login=extra-secret; Path=/workspace/; Expires=Sat, 01 Jan 2000 00:00:00 GMT",),
            ('jupyter_login="extra-secret;embedded"; Path=/workspace/',),
        ):
            with self.subTest(cookies=cookies):
                server.requests.clear()
                server.reply("POST", "/workspace/login", 302, headers=(
                    ("Location", "/workspace/"), *(("Set-Cookie", cookie) for cookie in cookies),
                ))
                with self.assertRaises(cloud.CloudSessionRequired) as error:
                    cloud.sign_in(pair, "alice", PASSWORD, JUDGE_TOKEN)
                self.assertNotIn("extra-secret", str(error.exception))
                self.assertEqual(server.calls(), [("GET", "/workspace/login"), ("POST", "/workspace/login")])
                self.assertFalse(self.session_file.exists())

    def test_judge_config_must_name_the_paired_proxy_and_authenticated_subject(self) -> None:
        server = self.endpoint()
        pair = cloud.validate_pair(server.url + "/workspace", server.url + "/proxy")
        self.notebook(server, "/workspace", pair.proxy_url)
        for proxy, token in (
            ("https://other.example/proxy", NOTEBOOK_TOKEN), ("/other-proxy", NOTEBOOK_TOKEN),
            (pair.proxy_url, ""), (pair.proxy_url, _jwt("other-account", "secret")),
            (pair.proxy_url, _jwt(73, "secret")), (pair.proxy_url, _jwt("73", "secret", exp=1)),
        ):
            with self.subTest(proxy=proxy, subject_matches=token == NOTEBOOK_TOKEN):
                server.reply("GET", "/workspace/judge-config", 200, json.dumps({"proxyUrl": proxy, "accessToken": token}).encode())
                with self.assertRaises(cloud.CloudSessionRequired) as error:
                    cloud.sign_in(pair, "alice", PASSWORD, JUDGE_TOKEN)
                self.assertNotIn(SESSION, str(error.exception))
                if token:
                    self.assertNotIn(token, str(error.exception))
                self.assertFalse(self.session_file.exists())

    def test_saved_session_failure_is_distinct_from_no_session(self) -> None:
        server = self.endpoint()
        self.assertIsNone(cloud.load_session(server.url + "/proxy", "alice"))
        pair = self.signed_in(server)
        for proxy, owner, message in (
            (pair.proxy_url + "/other", "alice", "different proxy"), (pair.proxy_url, "bob", "different Judge account"),
        ):
            with self.subTest(proxy=proxy, owner=owner), self.assertRaisesRegex(cloud.CloudSessionRequired, message):
                cloud.load_session(proxy, owner)
        if os.name != "nt":
            self.session_file.chmod(0o644)
            with self.assertRaisesRegex(cloud.CloudSessionRequired, "not private"):
                cloud.load_session(pair.proxy_url, "alice")
            self.session_file.chmod(0o600)
        data = json.loads(self.session_file.read_text())
        state.atomic_write(str(self.session_file), json.dumps({**data, "expires_at": 1}).encode())
        with self.assertRaisesRegex(cloud.CloudSessionRequired, "has expired") as error:
            cloud.load_session(pair.proxy_url, "alice")
        self.assertIn(cloud.sign_in_command(pair.proxy_url, pair.notebook_url), str(error.exception))
        state.atomic_write(str(self.session_file), b'{"cookie":"private-secret","cookie":')
        with self.assertRaisesRegex(cloud.CloudSessionRequired, "unreadable, invalid") as error:
            cloud.load_session(pair.proxy_url, "alice")
        self.assertNotIn("private-secret", str(error.exception))
        cloud.clear_session()
        self.assertIsNone(cloud.load_session(pair.proxy_url, "alice"))

    def test_revalidation_of_a_lost_session_never_follows_the_login_redirect(self) -> None:
        server = self.endpoint()
        pair = self.signed_in(server)
        session = cloud.load_session(pair.proxy_url, "alice")
        assert session is not None
        server.requests.clear()
        with self.assertRaisesRegex(cloud.CloudSessionRequired, "current Judge token"):
            cloud.revalidate_session(session, _jwt("other-account", "secret"))
        self.assertEqual(server.requests, [])
        server.reply("GET", "/workspace/judge-config", 302, headers=(("Location", "/workspace/login"),))
        with self.assertRaisesRegex(cloud.CloudSessionRequired, "redirected the session"):
            cloud.revalidate_session(session, JUDGE_TOKEN)
        self.assertEqual(server.calls(), [("GET", "/workspace/judge-config")])

    def test_saved_judge_identity_change_clears_the_cloud_session(self) -> None:
        server = self.endpoint()
        pair = self.signed_in(server)
        api.save_token_state({"accessToken": _jwt("73", "rotated-secret")}, "alice", api_base_url=pair.proxy_url)
        self.assertIsNotNone(cloud.load_session(pair.proxy_url, "alice"))
        api.save_token_state({"accessToken": _jwt("87", "changed-secret")}, "alice", api_base_url=pair.proxy_url)
        self.assertIsNone(cloud.load_session(pair.proxy_url, "alice"))


if __name__ == "__main__":
    unittest.main()
