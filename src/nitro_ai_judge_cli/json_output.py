"""Versioned, read-only CLI output independent of human renderers."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
import sys
from typing import Any

from . import contests, submissions, state
from .config import DEFAULT_PAGE_SIZE, DEFAULT_SUBMISSION_PAGE_SIZE, MAX_PAGINATION_PAGES
from .diagnostics import collect_diagnostics
from .play import parse_competition_ref
from .play_manager_client import ACTIVE_OPERATION_STATUSES, OPERATION_STATUSES, ManagerClient
from .play_manager_lifecycle import verify_manager_info
from .play_protocol import (
    ACTION_NAMES, API_VERSION, BASE_PATH, ImageState, OperationStage, ServiceHealth,
    WorkspaceState, competition_key,
)


_PLAY_READS = {("play", "status"), ("play", "ps"), ("play", "ls"),
               ("play", "operations"), ("play", "manager", "status")}


def add_options(parser: argparse.ArgumentParser) -> None:
    def visit(node: argparse.ArgumentParser, path: tuple[str, ...] = ()) -> None:
        if path in _PLAY_READS or (len(path) == 1 and path[0] in {
            "contests", "tasks", "task", "submissions", "submission", "use", "ls", "show", "doctor",
        }):
            node.add_argument("--json", action="store_true", help="Emit one schema-versioned JSON document")
        for action in node._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    visit(child, (*path, name))
    visit(parser)


def _object(value: Any, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"Unexpected {label}: expected an object")
    return value


def _rows(value: Any, label: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"Unexpected {label}: expected an array")
    return value


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _identifier(item: dict, label: str) -> str | int:
    value = item.get("id")
    if type(value) is not int and not _text(value):
        raise ValueError(f"Unexpected {label}: missing or invalid backend id")
    return value


def _contest(value: Any) -> dict:
    item = _object(value, "competition")
    org = item.get("organizationSlug") or item.get("org") or item.get("organization")
    comp = item.get("competitionSlug") or item.get("comp") or item.get("slug")
    if not (_text(org) and _text(comp)):
        raise ValueError("Unexpected competition: missing or invalid organization/competition slug")
    return {**item, "organizationSlug": org, "competitionSlug": comp}


def _task(value: Any, number: int) -> dict:
    item = _object(value, "task")
    _identifier(item, "task")
    return {**item, "number": number}


def _numbered(tasks: list[dict]) -> list[dict]:
    return [_task(task, index) for index, task in enumerate(_rows(tasks, "tasks"), 1)]


def _submission(value: Any, mode: str | None = None) -> dict:
    item = _object(value, "submission")
    _identifier(item, "submission")
    mode = mode or submissions.submission_mode(item)
    return {**item, "_mode": mode, "mode": mode}


def _play_reference(value: Any) -> str:
    if not isinstance(value, str) or value.count("/") != 1:
        raise ValueError("Unexpected Play competition reference")
    return competition_key(*value.split("/"))


def _nonnegative(value: Any) -> bool:
    return type(value) in (float, int) and value >= 0


def _play_operation(value: Any, *, history: bool = False) -> dict:
    item = _object(value, "Play operation")
    if not (_text(item.get("id")) and isinstance(item.get("action"), str)
            and item["action"] in ACTION_NAMES and isinstance(item.get("status"), str)
            and item["status"] in OPERATION_STATUSES
            and isinstance(item.get("message"), str)
            and _nonnegative(item.get("created_at")) and _nonnegative(item.get("updated_at"))):
        raise ValueError("Unexpected Play operation fields")
    _play_reference(item.get("competition"))
    result = {key: item[key] for key in (
        "id", "competition", "action", "status", "created_at", "updated_at",
    )}
    result["stage"] = _play_state(OperationStage, item.get("stage"), "operation stage")
    if history:
        # The history endpoint redacts messages. The embedded snapshot does not.
        result["message"] = item["message"]
        for key in ("started_at", "finished_at", "duration"):
            timestamp = item.get(key)
            if (timestamp is not None or key == "duration") and not _nonnegative(timestamp):
                raise ValueError(f"Unexpected Play operation {key}")
            result[key] = timestamp
        if (failure := item.get("failure")) is not None:
            failure = _object(failure, "Play operation failure")
            if not (_text(failure.get("type")) and isinstance(failure.get("message"), str)):
                raise ValueError("Unexpected Play operation failure fields")
            result["failure"] = {key: failure[key] for key in ("type", "message")}
    return result


def _play_state(enum, value: Any, label: str) -> str:
    try:
        return enum(value).value
    except ValueError:
        raise ValueError(f"Unexpected Play {label}") from None


def _play_snapshot(value: Any, *, inventory: bool = False) -> dict:
    item = _object(value, "Play competition")
    reference = _play_reference(item.get("reference"))
    result = {
        "reference": reference,
        "image_state": _play_state(ImageState, item.get("image_state"), "image state"),
        "workspace_state": _play_state(WorkspaceState, item.get("workspace_state"), "workspace state"),
        "service_health": _play_state(ServiceHealth, item.get("service_health"), "service health"),
    }
    count = item.get("containers")
    if (inventory and "containers" not in item and result["workspace_state"] == "missing"
            and result["service_health"] == "unknown"):
        # An inventory entry discovered by the dashboard may not have runtime resources yet.
        count = 0
    if type(count) is not int or count < 0:
        raise ValueError("Unexpected Play competition container count")
    result["containers"] = count
    for key, expected in zip(("organization", "competition"), reference.split("/")):
        if key in item:
            if item[key] != expected:
                raise ValueError("Play competition fields do not match its reference")
            result[key] = expected
    if "workspace" in item:
        if item["workspace"] is not None and not _text(item["workspace"]):
            raise ValueError("Unexpected Play workspace")
        result["workspace"] = item["workspace"]
    for key, suffix in (("jupyter_url", "jupyter"), ("proxy_url", "proxy")):
        if key in item:
            if item[key] != f"{BASE_PATH}/competitions/{reference}/{suffix}/":
                raise ValueError(f"Unexpected Play competition {key}")
            result[key] = item[key]
    if "image_fallback" in item:
        if not isinstance(item["image_fallback"], bool):
            raise ValueError("Unexpected Play competition image fallback")
        result["image_fallback"] = item["image_fallback"]
    if "images" in item:
        images = _object(item["images"], "Play images")
        result["images"] = {}
        for name in ("notebook", "proxy"):
            image = _object(images.get(name), f"Play {name} image")
            if not _text(image.get("name")):
                raise ValueError(f"Unexpected Play {name} image name")
            result["images"][name] = {
                "name": image["name"], "state": _play_state(ImageState, image.get("state"), f"{name} image state"),
            }
    if "updated_at" in item:
        if not _nonnegative(item["updated_at"]):
            raise ValueError("Unexpected Play competition timestamp")
        result["updated_at"] = item["updated_at"]
    if (operation := item.get("operation")) is not None:
        operation = _object(operation, "Play operation")
        if not inventory or operation.get("status") in ACTIVE_OPERATION_STATUSES:
            projected = _play_operation(operation)
            if projected["competition"] != reference:
                raise ValueError("Play operation does not match the competition")
            result["operation"] = projected
    return result


def _collect_play(args: argparse.Namespace) -> tuple[str, Any]:
    action = args.play_action
    kind = f"play.{action}"
    if action in {"status", "ps"}:
        target = args.competition or state.selected_contest(state.load_context())
        if not target:
            raise ValueError("no contest selected; run `naij use ORG/COMP`")
        org, comp = parse_competition_ref(target)

    client = ManagerClient.from_state()
    info = _object(client.info(), "Play manager info")
    verify_manager_info(info)
    if action == "manager":
        if (type(info.get("api_version")) is not int or info["api_version"] != API_VERSION
                or info.get("base_path") != BASE_PATH or not _text(info.get("manager_version"))
                or not _text(info.get("minimum_cli_version"))):
            raise ValueError("Unexpected Play manager info fields")
        health = _object(client.health(), "Play manager health")
        if health.get("status") not in ("healthy", "unhealthy"):
            raise ValueError("Unexpected Play manager health status")
        return "play.manager.status", {
            "info": {key: info[key] for key in ("identity", "api_version", "manager_version", "minimum_cli_version", "base_path")},
            "health": {"status": health["status"]},
        }
    if action == "ls":
        return kind, [_play_snapshot(item, inventory=True) for item in _rows(client.competitions(), "Play competitions")]
    if action == "operations":
        history = client.operation_history(
            limit=args.limit, offset=args.offset, competition=args.reference, status=args.status, action=args.action,
        )
        history = _object(history, "Play operation history")
        rows = _rows(history.get("operations"), "Play operation history")
        if len(rows) > args.limit:
            raise ValueError("Unexpected Play operation history page size")
        offset = history["next_offset"]
        if offset is not None:
            if type(offset) is not int or offset <= args.offset:
                raise ValueError("Unexpected Play operation history next offset")
            # Older managers can advertise a next page beyond the allowed range.
            if offset > 100000:
                offset = None
        return kind, {"operations": [_play_operation(row, history=True) for row in rows], "next_offset": offset}
    data = _play_snapshot(client.competition(org, comp))
    if data["reference"] != f"{org}/{comp}":
        raise ValueError("Play manager returned a different competition")
    return kind, data


def _cached_data(command: str, context: dict) -> Any:
    from . import cli

    contest = state.selected_contest(context)
    task_id = state.selected_task(context)
    if command == "contests":
        items = cli._cache_entry(context, "contests", "featured")
        if items is None:
            items = cli._cache_entry(context, "contests", "all")
        if items is not None:
            return [_contest(item) for item in items]
    elif command == "contest":
        if (item := cli._cached_contest(context, contest)) is not None:
            return _contest(item)
    elif command == "tasks":
        if (items := cli._cache_entry(context, "tasks", "/".join(contest))) is not None:
            return _numbered(items)
    elif command == "task":
        match = cli._cached_task(context, contest, task_id)
        if match is not None:
            item, number = match
            if "statement" in item:
                return _task(item, number)
    elif contest and task_id:
        scope = "/".join((*contest, task_id))
        username = submissions.cached_username()
        if command == "submissions":
            snapshot = submissions.cached_submission_snapshot(scope, username, context=context)
            if snapshot is not None:
                return [_submission(item) for item in snapshot[1]]
        else:
            selection = submissions.cached_submission_selection(scope, username, context=context)
            if selection is not None:
                return _submission(selection[1])
        raise ValueError(f"No cached {command} for {scope} and the current account; refresh without --offline")
    raise ValueError(f"No complete cached {command} data; refresh without --offline")


def _collect_use(context: dict) -> dict:
    from . import cli

    contest = state.selected_contest(context)
    task_id = state.selected_task(context)
    data = {"contest": _contest(context["contest"]) if contest else None, "task": None, "submission": None}
    if contest and task_id:
        match = cli._cached_task(context, contest, task_id)
        if match is None:
            raise ValueError("The selected task has no cached display number; refresh with `naij use ORG/COMP TASK`")
        data["task"] = _task(*match)
        if state.selected_submission(context):
            username = submissions.cached_username()
            if submissions.owned_submission_reference(context, username):
                selection = submissions.cached_submission_selection("/".join((*contest, task_id)), username, context=context)
                data["submission"] = _submission(selection[1] if selection is not None else context["submission"])
    return data


def _live_data(command: str, args: argparse.Namespace, context: dict) -> Any:
    from . import cli

    auth = cli.require_auth()
    if not auth:
        raise ValueError("Authentication required; run naij login")
    credentials, cookies, bearer = auth
    if command == "contests":
        featured = None if getattr(args, "all", False) else True
        items = contests.load_competitions(
            cookies, bearer, page=getattr(args, "page", 1), page_size=getattr(args, "page_size", DEFAULT_PAGE_SIZE),
            featured=featured, all_pages=getattr(args, "all_pages", False),
        )
        data = [_contest(item) for item in _rows(items, "competitions")]
        state.update_cache("contests", "all" if featured is None else "featured", items)
        return data
    if command == "contest":
        return _contest(context["contest"])
    if command == "tasks":
        org, comp, _ = cli._resolve_contest(getattr(args, "competition", []), context)
        tasks = contests.load_tasks(cookies, bearer, org, comp)
        data = _numbered(tasks)
        state.update_cache("tasks", f"{org}/{comp}", tasks)
        return data
    if command == "task":
        org, comp, reference, inherited = cli._resolve_task_target(getattr(args, "targets", []), context)
        match = cli._cached_task(context, (org, comp), reference) if inherited else None
        if match is None:
            tasks = contests.load_tasks(cookies, bearer, org, comp)
            for task in _rows(tasks, "tasks"):
                _identifier(_object(task, "task"), "task")
            item = (next((task for task in tasks if str(task.get("id")) == reference), None)
                    if inherited else contests.find_task(tasks, reference))
            if item is None:
                raise ValueError(f"Task {reference} not found in {org}/{comp}")
            task_id = str(_identifier(item, "task"))
            match = item, int(contests.task_number(tasks, task_id))
            state.update_cache("tasks", f"{org}/{comp}", tasks)
        summary, number = match
        task_id = str(_identifier(summary, "task"))
        view = _object(contests.load_task_view(cookies, bearer, org, comp, task_id), "task detail")
        detail = _object(view.get("task"), "task detail")
        if str(_identifier(detail, "task detail")) != task_id:
            raise ValueError("Judge returned details for a different task")
        # A cached selection can supply the number, not stale live detail fields.
        return _task(detail if inherited else {**summary, **detail}, number)
    if command == "submissions":
        username = submissions.get_username(credentials) or None
        org, comp, task_id, inherited = cli._resolve_task_target(getattr(args, "targets", []), context)
        if not inherited:
            task_id, _ = cli._resolve_task_reference(cookies, bearer, org, comp, task_id)
        author = getattr(args, "author", None) or username
        page = getattr(args, "page", None)
        page_size = getattr(args, "page_size", DEFAULT_SUBMISSION_PAGE_SIZE)
        mode = getattr(args, "mode", "both")
        items = []
        complete = True
        for current_mode, rows, last_page in submissions.iter_submission_modes(
            cookies, bearer, org, comp, task_id, author=author, page=page, page_size=page_size, mode=mode,
        ):
            items.extend(_submission(item, current_mode) for item in _rows(rows, "submissions"))
            complete &= last_page < MAX_PAGINATION_PAGES
        submissions.cache_submission_query(
            f"{org}/{comp}/{task_id}", items,
            username=username, author=author, page=page, page_size=page_size, mode=mode, complete=complete,
        )
        return items
    reference, scope, mode = cli._resolve_submission_target(
        args, context, submissions.get_username(credentials) if credentials else None,
    )
    reference = submissions.resolve_submission_id(reference, cookies, bearer, mode=mode, **scope)
    if getattr(args, "wait", False):
        item = submissions.poll_submission_feedback(cookies, bearer, reference, timeout=args.wait_timeout, mode=mode, **scope)
    else:
        item = submissions.load_submission(reference, cookies, bearer, mode=mode, **scope)
    data = _submission(item, mode)
    if str(data["id"]) != reference:
        raise ValueError("Judge returned details for a different submission")
    return data


def collect(args: argparse.Namespace) -> dict[str, Any]:
    command = args.cmd
    offline = bool(getattr(args, "offline", False))
    if command == "doctor":
        data = collect_diagnostics()
    elif command == "play":
        command, data = _collect_play(args)
    else:
        if command == "use" and (args.selection or args.clear):
            raise ValueError("use --json is read-only; omit the selection and --clear")
        context = state.load_context()
        if command == "use":
            data = _collect_use(context)
        else:
            contest = state.selected_contest(context)
            task = state.selected_task(context)
            if command == "ls":
                command = "contests" if not contest else "tasks" if task is None else "submissions"
            elif command == "show":
                if not contest and (offline or not state.selected_submission(context)):
                    raise ValueError("No contest selected; run naij use ORG/COMP")
                command = "submission" if state.selected_submission(context) else "task" if task is not None else "contest"
            data = _cached_data(command, context) if offline else _live_data(command, args, context)
    return {"schema_version": 1, "kind": command, "cached": offline, "data": data}


def dispatch(args: argparse.Namespace) -> int:
    try:
        with redirect_stdout(sys.stderr):
            value = collect(args)
        code = 0
        if args.cmd == "doctor":
            code = value["data"]["exit_status"]
            if type(code) is not int or code not in (0, 1):
                raise ValueError("Unexpected diagnostic exit status")
            if code:
                guidance = value["data"]["guidance"]
        encoded = json.dumps(value, ensure_ascii=True, allow_nan=False)
    except submissions.SubmissionWaitTimeout as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(encoded)
    if code:
        print(guidance, file=sys.stderr)
    return code
