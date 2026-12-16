"""Google installed-app sign-in inside Play's authenticated JupyterLab server."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from importlib.resources import files
import json
import logging
import os
from pathlib import Path
import re
import secrets


_REQUEST = "X-Naij-Colab-Login"


@dataclass(repr=False)
class _Attempt:
    owner: str
    request_id: str
    url: str
    state: bytes
    code: asyncio.Future

    def matches(self, owner, request_id):
        return self.owner == owner and self.request_id == request_id and not self.code.done()

    def complete(self, owner, arguments):
        # Tornado keeps duplicate query values. Never pick one from an ambiguous response.
        states = arguments.get("state", [])
        if (owner != self.owner or self.code.done() or len(states) != 1
                or not secrets.compare_digest(states[0], self.state)):
            return False
        codes = arguments.get("code", [])
        errors = arguments.get("error", [])
        if len(codes) == 1 and re.fullmatch(rb"[\x21-\x7e]+", codes[0]) and not errors:
            self.code.set_result(codes[0].decode("ascii"))
        elif len(errors) == 1 and errors[0] and not codes:
            self.code.set_result(None)
        else:
            return False
        return True


class _Consent:
    """One provider, serialized by RuntimeManager.account and Provider.changing_account."""

    def __init__(self):
        self.pending = None
        self.ready = asyncio.Condition()

    async def authorize(self, owner, request_id, flow):
        url, state = flow.authorization_url(prompt="consent select_account")
        code = asyncio.get_running_loop().create_future()
        async with self.ready:
            self.pending = _Attempt(owner, request_id, url, state.encode("ascii"), code)
            self.ready.notify_all()
        try:
            value = await asyncio.wait_for(code, 300)
        finally:
            self.pending = None
        if value is None:
            return None
        # Validate state ourselves and give OAuthlib only the code, not an HTTP
        # callback URL. The worker must not be able to save after a timeout.
        await asyncio.wait_for(asyncio.to_thread(flow.fetch_token, code=value, timeout=15), 20)
        return flow.credentials

    async def link(self, owner, request_id):
        # The browser sends the extension POST and the link request together.
        # Either can arrive first. Never return another tab's pending URL.
        def current_url():
            if self.pending and self.pending.matches(owner, request_id):
                return self.pending.url

        async with self.ready:
            return await asyncio.wait_for(self.ready.wait_for(current_url), 10)


def _save(directory, filename, credentials):
    data = json.loads(credentials.to_json())
    if not all(isinstance(data.get(key), str) and data[key]
               for key in ("refresh_token", "client_id", "client_secret")):
        raise ValueError("Google did not grant renewable access")
    data["type"] = "authorized_user"
    temporary = ".oauth-" + secrets.token_hex(16)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out)
        os.replace(temporary, filename, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        os.unlink(temporary, dir_fd=directory)
        raise


def _take_callback(request):
    # Strip secrets before even Jupyter's authentication errors and access logs.
    arguments = request.query_arguments
    request.uri = request.path
    request.query = ""
    request.arguments = {}
    request.query_arguments = {}
    request.headers.pop("Referer", None)
    return {key: arguments[key] for key in ("state", "code", "error") if key in arguments}


def _install_script(env):
    from jinja2 import ChoiceLoader, DictLoader

    index = env.loader.get_source(env, "index.html")[0]
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    before, end, after = index.partition("</head>")
    if not end:
        raise RuntimeError("Cannot install Play's Google sign-in in this JupyterLab template")
    # The pinned Lab bundle is deferred. Install the hook before it captures fetch.
    page = before + "<script>" + script + "</script>" + end + after
    env.loader = ChoiceLoader([DictLoader({"index.html": page}), env.loader])


def install(serverapp, access, origin):
    """Adapt this provider only; the extension still owns login, locks and notifications."""
    from colab_cli.auth import InstalledAppFlow, PUBLIC_SCOPES
    from jupyter_server.auth.decorator import authorized
    from jupyter_server.base.call_context import CallContext
    from jupyter_server.base.handlers import APIHandler
    from jupyter_server.utils import url_path_join
    from jupyterlab_colab.errors import UserError
    from jupyterlab_colab.grants import account_storage
    from tornado import web

    app = serverapp.web_app
    prefix = url_path_join(app.settings["base_url"], "api/jupyterlab-colab/oauth")
    callback = prefix + "/callback"
    client = json.loads(files("colab_cli").joinpath("oauth_config.json").read_text(encoding="utf-8"))
    provider = access.manager.provider
    consent = _Consent()
    # requests-oauthlib logs state, token POST bodies and token responses at DEBUG.
    logger = logging.getLogger("requests_oauthlib.oauth2_session")
    logger.setLevel(max(logger.getEffectiveLevel(), logging.INFO))

    async def login():
        handler = CallContext.get(CallContext.JUPYTER_HANDLER)
        request_id = handler.request.headers.get(_REQUEST)
        if not request_id:
            raise UserError("Reload JupyterLab and select Colab: Sign In again.")
        try:
            flow = InstalledAppFlow.from_client_config(client, PUBLIC_SCOPES, autogenerate_code_verifier=True)
            flow.redirect_uri = origin + callback
            credentials = await consent.authorize(access.owner, request_id, flow)
            if credentials is not None:
                with account_storage(provider.credentials.parent) as directory:
                    _save(directory, provider.credentials.name, credentials)
                if not provider.signed_in():
                    raise ValueError("Invalid Colab credentials")
                return
        except Exception:
            # Third-party OAuth exceptions can include a code or a token response.
            raise UserError("Google sign-in did not complete. Select Colab: Sign In to retry.") from None
        raise UserError("Google sign-in was canceled or did not grant access. Select Colab: Sign In to retry.")

    class OAuth(APIHandler):
        def initialize(self):
            if self.request.path == callback:
                self.oauth_arguments = _take_callback(self.request)
            self.set_header("Cache-Control", "no-store")
            self.set_header("Referrer-Policy", "no-referrer")

        @web.authenticated
        @authorized(action="execute", resource="kernels")
        async def post(self, action):
            if not self.token_authenticated and self.settings.get("disable_check_xsrf"):
                web.RequestHandler.check_xsrf_cookie(self)
            access.require_owner(self)
            owner = self.current_user.username
            request_id = self.request.headers.get(_REQUEST)
            if not request_id:
                raise web.HTTPError(400)
            if action == "consent":
                try:
                    url = await consent.link(owner, request_id)
                except asyncio.TimeoutError:
                    # Another account action can still hold the extension's lock.
                    self.set_status(204)
                    self.finish()
                else:
                    self.finish({"url": url})
            elif action == "cancel":
                if consent.pending and consent.pending.matches(owner, request_id):
                    consent.pending.code.set_result(None)
                self.finish({})
            else:
                raise web.HTTPError(405)

        @web.authenticated
        @authorized(action="execute", resource="kernels")
        def get(self, action):
            access.require_owner(self)
            if action == "callback":
                if not consent.pending or not consent.pending.complete(self.current_user.username, self.oauth_arguments):
                    raise web.HTTPError(400, "Invalid or expired Google sign-in. Return to JupyterLab to retry.")
                self.redirect(prefix + "/finished", status=303)
            elif action == "finished":
                self.finish(
                    "You can close this tab. Return to JupyterLab for the Google sign-in result.",
                    set_content_type="text/plain; charset=UTF-8",
                )
            else:
                raise web.HTTPError(405)

    _install_script(app.settings["lab_jinja2_env"])
    app.add_handlers(".*$", [(re.escape(prefix) + "/(consent|cancel|callback|finished)", OAuth)])
    provider.login = login
