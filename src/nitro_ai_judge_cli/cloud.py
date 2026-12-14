"""Explicit, notebook-backed authentication for Contestant Cloud submissions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import os
import re
import shlex
import stat
import time
from typing import Any, ClassVar
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

from . import api, state

_COOKIE_NAME = "jupyter_login"
_COOKIE_VALUE = re.compile(r"[!\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]{1,4096}")
_STATE_LIMIT = 64 * 1024
_SESSION_LIFETIME = 24 * 60 * 60  # Local limit when Jupyter sets a session-only cookie.
_INFINITY = float("inf")
_MANAGED_PREFIX = "/nitro/competitions"
_MANAGED_PATH = re.compile(r"(/nitro/competitions/[^/]+/[^/]+)/(jupyter|proxy)")
_AUTHORITY = re.compile(r"(?:[a-zA-Z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]+)?")
_PATH = re.compile(r"(?:[A-Za-z0-9._~!$&'()*+,;=:@/-]|%[0-9A-Fa-f]{2})*")
_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class CloudSessionRequired(RuntimeError):
    """The configured Cloud integration needs an explicit Jupyter sign-in."""


@dataclass(frozen=True)
class CloudPair:
    notebook_url: str
    proxy_url: str


@dataclass(frozen=True)
class CloudSession:
    pair: CloudPair
    owner: str
    expires_at: float
    _subject: str | int = field(repr=False)
    _cookie: str = field(repr=False)
    workspace: ClassVar[str] = "/home/jovyan"

    @property
    def cookie_header(self) -> str:
        return f"{_COOKIE_NAME}={self._cookie}"


def _url_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and not any(
        char in "?#\\" or char.isspace() or ord(char) < 32 or ord(char) == 127
        for char in value
    )


def _normalize_escape(match: re.Match[str]) -> str:
    escaped = match[0]
    byte = int(escaped[1:], 16)
    if byte < 32 or byte in b"\x7f/\\%?#":
        raise ValueError("unsafe URL path escape")
    char = chr(byte)
    return char if char.isascii() and (char.isalnum() or char in "-._~") else escaped.upper()


def _base(url: Any) -> str:
    if not _url_text(url):
        raise ValueError("invalid Cloud endpoint URL")
    parsed = urlsplit(url)
    if (
        not _AUTHORITY.fullmatch(parsed.netloc)
        or parsed.port == 0
        or not _PATH.fullmatch(parsed.path)
    ):
        raise ValueError("invalid Cloud endpoint URL")
    base = api.normalized_api_base(url)
    if base is None:
        raise ValueError("invalid Cloud endpoint URL")
    path = re.sub(r"%[0-9A-Fa-f]{2}", _normalize_escape, parsed.path)
    if "//" in path or any(segment in {".", ".."} for segment in path.split("/")):
        raise ValueError("invalid Cloud endpoint path")
    normalized = urlsplit(base)
    return urlunsplit((normalized.scheme, normalized.netloc, path.rstrip("/"), "", ""))


def _managed_path(path: str) -> tuple[str, str] | None:
    if path == _MANAGED_PREFIX or path.startswith(_MANAGED_PREFIX + "/"):
        match = _MANAGED_PATH.fullmatch(path)
        if match is None:
            raise ValueError("invalid managed Cloud endpoint path")
        return match[1], match[2]
    return None


def _pair(notebook_url: Any, proxy_url: Any) -> CloudPair:
    notebook, proxy = _base(notebook_url), _base(proxy_url)
    notebook_parts, proxy_parts = urlsplit(notebook), urlsplit(proxy)
    if "http" in (notebook_parts.scheme, proxy_parts.scheme) and not (
        notebook_parts.hostname == proxy_parts.hostname
        and api.is_loopback_host(notebook_parts.hostname)
    ):
        raise ValueError("plaintext Cloud endpoints must share a loopback host")
    notebook_path, proxy_path = _managed_path(notebook_parts.path), _managed_path(proxy_parts.path)
    if notebook_path is not None or proxy_path is not None:
        if (
            notebook_path is None or proxy_path != (notebook_path[0], "proxy")
            or notebook_path[1] != "jupyter"
            or (notebook_parts.scheme, notebook_parts.netloc) != (proxy_parts.scheme, proxy_parts.netloc)
        ):
            raise ValueError("managed notebook and proxy endpoints must share one competition and origin")
    return CloudPair(notebook, proxy)


def sign_in_command(proxy_url: str, jupyter_url: str | None = None) -> str:
    """Return an exact command for a trusted pair, or instructions to supply one."""
    proxy_arg, notebook_arg = "'PROXY'", "'NOTEBOOK_BASE'"
    try:
        proxy = _base(proxy_url)
        parts = urlsplit(proxy)
        managed = _managed_path(parts.path)
        if (parts.scheme == "https" or api.is_loopback_host(parts.hostname)) and (
            managed is None or managed[1] == "proxy"
        ):
            proxy_arg = shlex.quote(proxy)
            if jupyter_url is not None:
                notebook_arg = shlex.quote(_pair(jupyter_url, proxy).notebook_url)
    except ValueError:
        pass
    return f"naij --api-url {proxy_arg} --submission-proxy login --jupyter-url {notebook_arg}"


def validate_pair(jupyter_url: str, proxy_url: str) -> CloudPair:
    try:
        return _pair(jupyter_url, proxy_url)
    except ValueError:
        raise CloudSessionRequired(
            "Use trusted HTTPS notebook and proxy URLs, or the same loopback host for local Play. "
            "Managed URLs must belong to the same competition and origin. Run "
            + sign_in_command(proxy_url)
        ) from None


def relay_origin(proxy_url: str) -> str | None:
    """Return the Origin required by local Play for a managed proxy mutation."""
    try:
        parts = urlsplit(_base(proxy_url))
        managed = _managed_path(parts.path)
    except ValueError:
        return None
    if managed is None or managed[1] != "proxy":
        return None
    if parts.scheme != "https" and not api.is_loopback_host(parts.hostname):
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _reference(value: Any, base: str) -> str | None:
    if not _url_text(value) or value.startswith("//"):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme and not parts.netloc:
            return None
        return _base(urljoin(base, value))
    except ValueError:
        return None


def _required(pair: CloudPair, reason: str) -> CloudSessionRequired:
    return CloudSessionRequired(f"{reason} Run {sign_in_command(pair.proxy_url, pair.notebook_url)}")


def _valid_cookie(value: Any) -> bool:
    return isinstance(value, str) and _COOKIE_VALUE.fullmatch(value) is not None


class _LoginForm(HTMLParser):
    def __init__(self, login_url: str) -> None:
        super().__init__()
        self.login_url = login_url
        self.found = False
        self.xsrf: str | None = None
        self._fields: dict[str, str | None] | None = None

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        if tag == "form":
            if self._fields is not None:
                raise ValueError("nested login form")
            attrs = dict(attributes)
            if (attrs.get("method") or "").lower() == "post" and (
                not attrs.get("action") or _reference(attrs["action"], self.login_url) == self.login_url
            ):
                self._fields = {}
        elif tag == "input" and self._fields is not None:
            attrs = dict(attributes)
            name = attrs.get("name")
            if name in ("username", "password", "_xsrf"):
                if name in self._fields:
                    raise ValueError("duplicate login form field")
                self._fields[name] = attrs.get("value")

    def handle_endtag(self, tag: str) -> None:
        if tag != "form" or self._fields is None:
            return
        fields, self._fields = self._fields, None
        if "username" not in fields or "password" not in fields:
            return
        if self.found or ("_xsrf" in fields and not _valid_cookie(fields["_xsrf"])):
            raise ValueError("invalid login form")
        self.found = True
        self.xsrf = fields.get("_xsrf")


def _cookie(
    headers: list[str], name: str, source_url: str, target_url: str
) -> tuple[str, float, bool] | None:
    # Expires contains a comma, so do not join or split headers on commas.
    # Reject duplicate assignments, including ones hidden in a combined header.
    assignment = re.compile(rf"(?:^|[;,])\s*{name}\s*=")
    encoded = None
    for header in headers:
        match = assignment.search(header)
        if match is None:
            continue
        if match.start() != 0 or assignment.search(header, match.end()) or encoded is not None:
            raise ValueError("ambiguous cookie")
        encoded = header[match.end():]
    if encoded is None:
        return None
    value, *attributes = encoded.split(";")
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not _valid_cookie(value):
        raise ValueError("invalid cookie value")

    attrs: dict[str, str] = {}
    for attribute in attributes:
        key, separator, arg = attribute.strip().partition("=")
        key = key.strip().lower()
        if key in {"path", "domain", "max-age", "expires", "secure"}:
            if key in attrs or bool(separator) == (key == "secure"):
                raise ValueError("invalid cookie attributes")
            attrs[key] = arg.strip()
    source, target = urlsplit(source_url), urlsplit(target_url)
    host = source.hostname or ""
    if "domain" in attrs:
        domain = attrs["domain"].lower().removeprefix(".")
        if domain != host and ("." not in domain or not host.endswith("." + domain) or host.replace(".", "").isdigit()):
            raise ValueError("cookie domain does not match the notebook")
    path = attrs.get("path", source.path.rpartition("/")[0] or "/")
    if not path.startswith("/") or (
        path != target.path and not target.path.startswith(path if path.endswith("/") else path + "/")
    ):
        raise ValueError("cookie path does not match the notebook")
    secure = "secure" in attrs
    if secure and target.scheme != "https":
        raise ValueError("Secure cookie requires HTTPS")

    now = time.time()
    if "max-age" in attrs:
        if not re.fullmatch(r"-?[0-9]+", attrs["max-age"]):
            raise ValueError("invalid cookie Max-Age")
        expires = now + int(attrs["max-age"])
    elif "expires" in attrs:
        date = parsedate_to_datetime(attrs["expires"])
        expires = (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()
    else:
        expires = now + _SESSION_LIFETIME
    if not now < expires < _INFINITY:
        raise ValueError("expired cookie")
    return value, expires, secure


def _valid_subject(subject: Any) -> bool:
    return type(subject) is int or (isinstance(subject, str) and bool(subject) and subject == subject.strip())


def _token_subject(token: Any, *, current: bool = True) -> str | int | None:
    if not isinstance(token, str) or not _JWT.fullmatch(token):
        return None
    payload = api.decode_jwt_payload(token)
    if payload is None or not _valid_subject(payload.get("sub")):
        return None
    if current and "exp" in payload:
        expires = payload["exp"]
        if type(expires) not in (int, float) or not time.time() < expires < _INFINITY:
            return None
    return payload["sub"]


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate JSON key")
    return value


def _notebook_request(pair: CloudPair, path: str, **kwargs: Any) -> tuple[int, bytes, dict[str, str]]:
    try:
        return api.request(path, base_url=pair.notebook_url, timeout=20, follow_redirects=False, **kwargs)
    except api.AuthenticationRequired:
        raise _required(pair, "Jupyter refused authentication.") from None
    except api.RedirectError:
        raise _required(pair, "Jupyter requested an unsupported sign-in redirect.") from None


def _check_judge_config(session: CloudSession) -> None:
    pair = session.pair
    status, body, _ = _notebook_request(pair, "/judge-config", headers={"Cookie": session.cookie_header})
    if status in api.REDIRECT_CODES:
        raise _required(pair, "Jupyter redirected the session instead of returning Judge configuration.")
    if status != 200:
        raise _required(pair, "Jupyter did not return Judge configuration.")
    try:
        config = json.loads(body, object_pairs_hook=_json_object)
    except (ValueError, RecursionError):
        raise _required(pair, "Jupyter returned invalid Judge configuration.") from None
    if not isinstance(config, dict):
        raise _required(pair, "Jupyter returned invalid Judge configuration.")
    if _reference(config.get("proxyUrl"), pair.notebook_url + "/") != pair.proxy_url:
        raise _required(pair, "The notebook does not name the supplied submission proxy.")
    if _token_subject(config.get("accessToken")) != session._subject:
        raise _required(pair, "Jupyter did not return a current Judge token for the signed-in account.")


def sign_in(pair: CloudPair, username: str, password: str, judge_bearer: str) -> None:
    """Use the native notebook login, then save only its verified session cookie."""
    subject = _token_subject(judge_bearer)
    if subject is None:
        raise _required(pair, "The Judge token does not identify a current account.")
    login_url = pair.notebook_url + "/login"
    cookies: list[str] = []
    status, body, _ = _notebook_request(pair, "/login", response_cookies=cookies)
    if status in api.REDIRECT_CODES:
        raise _required(pair, "Jupyter requires an unsupported interactive sign-in redirect.")
    if status != 200:
        raise _required(pair, "Could not open the Jupyter sign-in form.")
    form = _LoginForm(login_url)
    try:
        form.feed(body.decode("utf-8", errors="replace"))
        form.close()
        xsrf = _cookie(cookies, "_xsrf", login_url, login_url)
    except (AssertionError, ValueError, OverflowError):
        raise _required(pair, "Jupyter returned an invalid sign-in form or XSRF cookie.") from None
    if not form.found:
        raise _required(pair, "This notebook does not offer the supported username/password sign-in form.")

    data = {"username": username, "password": password}
    origin = urlsplit(pair.notebook_url)
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": f"{origin.scheme}://{origin.netloc}",
    }
    if xsrf is not None:
        headers["Cookie"] = f"_xsrf={xsrf[0]}"
        data["_xsrf"] = xsrf[0]
    if form.xsrf is not None:
        data["_xsrf"] = form.xsrf
    cookies.clear()
    status, _, reply = _notebook_request(
        pair, "/login", method="POST", data=urlencode(data).encode(), headers=headers, response_cookies=cookies
    )
    location = api.header_value(reply, "Location")
    if status != 302:
        if status in api.REDIRECT_CODES:
            reason = "Jupyter requested an unsupported sign-in redirect."
        else:
            reason = f"Jupyter sign-in was refused (HTTP {status})." if status else "Could not reach Jupyter sign-in."
        raise _required(pair, reason)
    if _reference(location, login_url) != pair.notebook_url:
        raise _required(pair, "Jupyter did not redirect to the supplied notebook base after sign-in.")
    try:
        cookie = _cookie(cookies, _COOKIE_NAME, login_url, pair.notebook_url + "/judge-config")
    except (ValueError, OverflowError):
        raise _required(pair, "Jupyter returned an invalid, ambiguous, or expired sign-in cookie.") from None
    if cookie is None:
        raise _required(pair, "Jupyter did not return its dedicated sign-in cookie.")
    value, expires, secure = cookie
    if secure and urlsplit(pair.proxy_url).scheme != "https":
        raise _required(pair, "The Jupyter sign-in cookie requires an HTTPS submission proxy.")

    session = CloudSession(pair, username, expires, subject, value)
    _check_judge_config(session)
    if expires <= time.time():
        raise _required(pair, "The Jupyter sign-in cookie expired before verification completed.")
    payload = json.dumps({
        "notebook_url": pair.notebook_url,
        "proxy_url": pair.proxy_url,
        "owner": {"username": username, "subject": subject},
        "expires_at": expires,
        "cookie": value,
    }).encode()
    if len(payload) > _STATE_LIMIT:
        raise _required(pair, "The verified Cloud session is too large to save.")
    try:
        state.atomic_write(state.resolve_state_paths().cloud_session, payload, mode=0o600)
    except OSError:
        raise _required(pair, "Could not save the private Cloud session.") from None


def _open_private_session(path: str, flags: int) -> int:
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    if not no_follow and os.path.islink(path):
        raise ValueError("Cloud session must not be a symlink")
    fd = os.open(path, flags | no_follow | getattr(os, "O_NONBLOCK", 0))
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode) or (os.name != "nt" and stat.S_IMODE(mode) != 0o600):
            raise ValueError("Cloud session is not a private regular file")
    except (OSError, ValueError):
        os.close(fd)
        raise
    return fd


def _read_session() -> CloudSession | None:
    path = state.resolve_state_paths().cloud_session
    try:
        with open(path, "rb", opener=_open_private_session) as stream:
            data = stream.read(_STATE_LIMIT + 1)
    except FileNotFoundError:
        return None
    if len(data) > _STATE_LIMIT:
        raise ValueError("oversized Cloud session")
    value = json.loads(data, object_pairs_hook=_json_object)
    if not isinstance(value, dict) or value.keys() != {"notebook_url", "proxy_url", "owner", "expires_at", "cookie"}:
        raise ValueError("invalid Cloud session fields")
    pair = _pair(value["notebook_url"], value["proxy_url"])
    owner, expires, cookie = value["owner"], value["expires_at"], value["cookie"]
    if (
        pair.notebook_url != value["notebook_url"] or pair.proxy_url != value["proxy_url"]
        or not isinstance(owner, dict) or owner.keys() != {"username", "subject"}
        or not isinstance(owner["username"], str) or not owner["username"].strip()
        or not _valid_subject(owner["subject"])
        or type(expires) not in (int, float) or not 0 < expires < _INFINITY
        or not _valid_cookie(cookie)
    ):
        raise ValueError("invalid Cloud session values")
    return CloudSession(pair, owner["username"], expires, owner["subject"], cookie)


def load_session(proxy_url: str, username: str) -> CloudSession | None:
    """Return None only when no Cloud session has been saved."""
    try:
        session = _read_session()
    except (OSError, ValueError, RecursionError):
        raise CloudSessionRequired(
            "The saved Cloud session is unreadable, invalid, or not private. Run " + sign_in_command(proxy_url)
        ) from None
    if session is None:
        return None
    try:
        proxy = _base(proxy_url)
    except ValueError:
        proxy = None
    if proxy != session.pair.proxy_url:
        raise CloudSessionRequired("The saved Cloud session is for a different proxy. Run " + sign_in_command(proxy_url))
    if session.owner != username:
        raise _required(session.pair, "The saved Cloud session belongs to a different Judge account.")
    if session.expires_at <= time.time():
        raise _required(session.pair, "The saved Cloud session has expired.")
    return session


def revalidate_session(session: CloudSession, judge_bearer: str) -> None:
    if session.expires_at <= time.time():
        raise _required(session.pair, "The saved Cloud session has expired.")
    if _token_subject(judge_bearer) != session._subject:
        raise _required(session.pair, "A current Judge token for the saved Cloud account is required.")
    _check_judge_config(session)


def clear_session() -> None:
    path = state.resolve_state_paths().cloud_session
    try:
        os.unlink(path)
        state._fsync_directory(os.path.dirname(path))
    except FileNotFoundError:
        return
    except OSError:
        raise state.CredentialsError("Could not remove the saved Contestant Cloud session.") from None


def clear_session_for_other_account(username: str, judge_bearer: str) -> None:
    try:
        session = _read_session()
    except (OSError, ValueError, RecursionError):
        # Invalid state must keep failing closed until explicit sign-in or logout.
        return
    if session is None:
        return
    subject = _token_subject(judge_bearer, current=False)
    if (username and username != session.owner) or (subject is not None and subject != session._subject):
        clear_session()
