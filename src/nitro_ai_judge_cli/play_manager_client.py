"""Authenticated stdlib client for the Dockerized Play manager."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, AsyncGenerator, Callable, Iterator
import urllib.error
import urllib.parse
import urllib.request

from . import __version__
from .play_protocol import BASE_PATH, ErrorType, WireError
from .state import resolve_state_paths


ACTIVE_OPERATION_STATUSES = ("queued", "running")
OPERATION_STATUSES = (*ACTIVE_OPERATION_STATUSES, "complete", "failed", "cancelled", "interrupted")


class ManagerConnectionError(RuntimeError):
    """The configured manager could not be reached or returned an unexpected response."""


class _LogLine(str):
    def __new__(cls, line: str, tail_count: int):
        value = super().__new__(cls, line)
        value.tail_count = tail_count
        return value


def _decode_log_line(raw: bytes, *, first: bool) -> str:
    try:
        event = json.loads(raw) if raw.endswith(b"\n") else None
        if not isinstance(event, dict) or not isinstance(line := event.get("line"), str):
            raise ValueError
        line = line[:8192]
        if "tail_count" in event:
            count = event["tail_count"]
            if not first or type(count) is not int or not 0 <= count <= 200:
                raise ValueError
            return _LogLine(line, count)
        return line
    except (ValueError, RecursionError) as exc:
        raise ManagerConnectionError("Invalid Play log stream record") from exc


def _operation_path(operation_id: str) -> str:
    if operation_id in {"", ".", ".."}:
        raise ValueError("Invalid Play operation ID")
    return f"{BASE_PATH}/api/v1/operations/{urllib.parse.quote(operation_id, safe='')}"


class ManagerClient:
    def __init__(self, base_url: str, token: str = "", *, timeout: float = 15) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.timeout = timeout

    @classmethod
    def from_state(cls) -> "ManagerClient":
        root = resolve_state_paths().play_manager
        config_path = os.path.join(root, "manager.json")
        token_path = os.path.join(root, "cli-api-token")
        try:
            with open(config_path, encoding="utf-8") as stream:
                config = json.load(stream)
        except (FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
            raise ManagerConnectionError(
                "Play manager is not installed; run `naij play manager install`"
            ) from exc
        try:
            with open(token_path, encoding="utf-8") as stream:
                token = stream.read().strip()
        except OSError as exc:
            raise ManagerConnectionError(
                "Play manager credential is missing; run `naij play manager update`"
            ) from exc
        public_url = str(config.get("public_url") or "").rstrip("/")
        if not public_url:
            scheme = "https" if config.get("tls_cert") else "http"
            bind = str(config.get("bind") or "127.0.0.1")
            host = "localhost" if bind in {"127.0.0.1", "::1"} else bind
            public_url = f"{scheme}://{host}:{int(config.get('port') or 51123)}"
        return cls(public_url, token)

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        authenticated: bool = True,
        timeout: float | None = None,
        expected_status: int | None = None,
    ) -> dict[str, Any]:
        data = None
        headers = {
            "Accept": "application/json",
            "User-Agent": f"NAIJ/{__version__}",
        }
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if authenticated:
            if not self.token:
                raise ManagerConnectionError("Play manager API credential is missing")
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                raw = response.read()
                status = response.status
        except urllib.error.HTTPError as exc:
            with exc:
                status = exc.code
                raw = exc.read()
        except (OSError, urllib.error.URLError) as exc:
            raise ManagerConnectionError(
                f"Play manager is unavailable at {self.base_url}{BASE_PATH}/"
            ) from exc
        try:
            parsed = json.loads(raw or b"{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            if status < 400:
                raise ManagerConnectionError(
                    f"Unexpected response from Play manager (HTTP {status})"
                ) from exc
            parsed = {}
        if status >= 400:
            error = parsed if isinstance(parsed, dict) else {}
            if isinstance(error.get("error"), dict):
                error = error["error"]
            logs = error.get("logs")
            raise WireError(
                str(error.get("type") or ErrorType.OPERATION_FAILED.value),
                str(error.get("message") or f"Play manager returned HTTP {status}"),
                str(error.get("stage")) if error.get("stage") else None,
                tuple(str(item) for item in logs[-40:]) if isinstance(logs, list) else (),
                status,
            )
        if expected_status is not None and status != expected_status:
            raise ManagerConnectionError(
                f"Unexpected Play manager response: HTTP {status}, expected {expected_status}"
            )
        if not isinstance(parsed, dict):
            raise ManagerConnectionError("Unexpected non-object Play manager response")
        return parsed

    def info(self) -> dict[str, Any]:
        return self._request("GET", f"{BASE_PATH}/api/v1/info", authenticated=False)

    def health(self) -> dict[str, Any]:
        return self._request("GET", f"{BASE_PATH}/api/v1/health", authenticated=False)

    def competitions(self) -> list[dict[str, Any]]:
        value = self._request("GET", f"{BASE_PATH}/api/v1/competitions")
        items = value.get("competitions")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ManagerConnectionError("Unexpected competition inventory from Play manager")
        return items

    def competition(self, org: str, competition: str) -> dict[str, Any]:
        return self._request(
            "GET", f"{BASE_PATH}/api/v1/competitions/{org}/{competition}"
        )

    def images(self, org: str, competition: str) -> dict[str, Any]:
        return self._request(
            "GET", f"{BASE_PATH}/api/v1/competitions/{org}/{competition}/images"
        )

    def open_info(self, org: str, competition: str) -> dict[str, Any]:
        return self._request(
            "GET", f"{BASE_PATH}/api/v1/competitions/{org}/{competition}/open"
        )

    def action(
        self,
        org: str,
        competition: str,
        action: str,
        **options: Any,
    ) -> dict[str, Any]:
        accepted = self._request(
            "POST",
            f"{BASE_PATH}/api/v1/competitions/{org}/{competition}/actions/{action}",
            {key: value for key, value in options.items() if value is not None},
            expected_status=202,
        )
        operation_id = accepted.get("operation_id")
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ManagerConnectionError("Play manager did not return an operation ID")
        return accepted

    def operation_history(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        competition: str | None = None,
        status: str | None = None,
        action: str | None = None,
    ) -> dict[str, Any]:
        filters = {"limit": limit, "offset": offset, "competition": competition, "status": status, "action": action}
        query = urllib.parse.urlencode({key: value for key, value in filters.items() if value is not None})
        try:
            return self._request("GET", f"{BASE_PATH}/api/v1/operations?{query}")
        except WireError as exc:
            if exc.status != 404:
                raise
            raise ManagerConnectionError(
                "Play operation history is unavailable; run `naij play manager update`"
            ) from exc

    def operations(self, *, limit: int = 50, **filters: Any) -> list[dict[str, Any]]:
        items = self.operation_history(limit=limit, **filters).get("operations")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ManagerConnectionError("Unexpected operation history from Play manager")
        return items

    def operation(self, operation_id: str) -> dict[str, Any]:
        return self._request("GET", _operation_path(operation_id))

    def cancel(self, operation_id: str) -> dict[str, Any]:
        return self._request("POST", f"{_operation_path(operation_id)}/cancel", {})

    def wait_operation(
        self,
        operation_id: str,
        *,
        timeout: float | None = 600,
        interval: float = 0.5,
        progress: Callable[[dict[str, Any]], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        deadline = None if timeout is None else time.monotonic() + timeout
        last_sequence = -1
        while deadline is None or time.monotonic() < deadline:
            if stop_event is not None and stop_event.is_set():
                raise InterruptedError("Stopped waiting for Play operation")
            operation = self.operation(operation_id)
            events = operation.get("events", [])
            for event in events if isinstance(events, list) else []:
                sequence = int(event.get("sequence", -1)) if isinstance(event, dict) else -1
                if sequence > last_sequence and progress is not None:
                    progress(event)
                last_sequence = max(last_sequence, sequence)
            status = str(operation.get("status") or "")
            if status == "complete":
                return operation
            if status not in ACTIVE_OPERATION_STATUSES:
                if status not in OPERATION_STATUSES:
                    raise ManagerConnectionError("Unexpected Play operation status")
                error = operation.get("error") or {}
                raise WireError(
                    str(error.get("type") or ErrorType.OPERATION_FAILED.value),
                    str(error.get("message") or f"Operation {status}"),
                    str(error.get("stage") or operation.get("stage") or "") or None,
                    tuple(str(item) for item in error.get("logs", [])[-40:]),
                    500,
                )
            if stop_event is not None:
                if stop_event.wait(interval):
                    raise InterruptedError("Stopped waiting for Play operation")
            else:
                time.sleep(interval)
        assert timeout is not None
        raise ManagerConnectionError(
            f"Play operation did not finish within {int(timeout)} seconds"
        )

    def logs(self, org: str, competition: str, *, tail: int = 80) -> dict[str, Any]:
        return self._request(
            "GET",
            f"{BASE_PATH}/api/v1/competitions/{org}/{competition}/logs?tail={tail}",
        )

    def follow_logs(self, org: str, competition: str) -> Iterator[str]:
        headers = {
            "Accept": "application/x-ndjson",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": f"NAIJ/{__version__}",
        }
        request = urllib.request.Request(
            f"{self.base_url}{BASE_PATH}/api/v1/competitions/{org}/{competition}/logs/follow",
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=None) as response:
                for index, raw in enumerate(response):
                    yield _decode_log_line(raw, first=index == 0) + "\n"
        except urllib.error.HTTPError as exc:
            try:
                parsed = json.loads(exc.read(65536) or b"{}")
            except (UnicodeDecodeError, json.JSONDecodeError) as parse_error:
                raise ManagerConnectionError(
                    f"Unexpected response from Play manager (HTTP {exc.code})"
                ) from parse_error
            error = parsed.get("error") if isinstance(parsed, dict) else None
            error = error if isinstance(error, dict) else {}
            raise WireError(
                str(error.get("type") or ErrorType.OPERATION_FAILED.value),
                str(error.get("message") or f"Play manager returned HTTP {exc.code}"),
                str(error.get("stage")) if error.get("stage") else None,
                tuple(str(item) for item in error.get("logs", [])[-40:]),
                exc.code,
            ) from exc
        except (OSError, urllib.error.URLError) as exc:
            raise ManagerConnectionError("Play log stream disconnected") from exc

    async def async_follow_logs(self, org: str, competition: str) -> AsyncGenerator[str, None]:
        """Yield plain lines; the first may carry a ``tail_count`` attribute."""
        import aiohttp
        from aiohttp.http_exceptions import LineTooLong

        timeout = aiohttp.ClientTimeout(total=None, sock_connect=self.timeout)
        url = f"{self.base_url}{BASE_PATH}/api/v1/competitions/{org}/{competition}/logs/follow"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/x-ndjson"}
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=headers, allow_redirects=False) as response:
                    if response.status != 200:
                        raw = await response.content.read(65536)
                        try:
                            error = json.loads(raw).get("error")
                        except (ValueError, AttributeError):
                            error = None
                        message = error.get("message") if isinstance(error, dict) else None
                        raise ManagerConnectionError(
                            str(message or f"Play log stream HTTP {response.status}")
                        )
                    first = True
                    async for raw in response.content:
                        yield _decode_log_line(raw, first=first)
                        first = False
        except (ValueError, LineTooLong) as exc:
            raise ManagerConnectionError("Invalid Play log stream record") from exc
        except (aiohttp.ClientError, OSError) as exc:
            raise ManagerConnectionError("Play log stream disconnected") from exc

    def put_credentials(self, credentials: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"{BASE_PATH}/api/v1/credentials", credentials)

    def delete_credentials(self) -> dict[str, Any]:
        return self._request("DELETE", f"{BASE_PATH}/api/v1/credentials")

    def adopt_legacy(self, manifests: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request(
            "POST", f"{BASE_PATH}/api/v1/legacy-adoptions", {"manifests": manifests}
        )
