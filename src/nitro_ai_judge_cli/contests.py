"""Competition, task, task-file, and download operations."""

from __future__ import annotations

from html.parser import HTMLParser
import json
import lzma
import os
import re
import stat
import sys
import threading
import tempfile
import time
from typing import Any, TextIO
import urllib.parse
import zipfile
import zlib

from .api import (
    AuthenticationRedirect,
    AuthenticationRequired,
    allows_public_fallback,
    api_request_bytes,
    api_request_text,
    body_json,
    error_preview,
    header_value,
    int_payload,
    list_payload,
    normalized_api_base,
    parse_singlefetch,
    request,
    request_text,
)
from .config import BASE_URL, DEFAULT_PAGE_SIZE, TASK_FILE_CATEGORIES, DEFAULT_TASK_FILE_CATEGORIES, MAX_PAGINATION_PAGES, runtime
from .state import load_context, mutate_context, update_cache
from .transfers import CHUNK, atomic_copy, publish_staged, stage_file
from .ui import _start_spinner, _stop_spinner, format_datetime_ms

ZIP_BOMB_MAX_FILES = 10_000
ZIP_BOMB_MAX_UNCOMPRESSED_BYTES = 5 * 1024**3
ZIP_BOMB_MAX_COMPRESSION_RATIO = 200
ZIP_BOMB_RATIO_MIN_BYTES = 100 * 1024**2

class TaskFileLinkParser(HTMLParser):
    def __init__(self, org: str, comp: str, task_id: str) -> None:
        super().__init__()
        self.org = org
        self.comp = comp
        self.task_id = str(task_id)
        self.links: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if not href:
            return
        category = task_file_category_from_href(self.org, self.comp, self.task_id, href)
        if category and category not in self.links:
            self.links[category] = href

def contest_phase(competition: dict[str, Any], now_ms: float | None = None) -> str:
    if now_ms is None:
        now_ms = time.time() * 1000

    start = competition.get("competitionStart")
    end = competition.get("competitionEnd")
    if isinstance(start, (int, float)) and now_ms < start:
        return "Upcoming"
    if isinstance(end, (int, float)) and now_ms >= end:
        return "Ended"
    return "Ongoing"

