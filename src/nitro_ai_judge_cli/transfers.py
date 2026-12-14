"""Bounded-memory, replayable transfer primitives."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

CHUNK = 64 * 1024
ERROR_LIMIT = 64 * 1024
RESPONSE_LIMIT = 32 * 1024 * 1024


_HTML_START = re.compile(rb"\s*(?:\xef\xbb\xbf\s*)?(?:<!doctype\s+html\b|<html\b|<head\b|<body\b)", re.I)
_XML_ERROR_START = re.compile(rb"\s*(?:\xef\xbb\xbf\s*)?(?:<\?xml[^?]*\?>\s*)?<Error\b")
_JSON_START = re.compile(rb"\s*(?:\xef\xbb\xbf\s*)?\{")
_JSON_ERROR_START = re.compile(rb'\s*(?:\xef\xbb\xbf\s*)?\{\s*"error"\s*:\s*["{\[]')
_JSON_ERROR_KEYS = {
    "code", "detail", "error", "errors", "message", "path", "status",
    "statusCode", "success", "timestamp", "title", "type",
}
_TEXT_MEDIA_TYPES = {
    "application/javascript", "application/json", "application/jsonl",
    "application/x-ndjson", "application/xml", "application/yaml", "application/x-yaml",
}


def _header(headers, name: str) -> str:
    return next((value for key, value in headers.items() if key.casefold() == name), "")


def _content_length(headers) -> int | None:
    values = (
        headers.get_all("Content-Length", ())
        if hasattr(headers, "get_all")
        else (value for key, value in headers.items() if key.casefold() == "content-length")
    )
    expected = None
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if len(part) > 20 or not part.isascii() or not part.isdecimal():
                raise OSError("Invalid Content-Length in task file response")
            length = int(part)
            if expected is not None and length != expected:
                raise OSError("Conflicting Content-Length in task file response")
            expected = length
    return expected


def _json_error(prefix: bytes) -> bool:
    if not _JSON_START.match(prefix):
        return False
    try:
        payload = json.loads(prefix)
    except (ValueError, RecursionError):
        return len(prefix) == CHUNK and bool(_JSON_ERROR_START.match(prefix))
    if not isinstance(payload, dict) or not payload.keys() <= _JSON_ERROR_KEYS:
        return False
    status = payload.get("statusCode", payload.get("status"))
    return (
        bool(payload.get("error") or payload.get("errors"))
        or payload.get("success") is False
        or status in ("error", "failed", "failure")
        or isinstance(status, int) and 400 <= status <= 599
        or isinstance(status, str) and len(status) == 3 and status[:1] in "45" and status.isdecimal()
    )


def _check_download_start(prefix: bytes, headers, *, text_only: bool) -> None:
    content_type = _header(headers, "content-type").partition(";")[0].strip().lower()
    if content_type in {"text/html", "application/xhtml+xml"} or _HTML_START.match(prefix):
        raise OSError("Server returned HTML instead of a task file")
    if (
        content_type in {"application/problem+json", "application/problem+xml"}
        or _XML_ERROR_START.match(prefix)
        or _json_error(prefix)
    ):
        raise OSError("Server returned an error response instead of a task file")
    if text_only:
        encoding = _header(headers, "content-encoding").strip().lower()
        textual = (
            content_type.startswith("text/")
            or content_type in _TEXT_MEDIA_TYPES
            or content_type.startswith("application/") and content_type.endswith(("+json", "+xml", "+yaml"))
        )
        if not textual or encoding not in {"", "identity"} or b"\0" in prefix:
            raise OSError("Refusing to write binary or unknown task data to an interactive terminal; use --force")


def _download_prefix(response) -> tuple[bytes, bool]:
    first = response.read(CHUNK)
    if len(first) == CHUNK or not first:
        return first, not first
    following = response.read(CHUNK - len(first))
    if not following:
        return first, True

    prefix = bytearray(first)
    while following:
        prefix.extend(following)
        if len(prefix) == CHUNK:
            return bytes(prefix), False
        following = response.read(CHUNK - len(prefix))
    return bytes(prefix), True


def receive(response, status: int, headers, output=None, *, text_only: bool = False) -> bytes:
    if status == 200 and output is not None:
        expected = _content_length(headers)
        chunk, exhausted = _download_prefix(response)
        _check_download_start(chunk, headers, text_only=text_only)
        count = 0
        while chunk:
            count += len(chunk)
            if expected is not None and count > expected:
                raise OSError("Incomplete download (Content-Length mismatch)")
            if output.write(chunk) != len(chunk):
                raise OSError("Could not write complete download")
            chunk = b"" if exhausted else response.read(CHUNK)
        if expected is not None and count != expected:
            raise OSError("Incomplete download (Content-Length mismatch)")
        return b""

    limit = ERROR_LIMIT if status >= 300 or output is not None else RESPONSE_LIMIT
    parts, size = [], 0
    while size < limit:
        chunk = response.read(min(CHUNK, limit - size))
        if not chunk:
            break
        parts.append(chunk)
        size += len(chunk)
    if limit == RESPONSE_LIMIT and size == limit and response.read(1):
        raise OSError("Response too large; use the streaming download interface")
    return b"".join(parts)


def _upload_stat(metadata: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        metadata.st_size, metadata.st_dev, metadata.st_ino,
        metadata.st_mtime_ns, metadata.st_ctime_ns,
    )


class Multipart:
    """A new iterator reopens files for each same-origin request replay."""
    def __init__(self, fields: dict[str, str], files: dict[str, tuple[str, str]]) -> None:
        self.boundary = "----NAIJ" + uuid.uuid4().hex
        self.parts = []
        self.length = 0
        for name, value in fields.items():
            self._literal(f'--{self.boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, (path, content_type) in files.items():
            filename = Path(path).name.replace('"', "_").replace("\r", "_").replace("\n", "_")
            self._literal(f'--{self.boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode())
            # Query an open handle both here and during replay. On Windows,
            # path stat and descriptor stat can report different file IDs.
            with open(path, "rb") as stream:
                metadata = os.fstat(stream.fileno())
            self.parts.append((path, _upload_stat(metadata)))
            self.length += metadata.st_size
            self._literal(b"\r\n")
        self._literal(f"--{self.boundary}--\r\n".encode())

    def _literal(self, value):
        self.parts.append(value)
        self.length += len(value)

    def __iter__(self):
        for part in self.parts:
            if isinstance(part, bytes):
                for start in range(0, len(part), CHUNK):
                    yield part[start : start + CHUNK]
                continue
            path, expected = part
            with open(path, "rb") as stream:
                fd = stream.fileno()
                if _upload_stat(os.fstat(fd)) != expected:
                    raise OSError("Upload file changed before replay")
                remaining = expected[0]
                while remaining:
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise OSError("Upload file changed during transfer")
                    remaining -= len(chunk)
                    yield chunk
                if _upload_stat(os.fstat(fd)) != expected:
                    raise OSError("Upload file changed during transfer")


def publish_staged(temporary: str, target: str, *, force: bool = False) -> None:
    if force:
        os.replace(temporary, target)
    else:
        try:
            os.link(temporary, target)
        except FileExistsError:
            raise RuntimeError(f"Refusing to overwrite existing file: {target}") from None


@contextmanager
def stage_file(directory: str):
    """Provide one destination-local file and publish it without copying."""
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".naij-download-", dir=directory)
    try:
        with os.fdopen(fd, "w+b") as out:
            def publish(target: str, *, force: bool = False) -> None:
                out.flush()
                os.fsync(out.fileno())
                out.close()
                publish_staged(temporary, target, force=force)

            yield out, publish
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def atomic_copy(source, target: str, *, force: bool = False) -> None:
    """Publish bytes or a seekable source without leaving a partial destination."""
    if os.path.lexists(target) and not force:
        raise RuntimeError(f"Refusing to overwrite existing file: {target}")
    with stage_file(os.path.dirname(os.path.abspath(target))) as (out, publish):
        if isinstance(source, bytes):
            out.write(source)
        else:
            source.seek(0)
            shutil.copyfileobj(source, out, CHUNK)
        publish(target, force=force)
