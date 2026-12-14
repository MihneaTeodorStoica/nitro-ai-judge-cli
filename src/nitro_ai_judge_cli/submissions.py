"""Submission creation, listing, feedback, polling, and final selection."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.parse
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Iterator

from . import cloud, config
from .api import (
    allows_public_fallback,
    api_request_text,
    body_json,
    error_preview,
    header_value,
    normalized_api_base,
    parse_singlefetch,
    request_text,
)
from .config import DEFAULT_SUBMISSION_PAGE_SIZE, MAX_PAGINATION_PAGES
from .state import (
    CredentialsError,
    load_context,
    load_state,
    mutate_context,
    selected_contest,
    selected_submission,
    selected_task,
)
from .ui import format_datetime_ms


class SubmissionWaitTimeout(RuntimeError):
    pass


_MODES = ("partial", "complete")
_PENDING_STATES = {"created", "in queue", "judging", "pending", "processing", "queued", "running"}


def _submission_id(value: dict[str, Any]) -> str:
    for key in ("submissionID", "submissionId", "id"):
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        if type(candidate) is int:
            return str(candidate)
    return ""


def get_username(state: dict[str, Any] | None) -> str:
    value = (state or {}).get("username")
    return value.strip() if isinstance(value, str) else ""


def cached_username() -> str | None:
    try:
        credentials = load_state()
    except CredentialsError:
        return None
    return get_username(credentials) if credentials else None


def submission_mode(item: dict[str, Any]) -> str:
    mode = item.get("_mode")
    if mode in _MODES:
        return mode
    return "complete" if "completeTaskScore" in item and "partialTaskScore" not in item else "partial"


def _with_mode(item: dict[str, Any], mode: str) -> dict[str, Any]:
    return item if item.get("_mode") == mode else {**item, "_mode": mode}


def submission_pending(item: dict[str, Any]) -> bool:
    state = item.get("state")
    return isinstance(state, str) and " ".join(
        state.casefold().replace("_", " ").replace("-", " ").split()
    ) in _PENDING_STATES


def submission_owner(item: dict[str, Any]) -> str:
    username = get_username(item)
    if username:
        return username
    author = item.get("author")
    if isinstance(author, str):
        return author.strip()
    return get_username(author if isinstance(author, dict) else None)


def _inferred_owner(items: list[dict[str, Any]]) -> str:
    owner = ""
    for item in items:
        if not isinstance(item, dict):
            continue
        candidate = submission_owner(item)
        if not candidate or (owner and candidate != owner):
            return ""
        owner = candidate
    return owner


def owned_submissions(items: list[dict[str, Any]], username: str | None) -> list[dict[str, Any]]:
    owner = _inferred_owner(items) if username is None else username.strip()
    return [item for item in items if submission_owner(item) == owner] if owner else []


def selected_submission_mode(
    context: dict[str, Any], submission_id: str, username: str | None,
) -> str | None:
    item = context.get("submission")
    if not isinstance(item, dict) or selected_submission(context) != submission_id:
        return None
    owner = submission_owner(item)
    if owner and username and owner != username:
        return None
    if item.get("_mode") in _MODES or "completeTaskScore" in item or "partialTaskScore" in item:
        return submission_mode(item)
    return None


def _submission_bucket(context: dict[str, Any]) -> dict[str, Any] | None:
    cache = context.get("cache")
    bucket = cache.get("submissions") if isinstance(cache, dict) else None
    return bucket if isinstance(bucket, dict) else None


def _submission_cache_owners(context: dict[str, Any]) -> dict[str, str] | None:
    owners = context.get("submission_cache_owners")
    return owners if isinstance(owners, dict) else None


def cache_submission_query(
    task_key: str,
    items: list[dict[str, Any]],
    *,
    username: str | None,
    author: str | None,
    page: int | None,
    page_size: int,
    mode: str,
    complete: bool = True,
) -> None:
    query_key = task_key + "?" + urllib.parse.urlencode(
        {"author": author or "", "page": page if page is not None else "all",
         "page_size": page_size, "mode": mode}
    )
    rows = items
    for index, item in enumerate(items):
        normalized = _with_mode(item, mode if mode in _MODES else submission_mode(item))
        if normalized is not item:
            if rows is items:
                rows = items.copy()
            rows[index] = normalized

    def update(context: dict[str, Any]) -> None:
        bucket = _submission_bucket(context)
        if bucket is None:
            cache = context.get("cache")
            if not isinstance(cache, dict):
                cache = context["cache"] = {}
            bucket = cache["submissions"] = {}
        bucket[query_key] = rows
        if complete and page is None and mode == "both" and username and author == username:
            bucket[task_key] = owned_submissions(rows, username)
            owners = _submission_cache_owners(context)
            if owners is None:
                owners = context["submission_cache_owners"] = {}
            owners[task_key] = username

    mutate_context(update)


def cached_submission_snapshot(
    task_key: str, username: str | None, *, context: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]]] | None:
    if context is None:
        context = load_context()
    bucket = _submission_bucket(context)
    rows = bucket.get(task_key) if bucket is not None else None
    if not isinstance(rows, list):
        return None
    owner = (_submission_cache_owners(context) or {}).get(task_key) or _inferred_owner(rows)
    if not isinstance(owner, str) or not owner or (username is not None and owner != username):
        return None
    return owner, [
        _with_mode(item, submission_mode(item))
        for item in rows if isinstance(item, dict) and submission_owner(item) == owner
    ]


def cached_owned_submissions(
    task_key: str, username: str | None, *, context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    snapshot = cached_submission_snapshot(task_key, username, context=context)
    return snapshot[1] if snapshot is not None else []


def owned_submission_reference(context: dict[str, Any], username: str | None) -> str | None:
    reference = selected_submission(context)
    if not reference or username == "":
        return None
    selected = context.get("submission")
    owner = submission_owner(selected) if isinstance(selected, dict) else ""
    if owner and username is not None:
        return reference if owner == username else None
    contest = selected_contest(context)
    task_id = selected_task(context)
    if contest and task_id and cached_submission_selection("/".join((*contest, task_id)), username, context=context):
        return reference
    return None


def cached_submission_selection(
    task_key: str, username: str | None, *, context: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]] | None:
    if context is None:
        context = load_context()
    contest = selected_contest(context)
    task_id = selected_task(context)
    submission_id = selected_submission(context)
    if not (submission_id and contest and task_id and "/".join((*contest, task_id)) == task_key):
        return None
    selected = context.get("submission")
    selected = selected if isinstance(selected, dict) else {}
    selected_owner = submission_owner(selected)
    snapshot = cached_submission_snapshot(task_key, username, context=context)
    owner = snapshot[0] if snapshot is not None else username or selected_owner
    if not owner or (selected_owner and selected_owner != owner):
        return None

    mode = selected_submission_mode(context, submission_id, owner)
    rows = snapshot[1] if snapshot is not None else []
    for candidate_mode in (mode,) if mode else reversed(_MODES):
        for item in rows:
            if str(item.get("id")) == submission_id and submission_mode(item) == candidate_mode:
                # A refreshed list owns the final flag, even if a saved detail is older.
                detail = {**item, **selected, "_mode": candidate_mode}
                if "isFinal" in item:
                    detail["isFinal"] = item["isFinal"]
                return owner, detail
    if selected_owner == owner:
        return owner, _with_mode(selected, submission_mode(selected))
    return None


def update_cached_submission_final(
    task_key: str, submission_id: str, final: bool, *, username: str | None,
) -> None:
    if not username:
        return

    def update(context: dict[str, Any]) -> None:
        owned_copy = False
        bucket = _submission_bucket(context)
        owners = _submission_cache_owners(context)
        stale: list[str] = []
        if bucket is not None:
            for key, items in bucket.items():
                scope, _, query = key.partition("?")
                if scope != task_key or not isinstance(items, list):
                    continue
                declared_owner = (
                    urllib.parse.parse_qs(query).get("author", [""])[0]
                    if query else (owners or {}).get(task_key)
                )
                for item in items:
                    if not isinstance(item, dict) or str(item.get("id")) != submission_id:
                        continue
                    owner = submission_owner(item)
                    if owner == username:
                        item["isFinal"] = final
                        owned_copy = True
                    elif not owner or not declared_owner or declared_owner == username:
                        stale.append(key)
                        break
            for key in stale:
                del bucket[key]
                if key == task_key and owners is not None:
                    owners.pop(task_key, None)

        contest = selected_contest(context)
        task_id = selected_task(context)
        if not (contest and task_id and "/".join((*contest, task_id)) == task_key):
            return
        selected = context.get("submission")
        if isinstance(selected, dict) and selected_submission(context) == submission_id:
            owner = submission_owner(selected)
            if owner == username or (not owner and owned_copy):
                selected["isFinal"] = final

    mutate_context(update)

def _submission_response(status: int, body: str) -> dict[str, Any]:
    if not 200 <= status < 300:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
    parsed = body_json(body)
    if not isinstance(parsed, dict):
        raise RuntimeError("Could not parse submission response")
    if not _submission_id(parsed):
        raise RuntimeError("Submission response did not contain an ID")
    return parsed

def load_submission_metadata(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    username: str,
    task_id: str,
) -> dict[str, Any] | None:
    if not username:
        return None
    status, body, _ = api_request_text(
        path=f"/organization/{org}/competition/{comp}/participant/{username}/submissionMetadata",
        bearer=bearer,
        params={"task_id": task_id},
    )
    if status != 200:
        return None
    data = body_json(body)
    return data if isinstance(data, dict) else None

class SubmissionPathError(RuntimeError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


class ProxySubmissionError(RuntimeError):
    def __init__(self, message: str, output: str = ""):
        super().__init__(message)
        self.output = output


def validate_submission_paths(output: str, source: str | None, *, proxy: bool) -> None:
    if not output:
        raise SubmissionPathError("output", "Enter an output file.")
    if proxy and not source:
        raise SubmissionPathError("source", "Enter a source file (--source is required for the submission proxy).")


def _workspace_path(value: str, workspace: str, *, field: str) -> str:
    error = SubmissionPathError(
        field, f"The {field} file must be inside the notebook workspace ({workspace})."
    )
    if (
        "\\" in value
        or PureWindowsPath(value).drive
        or ".." in value.split("/")
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)
    ):
        raise error
    root = PurePosixPath(workspace)
    path = root / value[2:] if value.startswith("~/") else PurePosixPath(value)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            raise error from None
    if not path.parts or value == "~":
        raise error
    return path.as_posix()


def _proxy_feedback(value: Any, secrets: tuple[str, ...], limit: int) -> str:
    if not isinstance(value, str):
        return ""
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[redacted]")
    truncated = len(value) > limit
    text = "".join(char for char in value[:limit] if char.isprintable() or char in "\n\t").strip()
    return f"{text}\n[truncated]" if truncated else text


async def _proxy_post(
    url: str, headers: dict[str, str], payload: dict[str, str]
) -> tuple[int, str]:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=900, connect=30, sock_connect=30, ceil_threshold=901)
    limit = 1024 * 1024
    try:
        async with aiohttp.ClientSession(
            timeout=timeout, cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False
        ) as transport:
            async with transport.post(
                url, headers=headers, json=payload, allow_redirects=False
            ) as response:
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    if len(body) + len(chunk) > limit:
                        raise ProxySubmissionError(
                            "Proxy receipt exceeded the response limit. Check `naij submissions` before retrying."
                        )
                    body.extend(chunk)
                return response.status, body.decode("utf-8", errors="replace")
    except (asyncio.TimeoutError, aiohttp.ClientError, OSError):
        raise ProxySubmissionError(
            "The submission proxy did not return a complete receipt. Check `naij submissions` before retrying."
        ) from None


def _submit_through_proxy(
    bearer: str, task_id: str, output: str, source: str, note: str, *, expand_legacy_paths: bool
) -> dict[str, Any]:
    proxy_url = normalized_api_base(config.runtime().api_base_url)
    if proxy_url is None:
        raise ProxySubmissionError("Invalid Contestant Cloud submission proxy URL.")
    if not bearer or any(not 33 <= ord(char) <= 126 for char in bearer):
        raise ProxySubmissionError("Invalid Judge access token. Sign in again before submitting.")
    headers = {"Accept-Encoding": "identity"}
    if origin := cloud.relay_origin(proxy_url):
        headers["Origin"] = origin
    session = cloud.load_session(proxy_url, get_username(load_state()))
    command = cloud.sign_in_command(proxy_url)
    secrets = (bearer,)
    if session is not None:
        command = cloud.sign_in_command(proxy_url, session.pair.notebook_url)
        output = _workspace_path(output, session.workspace, field="output")
        source = _workspace_path(source, session.workspace, field="source")
        cloud.revalidate_session(session, bearer)
        headers["Cookie"] = session.cookie_header
        secrets += (session.cookie_header.partition("=")[2],)

    status, body, _ = api_request_text(
        path="/submission-status", bearer=bearer, headers=headers,
        timeout=5, follow_redirects=False,
    )
    if status == 200:
        state = body_json(body)
        if not isinstance(state, dict) or type(state.get("running")) is not bool:
            raise ProxySubmissionError("Invalid response from the submission-status endpoint.")
        if state["running"]:
            raise ProxySubmissionError("A submission is already running on this proxy. Wait for it to finish.")
        if session is None:
            raise cloud.CloudSessionRequired(f"Sign in to the Contestant Cloud notebook first: {command}")
    elif status in {301, 302, 303, 307, 308}:
        raise cloud.CloudSessionRequired(f"Notebook session is unavailable. Sign in again: {command}")
    elif session is not None or status not in {404, 405}:
        reason = f"HTTP {status}" if status else "unreachable"
        raise ProxySubmissionError(f"Could not check the submission proxy ({reason}); no submission sent.")
    elif expand_legacy_paths:
        output = os.path.normpath(os.path.expanduser(output))
        source = os.path.normpath(os.path.expanduser(source))

    # The short status check never sends a POST or cancels active work.
    headers["Authorization"] = f"Bearer {bearer}"
    path = f"/task/{urllib.parse.quote(str(task_id), safe='')}/submit"
    status, raw = asyncio.run(_proxy_post(proxy_url + path, headers, {
        "outputPath": output, "sourceCodePath": source, "note": note,
    }))
    parsed = body_json(raw)
    fields = parsed if isinstance(parsed, dict) else {}
    output_text = _proxy_feedback(fields.get("prejudgingScriptOutput"), secrets, 8192)
    message = _proxy_feedback(fields.get("error") or fields.get("message") or fields.get("detail"), secrets, 512)
    if status in {301, 302, 303, 307, 308} or (
        status in {400, 401, 403, 502}
        and "redirected to login" in message.casefold()
    ):
        raise cloud.CloudSessionRequired(f"Notebook session was lost. Sign in again: {command}")
    if not 200 <= status < 300:
        raise ProxySubmissionError(f"HTTP {status}: {message}" if message else f"HTTP {status}", output_text)
    if not isinstance(parsed, dict):
        raise ProxySubmissionError(
            "Could not parse submission response. Check `naij submissions` before retrying.", output_text,
        )
    if not _submission_id(parsed):
        raise ProxySubmissionError(
            "Submission response did not contain an ID. Check `naij submissions` before retrying.", output_text,
        )
    parsed.pop("error", None)
    parsed.pop("detail", None)
    if message:
        parsed["message"] = message
    else:
        parsed.pop("message", None)
    if output_text:
        parsed["prejudgingScriptOutput"] = output_text
    else:
        parsed.pop("prejudgingScriptOutput", None)
    return parsed


def create_submission(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    output_path: str,
    source_path: str | None,
    note: str,
    *,
    expand_legacy_paths: bool = False,
) -> dict[str, Any]:
    note = note.strip() or "naij"
    proxy = config.runtime().submission_proxy
    validate_submission_paths(output_path, source_path, proxy=proxy)
    if proxy:
        assert source_path is not None
        return _submit_through_proxy(
            bearer, task_id, output_path, source_path, note, expand_legacy_paths=expand_legacy_paths,
        )

    task_path = f"/organization/{org}/competition/{comp}/task/{task_id}"
    status, body, _ = api_request_text(path=task_path, bearer=bearer)
    if status == 200:
        metadata = body_json(body)
        if not isinstance(metadata, dict):
            raise RuntimeError("Could not parse task metadata before submitting")
        task = metadata["task"] if isinstance(metadata.get("task"), dict) else metadata
        if task.get("hasPreJudgingScript") is True:
            raise RuntimeError(
                "This task requires Contestant Cloud pre-judging. Submit from the "
                "competition notebook, or use naij with its Contestant Cloud submission proxy."
            )
    elif status not in {404, 405}:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

    from .transfers import Multipart
    files = {"output": (output_path, "text/csv")}
    if source_path:
        files["sourceCode"] = (source_path, "text/x-python")
    data = Multipart({"note": note}, files)
    boundary = data.boundary
    status, body, _ = api_request_text(
        path=f"{task_path}/submit",
        bearer=bearer,
        method="POST",
        data=data,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Content-Length": str(data.length)},
        timeout=300,
    )
    return _submission_response(status, body)

def resolve_submission_id(
    submission_id: str,
    cookies: tuple[str, str],
    bearer: str,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    mode: str | None = None,
) -> str:
    if "-" in submission_id or not (org and comp and task_id):
        return submission_id

    author = cached_username() or None
    candidates: set[str] = set()
    for current_mode in _MODES if mode is None else (mode,):
        items, _ = load_submissions(
            cookies,
            bearer,
            org,
            comp,
            task_id,
            author=author,
            page=None,
            page_size=DEFAULT_SUBMISSION_PAGE_SIZE,
            mode=current_mode,
        )
        for item in owned_submissions(items, author) if author else items:
            candidate = str(item["id"]) if item.get("id") is not None else ""
            if candidate == submission_id:
                return candidate
            if candidate.endswith(submission_id):
                candidates.add(candidate)

    if len(candidates) == 1:
        return candidates.pop()
    if len(candidates) > 1:
        raise RuntimeError(
            f"Multiple submissions match short id '{submission_id}': {', '.join(sorted(candidates))}"
        )
    raise RuntimeError(f"Could not resolve short submission id '{submission_id}'")

def _legacy_submission_data(body: str, route: str) -> dict[str, Any]:
    parsed = parse_singlefetch(body)
    root = parsed[0] if isinstance(parsed, list) and parsed else parsed
    loader = root.get(route) if isinstance(root, dict) else None
    data = loader.get("data") if isinstance(loader, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError("Could not parse legacy submission data")
    return data


def load_submission(
    submission_id: str,
    cookies: tuple[str, str],
    bearer: str,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    encoded_id = urllib.parse.quote(submission_id, safe="")
    for current_mode in (mode,) if mode is not None else reversed(_MODES):
        status, body, _ = api_request_text(
            path=f"/submission/{encoded_id}",
            bearer=bearer,
            params={"scoring_mode": current_mode},
        )
        if status == 200:
            parsed = body_json(body)
            if isinstance(parsed, dict) and parsed.get("id") is not None:
                return _with_mode(parsed, current_mode)
            raise RuntimeError("Could not parse submission details")
        if status not in {404, 405}:
            raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

    if not (org and comp and task_id and allows_public_fallback(status)):
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
    status, body, _ = request_text(
        path=f"/competitions/{org}/{comp}/{task_id}/submissions/{encoded_id}.data",
        cookies=cookies,
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
    data = _legacy_submission_data(body, "routes/task/submission/index")
    submission = data.get("submission")
    if not isinstance(submission, dict) or submission.get("id") is None:
        raise RuntimeError("Could not parse submission details")
    if mode == "complete" and "completeTaskScore" not in submission and submission_mode(submission) != "complete":
        raise RuntimeError("Complete scoring details are not available")
    if mode == "partial":
        submission = {key: value for key, value in submission.items() if not key.startswith("complete")}
    return _with_mode(submission, mode or submission_mode(submission))

def load_submissions(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    *,
    author: str | None,
    page: int | None,
    page_size: int,
    mode: str,
) -> tuple[list[dict[str, Any]], int]:
    mode_key = "partialSubmissions" if mode == "partial" else "completeSubmissions"
    first_page = 1 if page is None else page
    legacy = False

    def last_page(value: Any) -> int:
        try:
            return max(int(value), 1)
        except (ValueError, TypeError, OverflowError) as exc:
            raise RuntimeError("Could not parse submission pagination") from exc

    def decode_rows(items: Any) -> list[dict[str, Any]]:
        if not isinstance(items, list) or not all(
            isinstance(item, dict) and item.get("id") is not None for item in items
        ):
            raise RuntimeError("Could not parse submissions")
        for item in items:
            item["_mode"] = mode
        return items

    def fetch_page(target_page: int) -> tuple[list[dict[str, Any]], int]:
        nonlocal legacy
        params = {"author": author, "page": target_page, "page_size": page_size}
        if not legacy:
            status, body, headers = api_request_text(
                path=f"/organization/{org}/competition/{comp}/task/{task_id}/submissions",
                bearer=bearer,
                params={**params, "scoring_mode": mode},
            )
            if status == 200:
                result = body_json(body)
                items = result
                metadata = result if isinstance(result, dict) else {}
                if isinstance(result, dict):
                    items = next((result[key] for key in ("data", "items", "submissions", mode_key) if key in result), None)
                    if isinstance(items, dict):
                        metadata = items
                        items = items.get("data", items.get("items"))
                count = header_value(headers, "x-pagination-pagecount")
                if count is None:
                    count = metadata.get("lastPage", metadata.get("last_page"))
                if count is None and isinstance(result, dict):
                    count = result.get("lastPage", result.get("last_page"))
                return decode_rows(items), last_page(1 if count is None else count)
            if target_page != first_page or not allows_public_fallback(status):
                raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
            legacy = True

        status, body, _ = request_text(
            path=f"/competitions/{org}/{comp}/{task_id}/submissions.data",
            cookies=cookies,
            params=params,
        )
        if status != 200:
            raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
        data = _legacy_submission_data(body, "routes/task/submission/list")
        payload = data.get(mode_key)
        if payload is not None and not isinstance(payload, dict):
            raise RuntimeError("Could not parse submissions")
        items = payload.get("data", []) if payload else []
        count = (payload or {}).get("lastPage", data.get("lastPage", 1))
        return decode_rows(items), last_page(count)

    items, reported_pages = fetch_page(first_page)
    if page is not None:
        return items, reported_pages

    bound = min(reported_pages, MAX_PAGINATION_PAGES)
    if bound <= 1:
        return items, bound
    if not items:
        raise RuntimeError("Submission pagination returned an empty page before completion; request a specific page with --page")
    seen_pages = {tuple(str(item["id"]) for item in items)}
    for next_page in range(2, bound + 1):
        page_items, _ = fetch_page(next_page)
        signature = tuple(str(item["id"]) for item in page_items)
        if not page_items or signature in seen_pages:
            raise RuntimeError("Submission pagination stopped making progress; request a specific page with --page")
        items.extend(page_items)
        seen_pages.add(signature)
    return items, bound


def iter_submission_modes(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str,
    *, author: str | None, page: int | None, page_size: int, mode: str,
) -> Iterator[tuple[str, list[dict[str, Any]], int]]:
    for current_mode in _MODES if mode == "both" else (mode,):
        items, last_page = load_submissions(
            cookies, bearer, org, comp, task_id,
            author=author, page=page, page_size=page_size, mode=current_mode,
        )
        yield current_mode, items, last_page

def submission_score(submission: dict[str, Any], mode: str) -> str:
    key = "completeTaskScore" if mode == "complete" else "partialTaskScore"
    value = submission.get(key)
    return "In Queue" if value is None else f"{value} / 100"

def print_submissions(items: list[dict[str, Any]], mode: str) -> None:
    if not items:
        print("No submissions found")
        return
    for submission in items:
        short_id = str(submission.get("id", "")).split("-")[-1]
        timestamp = format_datetime_ms(submission.get("timestamp"))
        state = submission.get("state") or "?"
        final = " final" if submission.get("isFinal") else ""
        print(
            f"[{short_id}] {timestamp} | {submission_score(submission, mode)} | {state}{final}"
        )

def print_submission_details(submission: dict[str, Any]) -> None:
    print(f"Submission: {submission.get('id')}")
    print(f"User: {submission_owner(submission) or '?'}")
    print(f"Timestamp: {format_datetime_ms(submission.get('timestamp'))}")
    print(f"State: {submission.get('state')}")
    print(f"Final: {submission.get('isFinal')}")
    verdict = submission.get("verdictMessage") or "Success"
    print(f"Verdict: {verdict}")
    note = submission.get("note")
    if note:
        print(f"Note: {note}")
    print(f"Partial Score: {submission_score(submission, 'partial')}")
    if "completeTaskScore" in submission:
        print(f"Complete Score: {submission_score(submission, 'complete')}")
    subtasks = submission.get("subtasks") or []
    if subtasks:
        def value_at(key: str, index: int) -> Any:
            values = submission.get(key)
            return values[index] if isinstance(values, list) and index < len(values) else None

        print("\nSubtasks:")
        for index, subtask in enumerate(subtasks):
            metric = subtask.get("metricName") or "metric"
            max_score = subtask.get("maximumScore") or "?"
            partial_score = value_at("partialSubtaskScores", index)
            partial_metric = value_at("partialSubtaskMetricValues", index)
            line = f"  #{subtask.get('id')} partial {partial_score}/{max_score}"
            if partial_metric is not None:
                line += f" | {metric}: {partial_metric}"
            if submission.get("completeTaskScore") is not None:
                complete_score = value_at("completeSubtaskScores", index)
                complete_metric = value_at("completeSubtaskMetricValues", index)
                line += f" | complete {complete_score}/{max_score}"
                if complete_metric is not None:
                    line += f" | {metric}: {complete_metric}"
            print(line)

def poll_submission_feedback(
    cookies: tuple[str, str],
    bearer: str,
    submission_id: str,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    mode: str | None = None,
    interval: int = 3,
    timeout: int = 180,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        submission = load_submission(
            submission_id,
            cookies,
            bearer,
            org=org,
            comp=comp,
            task_id=task_id,
            mode=mode,
        )
        if not submission_pending(submission):
            return submission
        if mode is None and submission.get("_mode") in _MODES:
            mode = submission["_mode"]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SubmissionWaitTimeout("Timed out waiting for submission feedback")
        print("Waiting for feedback...", file=sys.stderr, flush=True)
        time.sleep(min(interval, remaining))

def set_submission_final(
    cookies: tuple[str, str], bearer: str, submission_id: str, final: bool
) -> None:
    action = "setFinal" if final else "unsetFinal"
    status, body, _ = api_request_text(
        path=f"/submission/{urllib.parse.quote(submission_id, safe='')}/{action}",
        bearer=bearer,
        method="POST",
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

def cmd_submit(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    output_path: str,
    source_path: str | None,
    note: str,
    wait: bool,
    wait_timeout: int = 180,
) -> int:
    try:
        submission = create_submission(
            cookies, bearer, org, comp, task_id, output_path, source_path, note
        )
    except (RuntimeError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        if isinstance(e, ProxySubmissionError) and e.output:
            print(e.output, file=sys.stderr)
        return 1

    if config.runtime().submission_proxy:
        if message := submission.get("message"):
            print(message)
        if script_output := submission.get("prejudgingScriptOutput"):
            print(script_output)
    created_submission_id = _submission_id(submission)
    index = submission.get("submissionConsumptionIndex")
    print(f"Submission ID: {created_submission_id}")
    if index is not None:
        print(f"Submission Count: {index}")

    if wait and created_submission_id:
        return cmd_wait_submission(
            cookies,
            bearer,
            created_submission_id,
            org=org,
            comp=comp,
            task_id=task_id,
            timeout=wait_timeout,
        )
    return 0


def cmd_wait_submission(
    cookies: tuple[str, str],
    bearer: str,
    submission_id: str,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    mode: str | None = None,
    timeout: int = 180,
) -> int:
    try:
        feedback = poll_submission_feedback(
            cookies,
            bearer,
            submission_id,
            org=org,
            comp=comp,
            task_id=task_id,
            mode=mode,
            timeout=timeout,
        )
    except SubmissionWaitTimeout as e:
        print(f"Error: {e}")
        mode_option = f" --mode {mode}" if mode else ""
        print(f"Hint: retry with `naij submission {submission_id} --wait{mode_option}`.")
        return 2
    except KeyboardInterrupt:
        print("\nWaiting interrupted; the remote submission was not cancelled.")
        return 130
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    print()
    print_submission_details(feedback)
    return 0

def cmd_submissions(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    *,
    author: str | None,
    page: int | None,
    page_size: int,
    mode: str,
    username: str | None = None,
) -> int:
    cached: list[dict[str, Any]] = []
    complete = True
    try:
        for index, (current_mode, items, last_page) in enumerate(iter_submission_modes(
            cookies, bearer, org, comp, task_id, author=author, page=page, page_size=page_size, mode=mode,
        )):
            if mode == "both":
                if index:
                    print()
                print(f"{current_mode.upper()} submissions (pages: {last_page})")
            print_submissions(items, current_mode)
            cached.extend(items)
            complete &= last_page < MAX_PAGINATION_PAGES
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    cache_submission_query(
        f"{org}/{comp}/{task_id}", cached, username=username, author=author,
        page=page, page_size=page_size, mode=mode, complete=complete,
    )
    return 0

def cmd_submission(
    cookies: tuple[str, str],
    bearer: str,
    submission_id: str,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    mode: str | None = None,
    wait: bool = False,
    wait_timeout: int = 180,
) -> int:
    try:
        submission_id = resolve_submission_id(
            submission_id,
            cookies,
            bearer,
            org=org,
            comp=comp,
            task_id=task_id,
            mode=mode,
        )
        if wait:
            return cmd_wait_submission(
                cookies,
                bearer,
                submission_id,
                org=org,
                comp=comp,
                task_id=task_id,
                mode=mode,
                timeout=wait_timeout,
            )
        submission = load_submission(
            submission_id, cookies, bearer, org=org, comp=comp, task_id=task_id, mode=mode,
        )
    except RuntimeError as e:
        print(f"Error: {e}")
        if not (org and comp and task_id):
            print(
                "Hint: try again with --org ORG --comp COMP --task-id TASK_ID if direct lookup is unavailable."
            )
        return 1
    print_submission_details(submission)
    return 0

def cmd_set_final(
    cookies: tuple[str, str],
    bearer: str,
    submission_id: str,
    final: bool,
    *,
    org: str | None = None,
    comp: str | None = None,
    task_id: str | None = None,
    username: str | None = None,
) -> int:
    try:
        submission_id = resolve_submission_id(
            submission_id,
            cookies,
            bearer,
            org=org,
            comp=comp,
            task_id=task_id,
        )
        set_submission_final(cookies, bearer, submission_id, final)
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    if org and comp and task_id:
        update_cached_submission_final(f"{org}/{comp}/{task_id}", submission_id, final, username=username)
    print(f"Submission {submission_id} {'set as' if final else 'unset as'} final")
    return 0