def grouped_competitions(
    competitions: list[dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    now_ms = time.time() * 1000
    groups: list[tuple[str, list[dict[str, Any]]]] = [
        ("Ongoing", []),
        ("Upcoming", []),
        ("Ended", []),
    ]
    grouped = {label: items for label, items in groups}
    for competition in competitions:
        grouped[contest_phase(competition, now_ms)].append(competition)
    return [(label, items) for label, items in groups if items]

_TASK_FILE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_TASK_FILE_ALIASES = {"starter_kit": "custom_archive"}
_PRIVATE_FILE_KEYS = {
    "ground_truth", "groundtruth", "pre_judging_script", "prejudging_script",
    "pre_judging", "prejudging", "pre_judge", "pre_judge_script",
}


def normalize_task_file_category(category: str) -> str:
    """Resolve built-in labels and aliases without rewriting opaque keys."""
    value = category.strip(" ")
    if not value.isascii():
        raise ValueError(f"invalid file category {category!r}")
    normalized = value.lower().replace("-", "_").replace(" ", "_")
    normalized = _TASK_FILE_ALIASES.get(normalized, normalized)
    if normalized in TASK_FILE_CATEGORIES:
        return normalized
    if normalized not in _PRIVATE_FILE_KEYS and _TASK_FILE_KEY.fullmatch(value):
        return value
    raise ValueError(f"invalid file category {category!r}")


def task_file_label(category: str) -> str:
    return TASK_FILE_CATEGORIES.get(category, category)


def _advertised_task_file_category(value: Any) -> str | None:
    if isinstance(value, str) and _TASK_FILE_KEY.fullmatch(value):
        try:
            return normalize_task_file_category(value)
        except ValueError:
            pass
    return None

_RESERVED_FILE_NAMES = {
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"{prefix}{number}" for prefix in ("COM", "LPT") for number in "123456789¹²³"),
}
_MAX_FILE_NAME_BYTES = 255


def _safe_file_name(name: str) -> bool:
    return (
        bool(name)
        and name.isprintable()
        and not name.endswith((" ", "."))
        and not any(char in name for char in '<>:"/\\|?*')
        and name.partition(".")[0].rstrip(" ").upper() not in _RESERVED_FILE_NAMES
        and len(name.encode("utf-8")) <= _MAX_FILE_NAME_BYTES
    )


def filename_from_content_disposition(value: str) -> str | None:
    params = {}
    for part in re.finditer(r';\s*([^=;\s]+)\s*=\s*(?:"([^"]*)"|([^;]*))', value):
        name, quoted, unquoted = part.groups()
        params[name.lower()] = quoted if quoted is not None else unquoted.strip()
    filename = params.get("filename")
    extended = params.get("filename*")
    if extended:
        parts = extended.split("'", 2)
        if len(parts) == 3 and parts[0].lower() in {"utf-8", "iso-8859-1"}:
            try:
                filename = urllib.parse.unquote(parts[2], encoding=parts[0], errors="strict")
            except UnicodeDecodeError:
                pass
    if not filename:
        return None
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    return filename if _safe_file_name(filename) else None

def task_file_category_from_href(
    org: str, comp: str, task_id: str, href: str
) -> str | None:
    if any(ord(char) <= 32 or ord(char) == 127 for char in href) or "\\" in href:
        return None
    try:
        parsed = urllib.parse.urlsplit(href)
        if parsed.scheme or href.startswith("//"):
            origin = f"{parsed.scheme or 'https'}://{parsed.netloc}"
            if normalized_api_base(origin) != BASE_URL:
                return None
    except ValueError:
        return None

    task_id = str(task_id)
    if any(segment in {"", ".", ".."} or "/" in segment or "\\" in segment for segment in (org, comp, task_id)):
        return None
    parts = parsed.path.split("/")
    org, comp = _quoted_contest(org, comp)
    route_id = urllib.parse.quote(task_id, safe="")
    if (
        len(parts) != 7
        or parts[:5] != ["", "competitions", org, comp, route_id]
        or parts[6] != "download"
    ):
        return None
    return _advertised_task_file_category(parts[5])

def generic_task_filename(filename: str) -> bool:
    stem, _ = os.path.splitext(os.path.basename(filename))
    return stem.lower() in {"file", "download", "pre_judging_script"}

def task_file_content_type(headers: dict[str, str]) -> str:
    for key, value in headers.items():
        if key.lower() == "content-type":
            return value.lower()
    return ""

def task_file_extension(
    category: str, headers: dict[str, str], body: bytes | None = None
) -> str:
    filename = ""
    for key, value in headers.items():
        if key.lower() == "content-disposition":
            filename = filename_from_content_disposition(value) or ""
            break
    _, extension = os.path.splitext(filename)

    if body:
        stripped = body.lstrip()
        if stripped.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            return ".zip"
        if stripped.startswith(b"{"):
            try:
                parsed = json.loads(body.decode("utf-8"))
            except (ValueError, RecursionError):
                parsed = None
            if (
                isinstance(parsed, dict)
                and isinstance(parsed.get("cells"), list)
                and isinstance(parsed.get("metadata"), dict)
            ):
                return ".ipynb"

    if category == "pre_judging_script":
        return ".py"

    content_type = task_file_content_type(headers)
    if "text/csv" in content_type:
        return ".csv"
    if extension:
        return extension
    return ""

def task_file_name(
    category: str, headers: dict[str, str], body: bytes | None = None
) -> str:
    if category == "statement":
        return "TASK.md"
    for key, value in headers.items():
        if key.lower() == "content-disposition":
            filename = filename_from_content_disposition(value)
            if filename and not generic_task_filename(filename):
                return filename
    return f"{category}{task_file_extension(category, headers, body)}"

def response_is_html(body: bytes, headers: dict[str, str]) -> bool:
    content_type = ""
    for key, value in headers.items():
        if key.lower() == "content-type":
            content_type = value.lower()
            break
    return "text/html" in content_type or body.lstrip().lower().startswith(
        b"<!doctype html"
    )

def task_statement_markdown(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str
) -> bytes:
    statement = load_task_view(cookies, bearer, org, comp, task_id)["task"].get("statement")
    if not isinstance(statement, str):
        raise RuntimeError("The task statement is unavailable.")
    return statement.encode("utf-8")

def _site_loader_data(body: str, route: str) -> tuple[dict[str, Any], dict[str, Any]]:
    data = parse_singlefetch(body)
    root = data[0] if isinstance(data, list) and data else data
    layout = root.get(route) if isinstance(root, dict) else None
    loader = layout.get("data") if isinstance(layout, dict) else None
    if not isinstance(loader, dict):
        raise RuntimeError("Could not parse response")
    return loader, root


def _quoted_contest(org: str, comp: str) -> tuple[str, str]:
    return urllib.parse.quote(org, safe=""), urllib.parse.quote(comp, safe="")


def _has_task_id(task: Any) -> bool:
    task_id = task.get("id") if isinstance(task, dict) else None
    return type(task_id) is int or (isinstance(task_id, str) and bool(task_id))


def load_competitions_page(
    cookies: tuple[str, str],
    bearer: str,
    *,
    page: int,
    page_size: int,
    featured: bool | None,
) -> tuple[list[dict[str, Any]], int]:
    featured_value = None if featured is None else ("true" if featured else "false")
    params = {"page": page, "page_size": page_size, "featured": featured_value}
    status, body, headers = api_request_text(
        path="/competitions", bearer=bearer, params=params,
    )
    if status == 200:
        data = body_json(body)
        competitions = list_payload(data, "competitions", "items", "data")
        if competitions is None or not all(isinstance(item, dict) and item for item in competitions):
            raise RuntimeError("Unexpected competition data from Judge API")
        try:
            last_page = int(header_value(headers, "x-pagination-pagecount") or "0")
        except ValueError:
            last_page = 0
        if last_page <= 0:
            last_page = int_payload(
                data, "lastPage", "last_page", "totalPages", "total_pages", default=0,
            )
        if not last_page and len(competitions) < page_size:
            last_page = page
        return competitions, last_page
    if not allows_public_fallback(status):
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

    status, body, _ = request_text(
        path="/competitions.data", cookies=cookies, params=params,
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

    loader, _ = _site_loader_data(body, "routes/competitions/index")
    competitions = list_payload(loader, "competitions", "items")
    if competitions is None or not all(isinstance(item, dict) and item for item in competitions):
        raise RuntimeError("Unexpected competition data")
    return competitions, int_payload(loader, "lastPage")

def load_competitions(
    cookies: tuple[str, str],
    bearer: str,
    *,
    page: int | None,
    page_size: int,
    featured: bool | None,
    all_pages: bool = False,
) -> list[dict[str, Any]]:
    if page is not None and not all_pages:
        competitions, _ = load_competitions_page(
            cookies, bearer, page=page, page_size=page_size, featured=featured
        )
        return competitions

    competitions, last_page = load_competitions_page(
        cookies, bearer, page=1, page_size=page_size, featured=featured
    )
    all_competitions = list(competitions)
    if not competitions or last_page == 1:
        return all_competitions

    page_limit = min(
        max(last_page, 1) if last_page else MAX_PAGINATION_PAGES,
        MAX_PAGINATION_PAGES,
    )
    seen_pages = {repr(competitions)}
    for next_page in range(2, page_limit + 1):
        page_items, discovered_last_page = load_competitions_page(
            cookies,
            bearer,
            page=next_page,
            page_size=page_size,
            featured=featured,
        )
        signature = repr(page_items)
        if not page_items or signature in seen_pages:
            break
        all_competitions.extend(page_items)
        seen_pages.add(signature)
        if discovered_last_page and next_page >= min(
            discovered_last_page, MAX_PAGINATION_PAGES
        ):
            break
    return all_competitions

def print_competitions(competitions: list[dict[str, Any]]) -> None:
    for phase, phase_competitions in grouped_competitions(competitions):
        print(f"{phase}:")
        for competition in phase_competitions:
            org = competition.get("organizationSlug") or ""
            slug = competition.get("competitionSlug") or ""
            title = competition.get("title") or "?"
            print(f"[{org}/{slug}] {title}")
            start = competition.get("competitionStart")
            end = competition.get("competitionEnd")
            if start and end:
                print(f"  {format_datetime_ms(start)} -> {format_datetime_ms(end)}")
        print()

def cmd_contests(
    cookies: tuple[str, str],
    bearer: str,
    page: int | None,
    page_size: int,
    featured: bool | None,
    all_pages: bool = False,
) -> int:
    try:
        competitions = load_competitions(
            cookies,
            bearer,
            page=page,
            page_size=page_size,
            featured=featured,
            all_pages=all_pages,
        )
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    update_cache("contests", "all" if featured is None else "featured", competitions)
    print_competitions(competitions)
    return 0

def load_tasks(
    cookies: tuple[str, str], bearer: str, org: str, comp: str
) -> list[dict[str, Any]]:
    org, comp = _quoted_contest(org, comp)
    status, body, _ = api_request_text(
        path=f"/organization/{org}/competition/{comp}/tasks",
        bearer=bearer,
    )
    if status == 200:
        tasks = list_payload(body_json(body), "tasks", "items", "data")
        if tasks is None or not all(_has_task_id(task) for task in tasks):
            raise RuntimeError("Unexpected task list from Judge API")
        return tasks
    if not allows_public_fallback(status):
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")

    status, body, _ = request_text(
        path=f"/competitions/{org}/{comp}.data",
        cookies=cookies,
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {error_preview(body)}")
    loader, _ = _site_loader_data(body, "routes/competition/layout")
    tasks = loader.get("taskList")
    if not isinstance(tasks, list) or not all(_has_task_id(task) for task in tasks):
        raise RuntimeError("Unexpected task list")
    return tasks

def find_task(tasks: list[dict[str, Any]], token: str) -> dict[str, Any] | None:
    if token.isdigit() and 1 <= int(token) <= len(tasks):
        return tasks[int(token) - 1]
    lowered = token.casefold()
    for task in tasks:
        if str(task.get("id", "")).casefold() == lowered:
            return task
    for task in tasks:
        if str(task.get("title", "")).casefold() == lowered:
            return task
    return None

def task_number(tasks: list[dict[str, Any]], task_id: str) -> str:
    for number, task in enumerate(tasks, 1):
        if str(task.get("id")) == str(task_id):
            return str(number)
    return str(task_id)

def print_tasks(tasks: list[dict[str, Any]]) -> None:
    if not tasks:
        print("No tasks found")
        return
    for task_id, task in enumerate(tasks, 1):
        title = task.get("title") or "?"
        print(f"[{task_id}] {title}")
        synopsis = task.get("synopsis")
        if synopsis:
            print(f"  {synopsis}")

def cmd_tasks(cookies: tuple[str, str], bearer: str, org: str, comp: str) -> int:
    try:
        tasks = load_tasks(cookies, bearer, org, comp)
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    update_cache("tasks", f"{org}/{comp}", tasks)
    print_tasks(tasks)
    return 0

def load_task_view(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str
) -> dict[str, Any]:
    org, comp = _quoted_contest(org, comp)
    route_id = urllib.parse.quote(str(task_id), safe="")
    status, body, _ = api_request_text(
        path=f"/organization/{org}/competition/{comp}/task/{route_id}",
        bearer=bearer,
    )
    if status == 200:
        parsed = body_json(body)
        task = parsed.get("task", parsed) if isinstance(parsed, dict) else None
        if not _has_task_id(task) or str(task["id"]) != str(task_id):
            raise RuntimeError("Unexpected task detail from Judge API")
        return {"task": task, "loader": parsed, "root": parsed}
    if not (allows_public_fallback(status) and _task_route_unsupported(status, body)):
        raise _task_access_error(status, body)

    status, body, _ = request_text(
        path=f"/competitions/{org}/{comp}/{route_id}/view.data",
        cookies=cookies,
    )
    if status != 200:
        raise _task_access_error(status, body)

    loader, root = _site_loader_data(body, "routes/task/layout")
    task = loader.get("task")
    if not _has_task_id(task) or str(task["id"]) != str(task_id):
        raise RuntimeError("Task not found")
    return {"task": task, "loader": loader, "root": root}

def print_task(task_id: str, task: dict[str, Any]) -> None:
    print(f"# {task.get('title') or task_id}")
    print(f"ID: {task_id}")
    print()
    print(task.get("statement") or "N/A")
    subtasks = task.get("subtasks") or []
    if subtasks:
        print(f"\nSubtasks: {len(subtasks)}")
        for index, subtask in enumerate(subtasks, 1):
            if isinstance(subtask, dict):
                title = subtask.get("title") or subtask.get("metricName") or "?"
                max_score = (
                    subtask.get("maxScore") or subtask.get("maximumScore") or "?"
                )
                print(f"  [{index}] {title} -- max: {max_score}")

def cmd_task(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    display_id: str | None = None,
) -> int:
    try:
        payload = load_task_view(cookies, bearer, org, comp, task_id)
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    print_task(display_id or task_id, payload["task"])
    return 0

class TaskFilePermissionError(RuntimeError):
    """The configured service refused access to this task or its files."""


def _task_access_error(status: int, body: str) -> RuntimeError:
    error_type = TaskFilePermissionError if status in {401, 403} else RuntimeError
    return error_type(f"HTTP {status}: {error_preview(body)}")


def _task_route_unsupported(status: int, body: str | bytes) -> bool:
    if status == 405:
        return True
    if status != 404:
        return False
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    parsed = body_json(body)
    message = parsed.get("message") if isinstance(parsed, dict) else body
    # A missing file/task is not evidence that the route is unsupported.
    return isinstance(message, str) and (
        message.strip().casefold() in {"", "not found", "404 not found"}
        or message.startswith("Cannot GET /")
    )


def cached_task_file_categories(
    org: str, comp: str, task_id: str, *, context: dict[str, Any] | None = None,
) -> list[str] | None:
    if context is None:
        context = load_context()
    cache = context.get("cache", {})
    bucket = cache.get("task_files") if isinstance(cache, dict) else None
    items = bucket.get(f"{org}/{comp}/{task_id}") if isinstance(bucket, dict) else None
    if not isinstance(items, list):
        return None
    return list(dict.fromkeys(
        category
        for item in items
        if isinstance(item, dict)
        and (category := _advertised_task_file_category(item.get("key"))) is not None
    ))


def _discard_task_file_categories(org: str, comp: str, task_id: str) -> None:
    key = f"{org}/{comp}/{task_id}"

    def discard(context: dict[str, Any]) -> None:
        cache = context.get("cache")
        bucket = cache.get("task_files") if isinstance(cache, dict) else None
        if isinstance(bucket, dict):
            bucket.pop(key, None)

    mutate_context(discard)


def _test_data_available(task: dict[str, Any], org: str, comp: str) -> bool:
    if task.get("publishTestDataDuringCompetition") is not False:
        return True
    now_ms = time.time() * 1000
    context = load_context()
    cache = context.get("cache")
    bucket = cache.get("contests") if isinstance(cache, dict) else None
    contests = [context.get("contest")]
    if isinstance(bucket, dict):
        for items in bucket.values():
            if isinstance(items, list):
                contests.extend(items)
    for contest in contests:
        if not isinstance(contest, dict):
            continue
        if (
            (contest.get("organizationSlug") or contest.get("org")) == org
            and (contest.get("competitionSlug") or contest.get("comp")) == comp
        ):
            end = contest.get("competitionEnd")
            if type(end) in (int, float):
                return end <= now_ms
    # A list response alone doesn't grant read permission on unpublished data.
    return False


def load_task_file_categories(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str
) -> list[str]:
    path = _task_file_api_path(org, comp, task_id)
    try:
        status, body, _ = api_request_text(path=f"{path}/contestantFiles", bearer=bearer)
        if status == 200:
            advertised = body_json(body)
            if not isinstance(advertised, list) or not all(isinstance(key, str) for key in advertised):
                raise RuntimeError("Unexpected contestantFiles response from Judge API.")
        elif allows_public_fallback(status) and _task_route_unsupported(status, body):
            advertised = None
        else:
            raise _task_access_error(status, body)

        task = load_task_view(cookies, bearer, org, comp, task_id)["task"]
        statement = task.get("statement")
        if statement is not None and not isinstance(statement, str):
            raise RuntimeError("Unexpected task statement from Judge API.")
        if advertised is None:
            advertised = load_task_file_links(cookies, org, comp, task_id)
        categories = dict.fromkeys(["statement"] if statement else [])
        for key in advertised:
            category = _advertised_task_file_category(key)
            if category and category != "statement":
                categories[category] = None
        if "test_data" in categories and not _test_data_available(task, org, comp):
            del categories["test_data"]
    except (AuthenticationRequired, AuthenticationRedirect, TaskFilePermissionError):
        _discard_task_file_categories(org, comp, task_id)
        raise
    update_cache("task_files", f"{org}/{comp}/{task_id}", [{"key": key} for key in categories])
    return list(categories)


def resolve_task_file_categories(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str,
    categories: list[str] | None,
) -> list[str]:
    if not categories:
        return load_task_file_categories(cookies, bearer, org, comp, task_id)
    normalized = list(dict.fromkeys(normalize_task_file_category(key) for key in categories))
    opaque = [category for category in normalized if category not in TASK_FILE_CATEGORIES]
    if opaque:
        available = set(cached_task_file_categories(org, comp, task_id) or ())
        if not available.issuperset(opaque):
            available = set(load_task_file_categories(cookies, bearer, org, comp, task_id))
        for category in opaque:
            if category not in available:
                raise ValueError(f"File category {category!r} is not available for this task.")
    return normalized


def load_task_file_links(
    cookies: tuple[str, str], org: str, comp: str, task_id: str
) -> dict[str, str]:
    route_org, route_comp = _quoted_contest(org, comp)
    route_id = urllib.parse.quote(str(task_id), safe="")
    status, body, _ = request_text(
        path=f"/competitions/{route_org}/{route_comp}/{route_id}/view",
        cookies=cookies,
        timeout=30,
    )
    if status != 200:
        raise _task_access_error(status, body)
    parser = TaskFileLinkParser(org, comp, task_id)
    parser.feed(body)
    return parser.links


def get_task_data_options(
    cookies: tuple[str, str], bearer: str, org: str, comp: str, task_id: str
) -> list[dict[str, Any]]:
    available = dict.fromkeys(load_task_file_categories(cookies, bearer, org, comp, task_id))
    return [
        {"category": category, "label": task_file_label(category), "available": category in available}
        for category in dict.fromkeys((*TASK_FILE_CATEGORIES, *available))
    ]


def _task_file_api_path(org: str, comp: str, task_id: str) -> str:
    org, comp = _quoted_contest(org, comp)
    route_id = urllib.parse.quote(str(task_id), safe="")
    return f"/organization/{org}/competition/{comp}/task/{route_id}"

def download_task_file(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    category: str,
    links: dict[str, str] | None = None,
    *, output: Any = None, text_only: bool = False,
) -> tuple[int, bytes, dict[str, str]]:
    category, = resolve_task_file_categories(cookies, bearer, org, comp, task_id, [category])
    options = {"output": output} if output is not None else {}
    if text_only:
        options["text_only"] = True
    path = f"{_task_file_api_path(org, comp, task_id)}/file"
    routes = (path,)
    if runtime().submission_proxy:
        route_id = urllib.parse.quote(str(task_id), safe="")
        routes = (f"/task/{route_id}/file-content", path)
    for path in routes:
        status, body, headers = api_request_bytes(
            path=path, bearer=bearer, params={"file_category": category},
            timeout=180, **options,
        )
        if not _task_route_unsupported(status, body):
            return status, body, headers
    if not allows_public_fallback(status):
        return status, body, headers

    if category == "test_data":
        task = load_task_view(cookies, bearer, org, comp, task_id)["task"]
        if not _test_data_available(task, org, comp):
            raise TaskFilePermissionError("Test data is not available during this competition.")
    if links is None:
        links = load_task_file_links(cookies, org, comp, task_id)
    link = links.get(category)
    if not link or task_file_category_from_href(org, comp, task_id, link) != category:
        return status, body, headers
    parsed = urllib.parse.urlsplit(link)
    site_path = f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
    return request(path=site_path, cookies=cookies, timeout=180, **options)

def _check_output_name(path: str) -> None:
    if not _safe_file_name(os.path.basename(path)):
        raise ValueError(f"Unsafe output filename: {path!r}")


def _check_output_path(path: str, *, force: bool) -> None:
    _check_output_name(path)
    if not force and os.path.lexists(path):
        raise RuntimeError(f"Refusing to overwrite existing file: {path}")


def write_task_file(
    body: bytes,
    headers: dict[str, str],
    category: str,
    output_path: str | None,
    output_dir: str,
    *,
    force: bool = False,
) -> str:
    target = output_path or os.path.join(output_dir, task_file_name(category, headers, body))
    _check_output_name(target)
    atomic_copy(body, target, force=force)
    return target


def _download_error(category: str, status: int, body: bytes) -> str:
    reason = f"HTTP {status}" if status else "transfer failed"
    preview = error_preview(body.decode("utf-8", errors="replace"))
    detail = "".join(char if char.isprintable() else " " for char in preview)
    return f"Could not download {category}: {reason}" + (f": {detail}" if detail else "")

def stream_task_file(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    *,
    categories: list[str] | None,
    force: bool = False,
    stdout: TextIO | None = None,
) -> None:
    """Write one task file verbatim to stdout without creating local files."""
    if not categories or len(categories) != 1:
        raise RuntimeError("--output - requires exactly one --category")
    category, = resolve_task_file_categories(cookies, bearer, org, comp, task_id, categories)
    stdout = sys.stdout if stdout is None else stdout
    output = stdout.buffer
    if category == "statement":
        body = task_statement_markdown(cookies, bearer, org, comp, task_id)
        if output.write(body) != len(body):
            raise OSError("Could not write complete statement")
    else:
        status, body, _ = download_task_file(
            cookies, bearer, org, comp, task_id, category,
            output=output, text_only=stdout.isatty() and not force,
        )
        if status != 200:
            raise RuntimeError(_download_error(category, status, body))
    output.flush()


def _check_archive_limits(members: list[zipfile.ZipInfo]) -> None:
    reasons = []
    total_size = sum(member.file_size for member in members)
    if len(members) > ZIP_BOMB_MAX_FILES:
        reasons.append(f"{len(members)} members")
    if total_size > ZIP_BOMB_MAX_UNCOMPRESSED_BYTES:
        reasons.append(f"{total_size} uncompressed bytes")
    if total_size >= ZIP_BOMB_RATIO_MIN_BYTES:
        ratio = total_size / max(sum(member.compress_size for member in members), 1)
        individual = max(
            (member.file_size / max(member.compress_size, 1) for member in members
             if member.file_size >= ZIP_BOMB_RATIO_MIN_BYTES),
            default=0,
        )
        if max(ratio, individual) > ZIP_BOMB_MAX_COMPRESSION_RATIO:
            reasons.append(f"{max(ratio, individual):.0f}x compression ratio")
    if reasons:
        raise RuntimeError(f"Possible zip bomb detected ({', '.join(reasons)})")


def _archive_targets(
    members: list[zipfile.ZipInfo], output_dir: str, archive_name: str,
    used_names: set[str] | None, *, force: bool,
) -> tuple[list[tuple[zipfile.ZipInfo, str]], dict[str, tuple[str, bool]]]:
    files = []
    targets = {}
    for member in members:
        name = member.orig_filename
        directory = name.endswith("/")
        parts = (name[:-1] if directory else name).split("/")
        mode = stat.S_IFMT(member.external_attr >> 16)
        if (
            len(name) > 4096
            or not all(_safe_file_name(part) for part in parts)
            or mode not in {0, stat.S_IFDIR if directory else stat.S_IFREG}
        ):
            raise RuntimeError(f"Refusing to extract unsafe archive path: {name!r}")

        key, target = "", output_dir
        for index, part in enumerate(parts):
            key = f"{key}/{part.casefold()}"
            target = os.path.join(target, part)
            is_dir = directory or index < len(parts) - 1
            if key in targets:
                if not is_dir or targets[key] != (target, True):
                    raise RuntimeError(f"Conflicting archive path: {name!r}")
                continue
            if len(targets) >= ZIP_BOMB_MAX_FILES:
                raise RuntimeError("Possible zip bomb detected (too many files and directories)")
            if not is_dir and index == 0:
                basename = part.casefold()
                if basename == archive_name or used_names is not None and basename in used_names:
                    raise RuntimeError(f"Refusing to replace a downloaded file: {name!r}")
            if os.path.lexists(target):
                if os.path.normcase(os.path.realpath(target)) != os.path.normcase(target):
                    raise RuntimeError(f"Refusing to follow an archive destination link: {target}")
                if is_dir and not os.path.isdir(target):
                    raise RuntimeError(f"Archive directory is not a directory: {target}")
                if not is_dir and (not force or not os.path.isfile(target)):
                    raise RuntimeError(f"Refusing to overwrite existing file: {target}")
            targets[key] = (target, is_dir)
        if not directory:
            files.append((member, target))
    return files, targets


def extract_task_archive(
    path: str, *, force: bool = False, used_names: set[str] | None = None
) -> tuple[str | None, str | None]:
    if not path.lower().endswith(".zip"):
        return None, None

    output_dir = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    archive_name = os.path.basename(path).casefold()
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            _check_archive_limits(members)
            files, targets = _archive_targets(members, output_dir, archive_name, used_names, force=force)
            with tempfile.TemporaryDirectory(prefix=".naij-extract-", dir=output_dir) as temporary:
                for index, (member, _) in enumerate(files):
                    local = os.path.join(temporary, str(index))
                    remaining = member.file_size
                    with (
                        archive.open(member) as unpacked,
                        os.fdopen(os.open(local, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out,
                    ):
                        while chunk := unpacked.read(CHUNK):
                            remaining -= len(chunk)
                            if remaining < 0:
                                raise zipfile.BadZipFile(f"Unexpected size of {member.filename!r}")
                            out.write(chunk)
                    if remaining:
                        raise zipfile.BadZipFile(f"Unexpected size of {member.filename!r}")
                for target, is_dir in targets.values():
                    if is_dir:
                        os.makedirs(target, exist_ok=True)
                for index, (_, target) in enumerate(files):
                    publish_staged(os.path.join(temporary, str(index)), target, force=force)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, RuntimeError, EOFError, ValueError, lzma.LZMAError, zlib.error) as exc:
        return None, f"{exc}; automatic extraction skipped and archive kept: {path}"

    if used_names is not None:
        used_names.update(
            os.path.basename(target).casefold() for target, _ in targets.values()
            if os.path.dirname(target) == output_dir
        )
    try:
        os.remove(path)
    except OSError as exc:
        return output_dir, f"Could not remove extracted archive {path}: {exc}"
    return output_dir, None


def _batch_file_name(name: str, used_names: set[str]) -> str:
    if name.casefold() not in used_names:
        return name
    stem, suffix = os.path.splitext(name)
    stem_bytes = stem.encode("utf-8")
    index = 2
    while True:
        tail = f"-{index}{suffix}"
        room = _MAX_FILE_NAME_BYTES - len(tail.encode("utf-8"))
        if room < 1:
            tail = f"-{index}"
            room = _MAX_FILE_NAME_BYTES - len(tail)
        candidate = stem_bytes[:room].decode("utf-8", errors="ignore") + tail
        if candidate.casefold() not in used_names:
            return candidate
        index += 1

def download_task_data(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    *,
    categories: list[str] | None = None,
    output_dir: str = ".",
    output_path: str | None = None,
    force: bool = False,
    show_progress: bool = True,
) -> list[dict[str, Any]]:
    if output_path and categories and len(categories) != 1:
        raise RuntimeError("--output can only be used with exactly one --category")
    selected = resolve_task_file_categories(cookies, bearer, org, comp, task_id, categories)
    if not selected:
        raise RuntimeError("No downloadable task data files found")
    if output_path:
        if len(selected) != 1:
            raise RuntimeError("--output can only be used with exactly one --category")
        _check_output_path(output_path, force=force)
        directory = os.path.dirname(os.path.abspath(output_path))
    else:
        directory = os.path.abspath(output_dir)

    results: list[dict[str, Any]] = []
    used_names: set[str] = set()
    for category in selected:
        spinner_stop: threading.Event | None = None
        spinner_thread: threading.Thread | None = None
        if show_progress:
            spinner_stop, spinner_thread = _start_spinner(
                f"Downloading {category} ..."
            )
        try:
            if category == "statement":
                statement = task_statement_markdown(cookies, bearer, org, comp, task_id)
                path = output_path or os.path.join(output_dir, _batch_file_name("TASK.md", used_names))
                write_task_file(statement, {}, category, path, output_dir, force=force)
                size = len(statement)
                used_names.add(os.path.basename(path).casefold())
                extracted_to, warning = None, None
            else:
                with stage_file(directory) as (transfer, publish):
                    status, body, headers = download_task_file(
                        cookies, bearer, org, comp, task_id, category, output=transfer
                    )
                    if status != 200:
                        message = _download_error(category, status, body)
                        if len(selected) == 1:
                            raise RuntimeError(message)
                        results.append({"category": category, "path": None, "bytes": 0, "warning": message})
                        continue
                    size = transfer.tell()
                    if output_path:
                        path = output_path
                    else:
                        transfer.seek(0)
                        name = task_file_name(category, headers, transfer.read(CHUNK))
                        path = os.path.join(output_dir, _batch_file_name(name, used_names))
                    _check_output_path(path, force=force)
                    publish(path, force=force)
                used_names.add(os.path.basename(path).casefold())
                extracted_to, warning = extract_task_archive(path, force=force, used_names=used_names)
            result = {
                "category": category,
                "path": extracted_to or path,
                "bytes": size,
            }
            if extracted_to:
                result["extracted"] = True
            if warning:
                result["warning"] = warning
            results.append(result)
        finally:
            if spinner_stop is not None and spinner_thread is not None:
                _stop_spinner(spinner_stop, spinner_thread)
    return results

def cmd_download_data(
    cookies: tuple[str, str],
    bearer: str,
    org: str,
    comp: str,
    task_id: str,
    *,
    categories: list[str] | None,
    output_dir: str,
    output_path: str | None,
    force: bool,
    list_only: bool = False,
    stdout: TextIO | None = None,
) -> int:
    if list_only:
        try:
            available = load_task_file_categories(
                cookies, bearer, org, comp, task_id
            )
        except (RuntimeError, ValueError, OSError) as e:
            print(f"Error: {e}")
            return 1
        if not available:
            print("No task data files available")
            return 0
        for category in available:
            print(f"{category}\t{task_file_label(category)}")
        return 0

    stream_stdout = output_path == "-"
    try:
        if stream_stdout:
            stream_task_file(
                cookies,
                bearer,
                org,
                comp,
                task_id,
                categories=categories,
                force=force,
                stdout=stdout,
            )
            return 0
        results = download_task_data(
            cookies,
            bearer,
            org,
            comp,
            task_id,
            categories=categories,
            output_dir=output_dir,
            output_path=output_path,
            force=force,
        )
    except (RuntimeError, ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr if stream_stdout else sys.stdout)
        return 1

    for result in results:
        if result.get("warning"):
            print(f"Warning: {result['warning']}")
        if result.get("path"):
            action = "Downloaded and extracted" if result.get("extracted") else "Downloaded"
            print(
                f"{action} {result['category']} -> {result['path']} ({result['bytes']} bytes)"
            )
    return int(any(not item.get("path") for item in results))
