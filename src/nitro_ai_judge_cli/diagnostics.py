"""Read-only diagnostics; never loads state through the migrating/hardening path."""
from __future__ import annotations

from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import unquote, urlsplit, urlunsplit

from . import __version__, api
from .config import RuntimeConfig, clean_env_value, runtime
from .play_protocol import BASE_PATH, DEFAULT_MANAGER_BIND, DEFAULT_MANAGER_PORT
from .state import inspect_state_paths

_PROBE_TIMEOUT = 2
_PROBE_ERRORS = (OSError, ValueError, HTTPException)
_EXPLICIT_API_SOURCES = {"--api-url", "NAIJ_API_BASE_URL", "NITRO_API_BASE_URL"}
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")
_MANAGER_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")
_MANAGER_UNAVAILABLE = "unavailable or incompatible; inspect naij play manager status"


def public_url(value: str) -> str:
    """Omit credentials, query strings and fragments from diagnostic URLs."""
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        port = parsed.port
        return urlunsplit((parsed.scheme, host + (f":{port}" if port is not None else ""), parsed.path, "", ""))
    except ValueError:
        return "(invalid URL)"


def _json_state(path: Path) -> tuple[str, dict]:
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return "invalid", {}
        value = json.loads(raw)
        return ("present", value) if isinstance(value, dict) and value else ("invalid", {})
    except FileNotFoundError:
        return "missing", {}
    except (OSError, ValueError, RecursionError):
        return "invalid", {}


def _http_status(url: str, *, method: str, bearer: str = "") -> int | None:
    try:
        request = urllib.request.Request(url, method=method, headers={"User-Agent": api.UA})
        if bearer:
            request.add_unredirected_header("Authorization", f"Bearer {bearer}")
        with api._open_once(request, _PROBE_TIMEOUT) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code
    except _PROBE_ERRORS:
        return None


def api_reachability(url: str) -> dict:
    target = api.normalized_api_base(public_url(url))
    status = _http_status(target, method="HEAD") if target is not None else None
    report = {"reachable": status is not None, "authenticated": "not tested"}
    if status is not None:
        report["http_status"] = status
    return report


def _credential(tokens: dict, kind: str, now: float) -> tuple[str, str]:
    keys = (f"{kind}_token", f"{kind}Token")
    token = next((tokens[key] for key in keys if tokens.get(key) not in (None, "")), "")
    if token == "":
        return "", "missing"
    if not isinstance(token, str) or not _BEARER.fullmatch(token):
        return "", "invalid"

    payload = api.decode_jwt_payload(token) or {}
    expiry = [
        value for value in (tokens.get(keys[0] + "_exp"), tokens.get(keys[1] + "Exp"), payload.get("exp"))
        if type(value) is int or (type(value) is float and math.isfinite(value))
    ]
    if any(value <= now for value in expiry):
        return "", "expired"
    return token, "unexpired" if expiry else "unknown"


def _authenticated_api(config: RuntimeConfig, tokens: dict, bearer: str) -> str:
    if not bearer or config.submission_proxy:
        return "not tested"
    source = getattr(config, "api_source", "programmatic")
    saved_base = tokens.get("api_base_url")
    base = api.normalized_api_base(config.api_base_url)
    if base is None or not isinstance(saved_base, str) or api.normalized_api_base(saved_base) != base:
        return "not tested"
    proxy = clean_env_value("PROXY_URL")
    parts = urlsplit(base)
    if (
        parts.port == 0
        or source == "PROXY_URL"
        or (proxy is not None and api.normalized_api_base(proxy) == base)
        or f"{BASE_PATH}/competitions/" in unquote(parts.path).casefold() + "/"
    ):
        return "not tested"
    if parts.scheme != "https" and not (
        source in _EXPLICIT_API_SOURCES and api.is_loopback_host(parts.hostname)
    ):
        return "not tested"

    status = _http_status(f"{base}/auth/antiCheat", method="GET", bearer=bearer)
    return {200: "accepted", 401: "rejected"}.get(status, "inconclusive")


def docker_context() -> str:
    executable = shutil.which("docker")
    if not executable:
        return "missing"
    try:
        result = subprocess.run(
            [executable, "context", "show"], capture_output=True,
            timeout=_PROBE_TIMEOUT, check=False, text=True, errors="replace",
        )
        if result.returncode != 0:
            return "unavailable"
        name = result.stdout.strip()
        return name if name in {"default", "desktop-linux", "rootless"} else "custom (name withheld)"
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"


def _manager_get(url: str) -> tuple[int | None, dict]:
    request = urllib.request.Request(url, headers={"User-Agent": api.UA, "Accept": "application/json"})
    try:
        with api._open_once(request, _PROBE_TIMEOUT) as response:
            status = response.status
            if status != 200:
                return status, {}
            limit = 8192
            raw = response.read(limit + 1)
            if len(raw) > limit:
                return status, {}
            value = json.loads(raw)
            return status, value if isinstance(value, dict) else {}
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, {}
    except (*_PROBE_ERRORS, RecursionError):
        return None, {}


