"""HTTP transport, authentication, refresh, and payload parsing."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import getpass
import hashlib
import ipaddress
import json
import time
import urllib.error as urllib_error
import urllib.parse
import urllib.request as urllib_request
import uuid
from typing import Any

from . import config
from .config import BASE_URL, USER_AGENT
from .state import CredentialsError, load_state, save_state

UA = USER_AGENT
REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 5


class RedirectError(RuntimeError):
    """A redirect could not be followed safely."""


class AuthenticationRedirect(RedirectError):
    """A request was redirected to the login flow."""


class AuthenticationRequired(RuntimeError):
    """An authenticated request was rejected by the server."""


class _NoRedirectHandler(urllib_request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib_request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


_NO_REDIRECT_OPENER = urllib_request.build_opener(_NoRedirectHandler())
_LOOPBACK_OPENER = urllib_request.build_opener(
    urllib_request.ProxyHandler({}), _NoRedirectHandler()
)


def is_loopback_host(hostname: str | None) -> bool:
    if hostname == "localhost":
        return True
    if hostname is None:
        return False
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _open_once(req: urllib_request.Request, timeout: int) -> Any:
    # Plaintext credentials for local Play must not pass through HTTP_PROXY.
    if req.type == "http" and is_loopback_host(urllib.parse.urlsplit(req.full_url).hostname):
        return _LOOPBACK_OPENER.open(req, timeout=timeout)
    return _NO_REDIRECT_OPENER.open(req, timeout=timeout)


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme.casefold() == "https" else 80
    return parsed.scheme.casefold(), (parsed.hostname or "").casefold(), port


def normalized_api_base(url: str) -> str | None:
    """Return a credential scope without changing the configured request URL."""
    try:
        # Even empty query/fragment delimiters change how endpoint paths append.
        if (
            "?" in url or "#" in url or "\\" in url
            or any(c.isspace() or ord(c) < 32 for c in url)
        ):
            return None
        parsed = urllib.parse.urlsplit(url)
        scheme, hostname, port = _origin(url)
        if scheme not in {"https", "http"} or not hostname or parsed.username is not None:
            return None
    except ValueError:
        return None

    host = f"[{hostname}]" if ":" in hostname else hostname
    default_port = 443 if scheme == "https" else 80
    authority = host if port == default_port else f"{host}:{port}"
    return f"{scheme}://{authority}{parsed.path.rstrip('/')}"


def allows_public_fallback(status: int) -> bool:
    runtime = config.runtime()
    return (
        status in {404, 405}
        and not runtime.submission_proxy
        and runtime.api_source != "PROXY_URL"
        and normalized_api_base(runtime.api_base_url) == config.DEFAULT_API_BASE_URL
    )


def header_value(headers: dict[str, str], name: str) -> str | None:
    name = name.casefold()
    return next(
        (value for key, value in headers.items() if key.casefold() == name), None
    )


def _auth_scope_matches(state: dict[str, Any], api_base: str | None) -> bool:
    if api_base is None:
        return False
    if "api_base_url" not in state:
        return True
    saved_base = state["api_base_url"]
    return isinstance(saved_base, str) and normalized_api_base(saved_base) == api_base


def _normalized_path(url: str) -> str:
    path = urllib.parse.urlsplit(url).path.rstrip("/").casefold()
    return path or "/"


def _is_auth_path(url: str) -> bool:
    path = _normalized_path(url)
    segments = set(path.split("/"))
    return bool(segments & {"auth", "login", "signin", "oauth", "oauth2", "sso"})


def configure_runtime(api_url: str | None, submission_proxy: bool) -> None:
    config.configure_runtime(api_url, submission_proxy)


@dataclass(frozen=True)
class APIClient:
    """A small transport object for site and configured API requests."""

    api_base_url: str
    cookies: tuple[str, str] | None = None
    bearer: str = ""

    @classmethod
    def from_runtime(
        cls,
        *,
        cookies: tuple[str, str] | None = None,
        bearer: str = "",
    ) -> "APIClient":
        return cls(config.runtime().api_base_url, cookies, bearer)

    @classmethod
    def authenticated(cls, state: dict[str, Any]) -> "APIClient":
        auth = get_auth(state)
        if not auth:
            raise ValueError("state does not contain a usable access token")
        return cls.from_runtime(
            cookies=(auth[0] or "", auth[1] or ""), bearer=auth[2]
        )

    def api_request(self, path: str, **kwargs: Any) -> tuple[int, bytes, dict[str, str]]:
        return request(
            path,
            cookies=self.cookies,
            bearer=self.bearer,
            base_url=self.api_base_url,
            **kwargs,
        )

    def api_text(self, path: str, **kwargs: Any) -> tuple[int, str, dict[str, str]]:
        status, body, headers = self.api_request(path, **kwargs)
        return status, body.decode("utf-8", errors="replace"), headers

    def site_request(self, path: str, **kwargs: Any) -> tuple[int, bytes, dict[str, str]]:
        if (self.bearer or any(self.cookies or ())) and (
            normalized_api_base(self.api_base_url) != config.DEFAULT_API_BASE_URL
        ):
            raise RedirectError("Refused to send credentials from a different Judge API to the public site.")
        return request(
            path,
            cookies=self.cookies,
            bearer=self.bearer,
            base_url=BASE_URL,
            **kwargs,
        )

    def site_text(self, path: str, **kwargs: Any) -> tuple[int, str, dict[str, str]]:
        status, body, headers = self.site_request(path, **kwargs)
        return status, body.decode("utf-8", errors="replace"), headers

def decode_session(session_cookie: str) -> dict[str, Any] | None:
    try:
        value = json.loads(base64.b64decode(urllib.parse.unquote(session_cookie)))
        return value if isinstance(value, dict) else None
    except Exception:
        return None

def encode_session(state: dict[str, Any]) -> str | None:
    access_token = _token_value(state, "access_token", "accessToken")
    refresh_token = _token_value(state, "refresh_token", "refreshToken")
    if not access_token or not refresh_token:
        return None
    payload = {
        "username": state.get("username") or "",
        "role": state.get("role") or "user",
        "accessToken": access_token,
        "refreshToken": refresh_token,
    }
    encoded = base64.b64encode(json.dumps(payload, separators=(",", ":")).encode())
    return urllib.parse.quote(encoded.decode())

def _token_value(value: dict[str, Any], *keys: str) -> str:
    for key in keys:
        token = value.get(key)
        if isinstance(token, str) and token.strip():
            return token
    return ""


def get_auth(state: dict[str, Any]) -> tuple[str | None, str | None, str] | None:
    if not _auth_scope_matches(state, normalized_api_base(config.runtime().api_base_url)):
        return None
    cf = session = None
    access_token = _token_value(state, "access_token", "accessToken")
    cookies = state.get("cookies", [])
    for cookie in cookies if isinstance(cookies, list) else []:
        if not isinstance(cookie, dict) or not isinstance(cookie.get("value"), str):
            continue
        if cookie.get("name") == "cf_clearance":
            cf = cookie["value"]
        elif cookie.get("name") == "Cookie":
            session = cookie["value"]
    if session:
        decoded = decode_session(session) or {}
        access_token = _token_value(decoded, "access_token", "accessToken") or access_token
    else:
        session = encode_session(state)
    if not access_token:
        return None
    return cf, session, access_token

def request(
    path: str,
    cookies: tuple[str, str] | None = None,
    *,
    method: str = "GET",
    params: dict[str, Any] | None = None,
    bearer: str = "",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: int = 30,
    base_url: str = BASE_URL,
    output: Any = None,
    text_only: bool = False,
    follow_redirects: bool = True,
    response_cookies: list[str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    url = f"{base_url.rstrip('/')}{path}"
    if params:
        query = urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None}
        )
        if query:
            url += f"?{query}"

    req_headers = {"User-Agent": UA}
    if cookies:
        cookie_parts = []
        if cookies[0]:
            cookie_parts.append(f"cf_clearance={cookies[0]}")
        if cookies[1]:
            cookie_parts.append(f"Cookie={cookies[1]}")
        if cookie_parts:
            req_headers["Cookie"] = "; ".join(cookie_parts)
    if bearer:
        req_headers["Authorization"] = f"Bearer {bearer}"
    if headers:
        req_headers.update(headers)

    current_url = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        req = urllib_request.Request(
            current_url,
            headers=req_headers,
            data=data,
            method=method,
        )
        try:
            with _open_once(req, timeout) as resp:
                status = resp.status
                raw_headers = resp.headers
                response_headers = dict(raw_headers.items())
                from .transfers import receive
                body = receive(resp, status, raw_headers, output, text_only=text_only)
        except urllib_error.HTTPError as exc:
            try:
                with exc:
                    body = exc.read(65536)
            except Exception:
                body = b""
            status = exc.code
            raw_headers = exc.headers
            response_headers = dict(raw_headers.items()) if raw_headers is not None else {}
        except RedirectError:
            raise
        except Exception as exc:
            return 0, str(exc).encode("utf-8", errors="replace"), {}

        location = header_value(response_headers, "location")
        if status in REDIRECT_CODES and hasattr(raw_headers, "get_all"):
            if len(raw_headers.get_all("Location", ())) > 1:
                raise RedirectError("Refused an ambiguous redirect location.")
        if not follow_redirects or status not in REDIRECT_CODES or not location:
            if status == 401 and (
                req.has_header("Authorization") or req.has_header("Cookie")
            ):
                raise AuthenticationRequired(
                    "Authentication required; sign in again and retry."
                )
            if response_cookies is not None and raw_headers is not None:
                if hasattr(raw_headers, "get_all"):
                    response_cookies.extend(raw_headers.get_all("Set-Cookie", ()))
                else:
                    response_cookies.extend(
                        value
                        for key, value in raw_headers.items()
                        if key.casefold() == "set-cookie"
                    )
            return status, body, response_headers
        if redirect_count == MAX_REDIRECTS:
            raise RedirectError(
                f"Too many redirects while requesting {urllib.parse.urlsplit(url).path}"
            )

        try:
            target = urllib.parse.urljoin(current_url, location)
            parsed_target = urllib.parse.urlsplit(target)
            origin = _origin(current_url)
            target_origin = _origin(target)
        except ValueError as exc:
            raise RedirectError("Refused to follow an invalid redirect URL.") from exc
        if (
            target_origin[0] not in {"https", "http"}
            or not target_origin[1]
            or parsed_target.username is not None
        ):
            raise RedirectError("Refused to follow an invalid redirect URL.")
        if _is_auth_path(target) and _normalized_path(target) != _normalized_path(
            current_url
        ):
            raise AuthenticationRedirect(
                "Authentication required; sign in again and retry."
            )

        if method.upper() not in {"GET", "HEAD"} or data is not None:
            raise RedirectError("Refused to redirect a request with a body or mutation.")
        if target_origin != origin and (
            req.has_header("Authorization") or req.has_header("Cookie")
        ):
            raise RedirectError(
                "Refused to send credentials across origins "
                f"({origin[1]} -> {target_origin[1]})."
            )

        current_url = target

    raise AssertionError("redirect loop exhausted")

def api_request_bytes(**kwargs: Any) -> tuple[int, bytes, dict[str, str]]:
    return request(base_url=config.runtime().api_base_url, **kwargs)

def request_text(**kwargs: Any) -> tuple[int, str, dict[str, str]]:
    status, body, headers = request(**kwargs)
    return status, body.decode("utf-8", errors="replace"), headers

def api_request_text(**kwargs: Any) -> tuple[int, str, dict[str, str]]:
    return request_text(base_url=config.runtime().api_base_url, **kwargs)

def parse_singlefetch(body: str) -> dict[str, Any] | list[Any] | None:
    try:
        raw = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(raw, list) or len(raw) < 2:
        return raw

    def resolve(value: Any, depth: int = 0) -> Any:
        if value is None or isinstance(value, (bool, float, str)):
            return value
        if isinstance(value, int):
            if value < 0:
                return None
            if 0 <= value < len(raw):
                target = raw[value]
                if depth < 6 and (
                    isinstance(target, (dict, list, str, bool)) or target is None
                ):
                    return resolve(target, depth + 1)
                return target
            return value
        if isinstance(value, list):
            return [resolve(item, depth) for item in value]
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, child in value.items():
                if isinstance(key, str) and key.startswith("_"):
                    try:
                        index = int(key[1:])
                        field_name = raw[index] if 0 <= index < len(raw) else key
                    except ValueError:
                        field_name = key
                    result[field_name if isinstance(field_name, str) else key] = (
                        resolve(child, depth)
                    )
                else:
                    result[key] = resolve(child, depth)
            return result
        return value

    return resolve(raw)

def build_multipart(
    fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]
) -> tuple[bytes, str]:
    boundary = f"----NAIJ{uuid.uuid4().hex}"
    parts: list[bytes] = []

    for name, value in fields.items():
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        parts.append(value.encode("utf-8"))
        parts.append(b"\r\n")

    for name, (filename, content, content_type) in files.items():
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        )
        parts.append(f"Content-Type: {content_type}\r\n\r\n".encode())
        parts.append(content)
        parts.append(b"\r\n")

    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), boundary

def body_json(body: str) -> Any:
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None

def list_payload(data: Any, *keys: str) -> list[Any] | None:
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return None
    for key in keys:
        value = data.get(key)
        if isinstance(value, list):
            return value
        nested = list_payload(value, *keys)
        if nested is not None:
            return nested
    return None

def int_payload(data: Any, *keys: str, default: int = 1) -> int:
    if not isinstance(data, dict):
        return default
    for key in keys:
        value = data.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdecimal():
            try:
                return int(value)
            except ValueError:
                continue
    nested = data.get("data")
    if isinstance(nested, dict):
        return int_payload(nested, *keys, default=default)
    return default

def error_preview(body: str) -> str:
    preview = body.strip()
    return preview[:300] if preview else ""

def decode_jwt_payload(token: str) -> dict[str, Any] | None:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        parsed = json.loads(base64.urlsafe_b64decode(payload))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None

def token_is_expired(token: str, buffer_seconds: int = 60) -> bool:
    payload = decode_jwt_payload(token) or {}
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        return False
    return exp - time.time() <= buffer_seconds

def normalize_tokens(
    tokens: dict[str, Any], username: str | None = None
) -> dict[str, Any]:
    access_token = _token_value(tokens, "access_token", "accessToken")
    refresh_token = _token_value(tokens, "refresh_token", "refreshToken")
    access_payload = decode_jwt_payload(access_token) or {}
    refresh_payload = decode_jwt_payload(refresh_token) or {}
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "access_token_exp": access_payload.get("exp"),
        "refresh_token_exp": refresh_payload.get("exp"),
        "username": username
        or _token_value(tokens, "username")
        or _token_value(access_payload, "username"),
        "role": tokens.get("role") or access_payload.get("role"),
    }

def save_token_state(
    tokens: dict[str, Any], username: str | None = None, *, api_base_url: str | None = None
) -> None:
    scope = normalized_api_base(api_base_url or config.runtime().api_base_url)
    if scope is None:
        raise ValueError("Invalid Judge API base URL")
    state = normalize_tokens(tokens, username)
    state["api_base_url"] = scope
    state["timestamp"] = time.time()
    from .cloud import clear_session_for_other_account

    clear_session_for_other_account(state["username"], state["access_token"])
    save_state(state)
    if scope != config.DEFAULT_API_BASE_URL:
        return
    try:
        from .play_manager_lifecycle import (
            load_manager_config,
            sync_manager_credentials,
        )

        if load_manager_config() is not None:
            sync_manager_credentials(required=False)
    except Exception:
        # Authentication remains usable when the optional local manager is down.
        # Its dashboard reports that synchronization is required.
        pass

def _response_username(headers: dict[str, str]) -> str | None:
    return header_value(headers, "x-username") or header_value(headers, "x-set-username")


def _auth_form_headers() -> dict[str, str]:
    from .cloud import relay_origin

    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    origin = relay_origin(config.runtime().api_base_url)
    if origin is not None:
        headers["Origin"] = origin
    return headers


def refresh_saved_tokens(state: dict[str, Any]) -> dict[str, Any] | None:
    scope = normalized_api_base(config.runtime().api_base_url)
    if not _auth_scope_matches(state, scope):
        return None
    refresh_token = _token_value(state, "refresh_token", "refreshToken")
    if not refresh_token:
        cookies = state.get("cookies", [])
        for cookie in cookies if isinstance(cookies, list) else []:
            if isinstance(cookie, dict) and cookie.get("name") == "Cookie":
                decoded = decode_session(cookie.get("value", "")) or {}
                refresh_token = _token_value(decoded, "refresh_token", "refreshToken")
                break
    if not refresh_token or token_is_expired(refresh_token, buffer_seconds=0):
        return None
    form_data = urllib.parse.urlencode({"refreshToken": refresh_token}).encode("utf-8")
    try:
        status, body, headers = api_request_text(
            path="/auth/refreshToken",
            method="POST",
            data=form_data,
            headers=_auth_form_headers(),
            timeout=20,
        )
    except RedirectError:
        return None
    if status != 200:
        return None
    parsed = body_json(body)
    if not isinstance(parsed, dict):
        return None
    access_token = _token_value(parsed, "access_token", "accessToken")
    if not access_token:
        return None

    new_payload = decode_jwt_payload(access_token) or {}
    exp = new_payload.get("exp")
    if isinstance(exp, (int, float)) and exp <= time.time():
        return None
    old_user = _token_value(state, "username")
    new_user = (
        _response_username(headers)
        or _token_value(parsed, "username")
        or _token_value(new_payload, "username")
    )
    if (
        "api_base_url" in state and old_user and new_user
        and old_user.casefold() != new_user.casefold()
    ):
        return None
    auth = get_auth(state)
    old_payload = (decode_jwt_payload(auth[2]) or {}) if auth else {}
    old_subject, new_subject = old_payload.get("sub"), new_payload.get("sub")
    if old_subject is not None and new_subject is not None and old_subject != new_subject:
        return None

    if not _token_value(parsed, "refresh_token", "refreshToken"):
        if "refreshToken" in parsed or "refresh_token" in parsed:
            return None
        parsed["refresh_token"] = refresh_token
    parsed["role"] = (
        header_value(headers, "x-user-roles")
        or parsed.get("role")
        or new_payload.get("role")
        or state.get("role")
    )
    save_token_state(parsed, new_user or old_user, api_base_url=scope)
    return load_state()

def ensure_fresh_state(state: dict[str, Any]) -> dict[str, Any] | None:
    auth = get_auth(state)
    access_token = auth[2] if auth else ""
    if access_token and not token_is_expired(access_token):
        return state
    return refresh_saved_tokens(state)

def hash_password(password: str) -> str:
    return base64.b64encode(hashlib.sha256(password.encode()).digest()).decode()

def do_login(username: str, password: str) -> dict[str, Any]:
    if normalized_api_base(config.runtime().api_base_url) is None:
        return {
            "success": False, "tokens": None, "http_code": 0,
            "error": "Invalid Judge API base URL",
        }
    hashed_password = hash_password(password)
    form_data = urllib.parse.urlencode(
        {"username": username, "password": hashed_password}
    ).encode("utf-8")
    status, body, headers = api_request_text(
        path="/auth/login",
        method="POST",
        data=form_data,
        headers=_auth_form_headers(),
        timeout=20,
    )

    result: dict[str, Any] = {
        "success": False,
        "tokens": None,
        "http_code": status,
        "error": None,
    }

    parsed = body_json(body)
    if status == 200:
        access_token = (
            _token_value(parsed, "access_token", "accessToken")
            if isinstance(parsed, dict) else ""
        )
        if not access_token:
            result["error"] = "Invalid login response: missing access token"
            return result
        roles = header_value(headers, "x-user-roles")
        if roles:
            parsed["role"] = roles
        result["success"] = True
        result["tokens"] = parsed
        result["username"] = (
            _response_username(headers)
            or _token_value(parsed, "username")
            or _token_value(decode_jwt_payload(access_token) or {}, "username")
            or username
        )
        return result
    if isinstance(parsed, dict):
        error = parsed.get("message") or parsed.get("error") or f"HTTP {status}"
    else:
        error = f"HTTP {status}: {error_preview(body)}"
    result["error"] = str(error).replace(hashed_password, "[redacted]").replace(
        urllib.parse.quote_plus(hashed_password), "[redacted]"
    )
    return result

def cmd_login(
    username: str | None, password: str | None, *, jupyter_url: str | None = None
) -> int:
    from . import cloud

    pair = None
    if jupyter_url is not None:
        runtime = config.runtime()
        if not runtime.submission_proxy or runtime.api_source == "default":
            print(
                "Login failed: --jupyter-url requires an explicit submission proxy. "
                "Set PROXY_URL or pass --api-url PROXY --submission-proxy."
            )
            return 1
        try:
            pair = cloud.validate_pair(jupyter_url, runtime.api_base_url)
        except cloud.CloudSessionRequired as exc:
            print(f"Login failed: {exc}")
            return 1

    if not username:
        username = input("Username: ").strip()
        if not username:
            print("Aborted.")
            return 1

    if not password:
        password = getpass.getpass("Password: ")
        if not password:
            print("Aborted.")
            return 1

    try:
        result = do_login(username, password)
    except RedirectError as exc:
        print(f"Login failed: {exc}")
        return 1

    if result["success"] and result.get("tokens"):
        tokens = result["tokens"]
        canonical_username = result.get("username")
        try:
            if pair is not None:
                cloud.sign_in(
                    pair,
                    canonical_username or username,
                    password,
                    _token_value(tokens, "access_token", "accessToken"),
                )
            save_token_state(tokens, canonical_username)
            state = load_state() or {}
        except (cloud.CloudSessionRequired, CredentialsError) as exc:
            print(f"Login failed: {exc}")
            return 1
        except OSError:
            print("Login failed: Could not write saved Judge credentials.")
            return 1
        print(f"Login OK | user={state.get('username')} | role={state.get('role')}")
        return 0

    error = str(result.get("error"))
    if password:
        error = error.replace(password, "[redacted]")
    print(f"Login failed: {error}")
    return 1


def require_auth() -> tuple[dict[str, Any], tuple[str, str], str] | None:
    try:
        state = load_state()
    except CredentialsError as exc:
        print(f"Error: {exc}")
        return None
    if not state:
        print("Not logged in. Run: naij login")
        return None
    if not _auth_scope_matches(state, normalized_api_base(config.runtime().api_base_url)):
        print("Saved login belongs to a different API. Run: naij login")
        return None
    state = ensure_fresh_state(state)
    if not state:
        print("Saved login expired. Run: naij login")
        return None
    auth = get_auth(state)
    if not auth:
        print("Missing access token. Run: naij login")
        return None
    return state, (auth[0] or "", auth[1] or ""), auth[2]