def _manager_health(state: str, config: dict) -> dict:
    if state == "missing":
        return {"status": "not installed"}
    report = {"status": _MANAGER_UNAVAILABLE}
    if state != "present":
        return report

    url = config.get("public_url")
    if url is None:
        host = config.get("bind", DEFAULT_MANAGER_BIND)
        port = config.get("port", DEFAULT_MANAGER_PORT)
        if not isinstance(host, str) or type(port) is not int or not 1 <= port <= 65535:
            return report
        tls = bool(config.get("tls_cert"))
        if tls and host in {"127.0.0.1", "::1"}:
            host = "localhost"
        elif ":" in host:
            host = f"[{host}]"
        url = f"{'https' if tls else 'http'}://{host}:{port}"
    if not isinstance(url, str):
        return report
    report["url"] = public_url(url)
    base = api.normalized_api_base(url)
    if base is None:
        return report

    from .play_manager_lifecycle import verify_manager_info

    endpoint = f"{base}{BASE_PATH}/api/v1"
    _, info = _manager_get(f"{endpoint}/info")
    try:
        verify_manager_info(info)
    except (RuntimeError, ValueError, TypeError, OverflowError):
        return report
    version = info.get("manager_version")
    if not isinstance(version, str) or not _MANAGER_VERSION.fullmatch(version):
        return report
    report.update(identity=info["identity"], version=version, api_version=int(info["api_version"]))
    status, health = _manager_get(f"{endpoint}/health")
    if status == 200 and health.get("status") == "healthy":
        report["status"] = "healthy"
    elif status == 503:
        report["status"] = "unhealthy"
    return report


def _permissions(path: str | Path) -> str | None:
    try:
        return oct(stat.S_IMODE(os.stat(path).st_mode))
    except OSError:
        return None


def collect_diagnostics() -> dict:
    paths = inspect_state_paths()
    config = runtime()
    credentials, tokens = _json_state(Path(paths.credentials))
    now = time.time()
    bearer, access = _credential(tokens, "access", now)
    _, refresh = _credential(tokens, "refresh", now)
    reachability = api_reachability(config.api_base_url)
    reachability["authenticated"] = _authenticated_api(config, tokens, bearer)

    manager_root = Path(paths.play_manager)
    manager_config = manager_root / "manager.json"
    manager, configuration = _json_state(manager_config)
    manager_live = _manager_health(manager, configuration)
    permissions = _permissions(paths.root)
    file_permissions = {
        Path(path).name: _permissions(path)
        for path in (paths.credentials, paths.context, paths.history)
    }
    for path in (
        Path(paths.cloud_session), manager_root, manager_config, manager_root / "compose.json",
        manager_root / "cli-api-token", manager_root / "dashboard-login-token",
    ):
        if (mode := _permissions(path)) is not None:
            file_permissions[path.name] = mode
    tools = {}
    for name in ("podman", "docker"):
        executable = shutil.which(name)
        if not executable:
            tools[name] = "missing"
            continue
        try:
            result = subprocess.run(
                [executable, "compose", "version"], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=5, check=False,
            )
            tools[name] = "compose available" if result.returncode == 0 else "compose unavailable"
        except (OSError, subprocess.TimeoutExpired):
            tools[name] = "unavailable"
    from . import state as state_module

    state_source = "--state-dir" if state_module._cli_state_dir else next(
        (name for name in ("NAIJ_STATE_DIR", "NITRO_STATE_DIR") if clean_env_value(name)), "default"
    )
    unsafe_permissions = os.name != "nt" and any(
        int(mode, 8) & 0o077 for mode in (permissions, *file_permissions.values()) if mode
    )
    unhealthy = (
        credentials != "present"
        or access in {"missing", "invalid", "expired"}
        or refresh in {"invalid", "expired"}
        or reachability["authenticated"] == "rejected"
        or not reachability["reachable"]
        or unsafe_permissions
        or manager_live["status"] not in {"healthy", "not installed"}
    )
    return {
        "exit_status": 1 if unhealthy else 0,
        "platform": f"{sys.platform}/{platform.machine()} Python {platform.python_version()}",
        "api_reachability": reachability,
        "docker_context": docker_context(),
        "api_source": getattr(config, "api_source", "programmatic"),
        "proxy_source": getattr(config, "proxy_source", "programmatic"),
        "state_source": state_source, "file_permissions": file_permissions,
        "version": __version__, "api_url": public_url(config.api_base_url),
        "submission_proxy": config.submission_proxy,
        "state_dir": paths.root, "state_permissions": permissions,
        "credentials_file": credentials, "credential_freshness": {"access": access, "refresh": refresh},
        "freshness_note": "Local expiry hints are not server validation; credentials were not refreshed.",
        "manager_config": manager, "manager_live": manager_live,
        "container_tools": tools,
        "guidance": (
            "Use naij login for missing, expired or rejected credentials; "
            "use naij play manager status for live manager health."
        ),
    }
