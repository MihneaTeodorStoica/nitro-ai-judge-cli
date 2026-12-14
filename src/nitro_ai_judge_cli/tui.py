"""Keyboard-first Textual interface for Nitro AI Judge."""

from __future__ import annotations

import asyncio
from collections import deque
import re
import time
from dataclasses import dataclass, replace
import os
import threading
from typing import Any, Callable, Iterable
import webbrowser

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.worker import Worker
from textual.widgets import (
    Button,
    Footer,
    ContentSwitcher,
    Input,
    Label,
    ListItem,
    ListView,
    Markdown,
    OptionList,
    SelectionList,
    Static,
    Tab,
    Tabs,
)

from .api import (
    AuthenticationRedirect,
    AuthenticationRequired,
    do_login,
    ensure_fresh_state,
    get_auth,
    refresh_saved_tokens,
    save_token_state,
)
from .config import DEFAULT_SUBMISSION_PAGE_SIZE, MAX_PAGINATION_PAGES, runtime
from .contests import (
    TaskFilePermissionError,
    cached_task_file_categories,
    download_task_data,
    load_competitions,
    load_task_file_categories,
    load_task_view,
    load_tasks,
    task_file_label,
)
from .play_manager_client import ManagerClient
from .play import _migrate_manager_if_needed
from .state import (
    CredentialsError,
    cached_items,
    load_context,
    load_state,
    mutate_context,
    selected_contest,
    selected_task,
    set_contest,
    set_task,
    update_cache,
)
from .cloud import CloudSessionRequired
from .submissions import (
    ProxySubmissionError,
    SubmissionPathError,
    _submission_id,
    cache_submission_query,
    cached_owned_submissions,
    create_submission,
    get_username,
    load_submission,
    load_submissions,
    owned_submissions,
    set_submission_final,
    submission_mode,
    submission_owner,
    submission_pending,
    submission_score,
    update_cached_submission_final,
    validate_submission_paths,
)
from .ui import format_datetime_ms
from .tui_paths import PathFormScroll, PathInput, expand_path


SUBMISSION_POLL_INTERVAL = 3.0
TUI_CONTEST_PAGE_SIZE = 100
ACCENT = "#E57C5D"

NAIJ_THEME = Theme(
    name="naij",
    primary=ACCENT,
    secondary="#AAB3CC",
    accent=ACCENT,
    foreground="#F5F2EB",
    background="#222A45",
    surface="#2A3454",
    panel="#333D60",
    boost="#333D60",
    success="#7FBF8E",
    warning="#E1B866",
    error="#E06C75",
    variables={"muted": "#AAB3CC", "border": "#46516E"},
)

MONO_THEME = Theme(
    name="naij-mono",
    primary="#FFFFFF",
    secondary="#BFBFBF",
    accent="#FFFFFF",
    foreground="#FFFFFF",
    background="#000000",
    surface="#000000",
    panel="#000000",
    boost="#000000",
    success="#FFFFFF",
    warning="#FFFFFF",
    error="#FFFFFF",
    variables={"muted": "#BFBFBF", "border": "#BFBFBF"},
)


def contest_ref(contest: dict[str, Any]) -> tuple[str, str]:
    return (
        str(contest.get("organizationSlug") or contest.get("organization") or ""),
        str(contest.get("competitionSlug") or contest.get("slug") or ""),
    )


def contest_label(contest: dict[str, Any]) -> Text:
    org, comp = contest_ref(contest)
    label = Text(str(contest.get("title") or comp or "?"), style="bold")
    label.append(f"\n{org}/{comp}", style="dim")
    return label


def task_label(task: dict[str, Any], number: int) -> Text:
    synopsis = str(task.get("synopsis") or "").strip()
    label = Text(f"{number}. {task.get('title') or '?'}", style="bold")
    if synopsis:
        label.append(f"\n{synopsis}", style="dim")
    return label


def submission_label(submission: dict[str, Any]) -> str:
    mode = submission_mode(submission)
    short_id = (_submission_id(submission) or "?").split("-")[-1]
    state = str(submission.get("state") or "unknown")
    final = " · final" if submission.get("isFinal") else ""
    return (
        f"{short_id} · {submission_score(submission, mode)}\n"
        f"{format_datetime_ms(submission.get('timestamp'))} · {state}{final}"
    )


def submission_details(submission: dict[str, Any]) -> str:
    lines = [
        f"Submission: {_submission_id(submission) or '?'}",
        f"User: {submission_owner(submission) or '?'}",
        f"Time: {format_datetime_ms(submission.get('timestamp'))}",
        f"State: {submission.get('state') or '?'}",
        f"Final: {'yes' if submission.get('isFinal') else 'no'}",
        f"Verdict: {submission.get('verdictMessage') or '—'}",
        f"Partial: {submission_score(submission, 'partial')}",
    ]
    if "completeTaskScore" in submission:
        lines.append(f"Complete: {submission_score(submission, 'complete')}")
    if submission.get("note"):
        lines.append(f"Note: {submission['note']}")
    subtasks = submission.get("subtasks") or []
    if subtasks:
        lines.extend(("", "Subtasks"))
        partial = submission.get("partialSubtaskScores") or []
        complete = submission.get("completeSubtaskScores") or []
        for index, subtask in enumerate(subtasks):
            if not isinstance(subtask, dict):
                continue
            maximum = subtask.get("maximumScore") or subtask.get("maxScore") or "?"
            pscore = partial[index] if index < len(partial) else "?"
            line = f"{index + 1}. partial {pscore}/{maximum}"
            if index < len(complete):
                line += f" · complete {complete[index]}/{maximum}"
            if subtask.get("metricName"):
                line += f" · {subtask['metricName']}"
            lines.append(line)
    lines.extend(
        (
            "",
            "Tab/Shift-Tab: toggle the list and detail scroller",
            "j/k or Up/Down: scroll the detail",
        )
    )
    return "\n".join(str(line) for line in lines)


def play_details(status: dict[str, Any]) -> Text:
    heading_style = (
        "bold" if os.environ.get("NO_COLOR") is not None else f"bold {ACCENT}"
    )
    text = Text()
    text.append("LOCAL PLAY\n", style=heading_style)
    text.append(f"[{str(status.get('state') or 'unknown').upper()}]\n", style="bold")
    for heading, rows in (
        (
            "Connections",
            (
                ("Manager", status.get("manager_url") or "unavailable"),
                ("Jupyter", status.get("jupyter_url") or "—"),
                ("Proxy", status.get("proxy_url") or "—"),
            ),
        ),
        (
            "Runtime",
            (
                ("GPU", status.get("gpu") or "—"),
                ("Images", status.get("images") or "—"),
            ),
        ),
        (
            "Paths",
            (
                ("Workspace", status.get("workspace") or "—"),
                ("Health", status.get("service_health") or "unknown"),
            ),
        ),
    ):
        text.append(f"\n{heading}\n", style=heading_style)
        for label, value in rows:
            text.append(f"{label:<11}", style="dim")
            text.append(f"{value}\n")
    text.append("\nRecent logs\n", style=heading_style)
    text.append(str(status.get("logs") or "No recent logs."))
    text.append("\n\np actions · r refresh", style="dim")
    return text


def _matches(value: str, query: str) -> bool:
    if not query:
        return True
    return query in value if any(char.isupper() for char in query) else (
        query.casefold() in value.casefold()
    )


def _auth_failure(exc: BaseException) -> bool:
    if isinstance(exc, (AuthenticationRedirect, AuthenticationRequired)):
        return True
    message = str(exc).casefold()
    return message == "http 401" or message.startswith("http 401:")


def _load_submission_with_auth(
    cookies: tuple[str, str],
    bearer: str,
    submission_id: str,
    *,
    org: str,
    comp: str,
    task_id: str,
    mode: str,
) -> dict[str, Any]:
    return load_submission(
        submission_id, cookies, bearer, org=org, comp=comp, task_id=task_id, mode=mode,
    )


async def _finish_dom_update(update: Any) -> None:
    """Finish mounting/pruning before propagating worker cancellation.

    Textual's DOM awaitables gather child message pumps. Cancelling that gather
    can also cancel the pumps, which later breaks application shutdown.
    """
    task = asyncio.ensure_future(update)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.shield(task)
        raise


async def _wait_for_play_operation(
    client: ManagerClient, operation_id: str, *, timeout: float | None,
    progress: Callable[[dict], None] | None = None,
) -> dict[str, Any]:
    stop_event = threading.Event()
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def wait() -> None:
        try:
            result = client.wait_operation(
                operation_id,
                timeout=timeout,
                stop_event=stop_event,
                **({"progress": lambda event: loop.call_soon_threadsafe(progress, event)} if progress else {}),
            )
        except BaseException as exc:
            callback = lambda exc=exc: (
                not future.done() and future.set_exception(exc)
            )
        else:
            callback = lambda result=result: (
                not future.done() and future.set_result(result)
            )
        try:
            loop.call_soon_threadsafe(callback)
        except RuntimeError:
            pass

    threading.Thread(target=wait, daemon=True).start()
    try:
        return await future
    finally:
        stop_event.set()


class LoginRequired(RuntimeError):
    """The TUI must ask the user to authenticate."""


async def _write_credentials(function: Callable[..., Any], *args: Any) -> Any:
    # A cancelled caller must not release the session lock while its thread
    # can still write old credentials over a new login.
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


class TUIAuthSession:
    """Own and refresh the TUI's bearer/cookie pair."""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] | None = None
        self.cookies = ("", "")
        self.bearer = ""
        self.generation = 0
        self.account_generation = 0
        self._refresh_lock = asyncio.Lock()
        if state:
            self.install(state)

    @property
    def username(self) -> str:
        return get_username(self.state)

    def _set_credentials(self, state: dict[str, Any]) -> None:
        auth = get_auth(state)
        if not auth:
            raise LoginRequired("Saved login has no usable access token.")
        self.state = state
        self.cookies = (auth[0] or "", auth[1] or "")
        self.bearer = auth[2]
        self.generation += 1

    def install(self, state: dict[str, Any]) -> None:
        self._set_credentials(state)
        self.account_generation += 1

    def clear(self) -> None:
        self.state = None
        self.cookies = ("", "")
        self.bearer = ""
        self.generation += 1
        self.account_generation += 1

    def _check_account(self, account_generation: int) -> None:
        if self.account_generation != account_generation:
            raise asyncio.CancelledError

    async def restore(self, state: dict[str, Any]) -> dict[str, Any] | None:
        account = self.account_generation
        async with self._refresh_lock:
            self._check_account(account)
            try:
                return await _write_credentials(ensure_fresh_state, state)
            finally:
                self._check_account(account)

    async def save_login(self, tokens: dict[str, Any], username: str) -> None:
        async with self._refresh_lock:
            await _write_credentials(save_token_state, tokens, username)

    async def _refresh(self, account: int, failed_generation: int) -> None:
        async with self._refresh_lock:
            self._check_account(account)
            if self.generation != failed_generation:
                return
            if not self.state:
                raise LoginRequired("Sign in to continue.")
            try:
                refreshed = await _write_credentials(refresh_saved_tokens, self.state)
            except Exception as exc:
                raise LoginRequired("Session refresh failed. Sign in again.") from exc
            finally:
                self._check_account(account)
            if not refreshed or self.username != get_username(refreshed):
                raise LoginRequired("Session expired. Sign in again.")
            self._set_credentials(refreshed)

    async def call(
        self,
        function: Callable[..., Any],
        *args: Any,
        retry_auth_redirect: bool = True,
        **kwargs: Any,
    ) -> Any:
        if not self.state or not self.bearer:
            raise LoginRequired("Sign in to continue.")
        account, generation = self.account_generation, self.generation

        async def request() -> Any:
            self._check_account(account)
            try:
                return await asyncio.to_thread(
                    function, self.cookies, self.bearer, *args, **kwargs
                )
            finally:
                self._check_account(account)

        try:
            return await request()
        except Exception as exc:
            # Mutations may retry a definite rejection, never an ambiguous
            # login redirect or an error message that happens to mention 401.
            retry = (
                _auth_failure(exc)
                if retry_auth_redirect
                else isinstance(exc, AuthenticationRequired)
            )
            if not retry:
                raise
        await self._refresh(account, generation)
        try:
            return await request()
        except Exception as exc:
            if _auth_failure(exc):
                raise LoginRequired(
                    "Authentication failed after one refresh. Sign in again."
                ) from exc
            raise


class EntityItem(ListItem):
    def __init__(
        self,
        entity: dict[str, Any],
        label: str | Text,
        *,
        key: tuple[str, ...],
        completion: str,
    ) -> None:
        super().__init__(Label(label if isinstance(label, Text) else Text(label)))
        self.entity = entity
        self.entity_key = key
        self.completion = completion


@dataclass
class _EntityFilterEdit:
    field: Input
    view: ListView
    original_value: str
    original_highlight: tuple[str, ...] | None
    highlight: tuple[str, ...] | None


@dataclass(frozen=True)
class _SubmissionTask:
    username: str
    account_generation: int
    contest_generation: int
    task_generation: int
    org: str
    comp: str
    task_id: str


@dataclass(frozen=True)
class _SubmissionSelection:
    task: _SubmissionTask
    key: tuple[str, str]
    generation: int


class LoginScreen(ModalScreen[dict[str, Any] | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("tab", "focus_next", "Next", show=False, priority=True),
        Binding(
            "shift+tab", "focus_previous", "Previous", show=False, priority=True
        ),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="login-dialog"):
            yield Label("Sign in to Nitro Judge", classes="dialog-title")
            yield Input(placeholder="Username", id="login-username")
            yield Input(
                placeholder="Password",
                password=True,
                id="login-password",
            )
            yield Static("", id="login-error", classes="form-error", markup=False)
            yield Static(
                "Tab next · Enter sign in · Esc cancel",
                classes="dialog-hint",
            )

    def on_mount(self) -> None:
        self.query_one("#login-username", Input).focus()

    def action_focus_next(self) -> None:
        self.focus_next()

    def action_focus_previous(self) -> None:
        self.focus_previous()

    @on(Input.Submitted)
    def input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "login-username":
            self.query_one("#login-password", Input).focus()
        else:
            self.login()

    @work(exclusive=True)
    async def login(self) -> None:
        username = self.query_one("#login-username", Input).value.strip()
        password_input = self.query_one("#login-password", Input)
        password = password_input.value
        error = self.query_one("#login-error", Static)
        if not username or not password:
            error.add_class("-error")
            error.update("[!] Username and password are required.")
            return
        error.remove_class("-error")
        error.update("Signing in…")
        try:
            result = await asyncio.to_thread(do_login, username, password)
            if not result.get("success") or not result.get("tokens"):
                raise RuntimeError(str(result.get("error") or "Login failed"))
            password_input.value = ""
            self.dismiss({
                "tokens": result["tokens"],
                "username": result.get("username") or username,
            })
        except Exception as exc:
            password_input.value = ""
            error.add_class("-error")
            error.update(f"[!] {exc}")

    def action_cancel(self) -> None:
        self.query_one("#login-password", Input).value = ""
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("n", "cancel", "No"),
        Binding("y", "confirm", "Yes"),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Label("Please confirm", classes="dialog-title")
            yield Static(self.message, id="confirm-message", markup=False)
            yield OptionList("No — keep everything", "Yes — continue", id="confirm-list")
            yield Static("y yes · n/Esc no · Enter choose", classes="dialog-hint")

    def on_mount(self) -> None:
        choices = self.query_one("#confirm-list", OptionList)
        choices.highlighted = 0
        choices.focus()

    @on(OptionList.OptionSelected, "#confirm-list")
    def selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index == 1)

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


@dataclass(frozen=True)
class DownloadRequest:
    categories: list[str]
    output_dir: str
    output_path: str | None


class DownloadScreen(ModalScreen[DownloadRequest | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("tab", "focus_next", "Next", show=False, priority=True),
        Binding(
            "shift+tab", "focus_previous", "Previous", show=False, priority=True
        ),
    ]

    def __init__(self, categories: list[str]) -> None:
        super().__init__()
        self.categories = categories

    def compose(self) -> ComposeResult:
        choices = [
            (task_file_label(category), category, True)
            for category in self.categories
        ]
        with PathFormScroll(id="download-dialog"):
            yield Label("Download task data", classes="dialog-title")
            yield Label("Categories")
            yield SelectionList(*choices, id="download-categories")
            yield Label("Output directory")
            yield PathInput(
                value=os.getcwd(), id="download-directory", directories_only=True
            ).with_suggestions()
            yield Label("Single-file path (optional; one category only)")
            yield PathInput(placeholder="/path/to/file", id="download-output").with_suggestions()
            yield Static("", id="download-error", classes="form-error", markup=False)
            yield Static(
                "Space toggle · Tab next · Enter on last field download · Esc cancel\n"
                "Paths: Ctrl+Space list · Up/Down choose · Right/click accept · Esc hide",
                classes="dialog-hint",
            )

    def on_mount(self) -> None:
        self.query_one("#download-categories", SelectionList).focus()

    def action_focus_next(self) -> None:
        self.focus_next()

    def action_focus_previous(self) -> None:
        self.focus_previous()

    @on(Input.Submitted)
    def input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "download-directory":
            self.query_one("#download-output", Input).focus()
        else:
            self.submit()

    def submit(self) -> None:
        categories = list(
            self.query_one("#download-categories", SelectionList).selected
        )
        directory_value = self.query_one("#download-directory", Input).value
        directory = expand_path(directory_value) if directory_value else ""
        output_value = self.query_one("#download-output", Input).value
        output = expand_path(output_value) if output_value else None
        error = self.query_one("#download-error", Static)
        if not categories:
            error.update("[!] Select at least one category.")
        elif output and len(categories) != 1:
            error.update("[!] A single-file path requires exactly one category.")
        elif not directory:
            error.update("[!] Enter an output directory.")
        else:
            self.dismiss(DownloadRequest(categories, directory, output))

    def action_cancel(self) -> None:
        self.dismiss(None)


@dataclass(frozen=True)
class SubmitRequest:
    output_path: str
    source_path: str | None
    note: str


class SubmitScreen(ModalScreen[SubmitRequest | None]):
    def __init__(
        self, *, source_required: bool = False, draft: SubmitRequest | None = None,
        notice: str = "", invalid_field: str = "output",
    ) -> None:
        super().__init__()
        self.source_required = source_required
        self.draft = draft
        self.notice = notice
        self.invalid_field = invalid_field

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("tab", "focus_next", "Next", show=False, priority=True),
        Binding(
            "shift+tab", "focus_previous", "Previous", show=False, priority=True
        ),
    ]

    def compose(self) -> ComposeResult:
        draft = self.draft
        with PathFormScroll(id="submit-dialog"):
            yield Label("Create submission", classes="dialog-title")
            with Horizontal(classes="form-row"):
                yield Label("Output file")
                yield PathInput(
                    value=draft.output_path if draft else None,
                    placeholder="submission.csv", id="submit-output",
                ).with_suggestions()
            with Horizontal(classes="form-row"):
                yield Label("Source file" if self.source_required else "Source (optional)")
                yield PathInput(
                    value=draft.source_path if draft else None,
                    placeholder="solution.py", id="submit-source",
                ).with_suggestions()
            with Horizontal(classes="form-row"):
                yield Label("Note (optional)")
                yield Input(value=draft.note if draft else None, id="submit-note")
            yield Static(self.notice, id="submit-error", classes="form-error", markup=False)
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="submit-cancel")
                yield Button("Submit", id="submit-confirm", variant="success")
            yield Static(
                "Tab next · Enter submit · Esc cancel\n"
                "Paths: Ctrl+Space list · Up/Down choose · Right/click accept · Esc hide",
                classes="dialog-hint",
            )

    def on_mount(self) -> None:
        self.query_one(f"#submit-{self.invalid_field}", Input).focus()
        if self.notice:
            self.call_after_refresh(self.query_one("#submit-error").scroll_visible, animate=False)

    def action_focus_next(self) -> None:
        self.focus_next()

    def action_focus_previous(self) -> None:
        self.focus_previous()

    @on(Input.Submitted)
    def input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "submit-output":
            self.query_one("#submit-source", Input).focus()
        elif event.input.id == "submit-source":
            self.query_one("#submit-note", Input).focus()
        else:
            self.submit()

    def submit(self) -> None:
        output = self.query_one("#submit-output", Input).value
        source = self.query_one("#submit-source", Input).value or None
        try:
            validate_submission_paths(output, source, proxy=self.source_required)
        except SubmissionPathError as exc:
            error = self.query_one("#submit-error", Static)
            error.update(f"[!] {exc}")
            self.query_one(f"#submit-{exc.field}", Input).focus()
            self.call_after_refresh(error.scroll_visible, animate=False)
            return
        if not self.source_required:
            output = expand_path(output)
            source = expand_path(source) if source else None
        self.dismiss(SubmitRequest(output, source, self.query_one("#submit-note", Input).value))

    @on(Button.Pressed, "#submit-confirm")
    def submit_clicked(self) -> None:
        self.submit()

    @on(Button.Pressed, "#submit-cancel")
    def cancel_clicked(self) -> None:
        self.action_cancel()

    def action_cancel(self) -> None:
        self.dismiss(None)


class TextReportScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, title: str, message: str, output: str) -> None:
        super().__init__()
        self.title_text = title
        self.message = message
        self.output = output

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="report-dialog"):
            yield Label(self.title_text, classes="dialog-title", markup=False)
            if self.message:
                yield Static(self.message, markup=False)
            if self.output:
                yield Static(self.output, id="report-content", markup=False)
            yield Static("Esc close", classes="dialog-hint")

    def on_mount(self) -> None:
        self.query_one("#report-dialog", VerticalScroll).focus()

    def action_close(self) -> None:
        self.dismiss(None)


class PlayMenu(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self, workspace_state: str = "missing", image_state: str = "missing"
    ) -> None:
        super().__init__()
        if workspace_state == "running":
            self.actions = (
                ("open", "Open Jupyter"),
                ("stop", "Stop — preserve containers and workspace"),
                ("restart", "Restart services"),
                ("recreate", "Recreate containers"),
                ("delete-container", "Delete containers — preserve workspace"),
                ("logs", "Logs — show recent output"),
                ("dashboard", "Dashboard — open Play manager"),
            )
        elif workspace_state == "stopped":
            self.actions = (
                ("start", "Start existing services"),
                ("recreate", "Recreate containers"),
                ("delete-container", "Delete containers — preserve workspace"),
                ("logs", "Logs — show recent output"),
                ("dashboard", "Dashboard — open Play manager"),
            )
        elif workspace_state == "ready":
            self.actions = (
                ("play", "Play — prepare and start"),
                ("recreate", "Recreate containers"),
                ("delete-container", "Delete containers — preserve workspace"),
                ("logs", "Logs — show recent output"),
                ("dashboard", "Dashboard — open Play manager"),
            )
        else:
            self.actions = (
                ("play", "Play — prepare and start"),
                ("pull", "Pull competition images"),
                ("dashboard", "Dashboard — open Play manager"),
            )
        if workspace_state not in {"running", "stopped"} and image_state == "ready":
            self.actions = (
                *self.actions[:-1],
                ("delete-image", "Delete cached images — preserve workspace"),
                self.actions[-1],
            )

    def compose(self) -> ComposeResult:
        with Vertical(id="play-dialog"):
            yield Label("Play actions", classes="dialog-title")
            yield OptionList(*(label for _, label in self.actions), id="play-list")
            yield Static("j/k or arrows move · Enter run · Esc cancel", classes="dialog-hint")

    def on_mount(self) -> None:
        options = self.query_one("#play-list", OptionList)
        options.highlighted = 0
        options.focus()

    @on(OptionList.OptionSelected, "#play-list")
    def selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.actions[event.option_index][0])

    def action_cancel(self) -> None:
        self.dismiss(None)


class HelpScreen(ModalScreen[None]):
    def __init__(self, context: str = "") -> None:
        super().__init__()
        self.context = context

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("question_mark", "close", "Close"),
    ]
    HELP = """\
Navigate
  j/k or ↑/↓       move
  Enter             open
  h/l or ←/→        move across panes or task views
  Esc               back
  Tab/Shift+Tab     cycle panes or form fields

Global
  / filter   r refresh   ? help   q/Ctrl+D quit
  1 overview   2 data   3 submissions   4 play
  d download   s submit   p play actions

Forms
  Space toggles choices. Tab moves. Enter confirms the final field.
  Right at the end of a path accepts a filesystem suggestion.
  Destructive Play actions require confirmation; workspace deletion requires its full reference.
"""

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-dialog"):
            yield Label("Nitro AI Judge keys", classes="dialog-title")
            yield Static(self.context, markup=False)
            yield Static(self.HELP)
            yield Static("? or Esc close", classes="dialog-hint")

    def action_close(self) -> None:
        self.dismiss(None)


class NitroTUI(App[int]):
    TITLE = "Nitro AI Judge"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("ctrl+d", "quit", "Quit", show=False),
        Binding("question_mark", "help", "Help"),
        Binding("slash", "filter", "Filter"),
        Binding("up", "move_entity_filter(-1)", "Previous match", show=False, priority=True),
        Binding("down", "move_entity_filter(1)", "Next match", show=False, priority=True),
        Binding("right", "complete_entity_filter", "Complete filter", show=False, priority=True),
        Binding("enter", "accept_entity_filter", "Accept highlight", show=False, priority=True),
        Binding("escape", "cancel_entity_filter", "Restore filter", show=False, priority=True),
        Binding("r", "refresh", "Refresh"),
        Binding("f", "toggle_final", "Toggle final", show=False),
        Binding("c", "cancel_play", "Cancel operation", show=False),
        Binding("g", "toggle_logs", "Follow/pause logs", show=False),
        Binding("f3", "search_next(1)", "Next match", show=False),
        Binding("shift+f3", "search_next(-1)", "Previous match", show=False),
        Binding("enter", "open", "Open"),
        Binding("escape", "back", "Back", show=False),
        Binding("h", "left", "Left", show=False),
        Binding("left", "left", "Left", show=False),
        Binding("l", "right", "Right", show=False),
        Binding("right", "right", "Right", show=False),
        Binding("j", "down", "Down", show=False),
        Binding("down", "down", "Down", show=False),
        Binding("k", "up", "Up", show=False),
        Binding("up", "up", "Up", show=False),
        Binding("tab", "next_pane", "Next pane", show=False, priority=True),
        Binding(
            "shift+tab",
            "previous_pane",
            "Previous pane",
            show=False,
            priority=True,
        ),
        Binding("1", "view(1)", "Overview", show=False),
        Binding("2", "view(2)", "Data", show=False),
        Binding("3", "view(3)", "Submissions", show=False),
        Binding("4", "view(4)", "Play", show=False),
        Binding("d", "download", "Download", show=False),
        Binding("s", "submit", "Submit"),
        Binding("p", "play_menu", "Play", show=False),
    ]

    CSS = """
    Screen {
        background: $background;
        color: $text;
    }

    #header-line {
        height: 2;
        padding: 0 1;
        background: $surface;
        color: $text;
        content-align: left middle;
    }

    #main {
        height: 1fr;
    }

    #contest-pane {
        width: 26%;
        min-width: 24;
        border-right: solid $border;
        background: $background;
    }

    #task-pane {
        width: 28%;
        min-width: 24;
        border-right: solid $border;
        background: $background;
    }

    #contest-pane.-focused, #task-pane.-focused {
        border-right: heavy $accent;
    }

    #right-pane {
        width: 1fr;
        background: $background;
    }

    #contest-title, #task-title, #view-nav {
        height: 2;
        padding: 0 1;
        background: $surface;
        color: $muted;
        content-align: left middle;
        text-style: bold;
    }

    #view-nav {
        padding: 0;
    }

    #view-nav Tab.-active {
        background: $panel;
        color: $text;
        text-style: bold;
    }

    #right-pane.-focused #view-nav .underline--bar {
        background: $accent;
    }

    #contest-filter, #task-filter, #submission-filter {
        display: none;
        height: 3;
        margin: 0 1;
    }

    #contest-filter.-open, #task-filter.-open, #submission-filter.-open {
        display: block;
    }

    ListView {
        height: 1fr;
        background: $background;
    }

    ListItem {
        height: auto;
        min-height: 2;
        padding: 0 1;
        color: $text;
        border-left: tall $background;
    }

    #contest-list ListItem, #task-list ListItem {
        min-height: 3;
    }

    #contest-list Label, #task-list Label {
        width: 1fr;
        text-overflow: ellipsis;
        text-wrap: nowrap;
    }

    ListItem.-highlight {
        background: $panel;
        color: $text;
        border-left: tall $accent;
        text-style: bold;
    }

    Screen.-no-color ListItem.-highlight {
        background: $background;
        color: $text;
        border-left: tall $foreground;
        text-style: bold reverse;
    }

    ContentSwitcher, .task-view {
        height: 1fr;
    }

    .task-view {
        padding: 1 2;
        background: $background;
    }

    #overview, #data-content, #play-content {
        height: auto;
        min-height: 100%;
    }

    #overview MarkdownHeader {
        margin: 1 0 0 0;
    }

    #overview MarkdownH1 {
        content-align: left middle;
        background: transparent;
        color: $text;
        text-style: bold;
    }

    #overview MarkdownH2, #overview MarkdownH3 {
        color: $accent;
        text-style: bold;
    }

    #overview MarkdownFence {
        background: $surface;
        border-left: tall $border;
        margin: 1 0;
    }

    #submission-list {
        height: 45%;
        min-height: 4;
        border-bottom: solid $border;
    }

    #submission-actions {
        height: 3;
        align-horizontal: right;
    }

    #submission-actions .section-title {
        width: 1fr;
        padding: 0 1;
        content-align: left middle;
        text-style: bold;
    }

    #new-submission {
        min-width: 18;
    }

    #play-log-scroll { height: 12; display: none; }
    #play-log-scroll.-open { display: block; }
    #play-operation { height: auto; }

    #submission-detail-scroll {
        height: 1fr;
        padding-top: 1;
    }

    #overview-search-result { display: none; height: auto; }
    #overview-search-result.-open { display: block; }

    #overview-filter {
        display: none;
        height: 3;
        margin-bottom: 1;
    }

    #overview-filter.-open {
        display: block;
    }

    #status-line {
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $muted;
    }

    #status-line.-error {
        color: $error;
        text-style: bold;
    }

    #status-line.-success {
        color: $success;
        text-style: bold;
    }

    #status-line.-warning {
        color: $warning;
        text-style: bold;
    }

    #too-small {
        display: none;
        height: 1fr;
        content-align: center middle;
        text-align: center;
        text-style: bold;
    }

    #main.-compact #contest-pane, #main.-compact #task-pane,
    #main.-compact #right-pane {
        width: 100%;
        border: none;
    }

    #main.-contests-only #task-pane, #main.-contests-only #right-pane,
    #main.-tasks-only #contest-pane, #main.-tasks-only #right-pane,
    #main.-right-only #contest-pane, #main.-right-only #task-pane {
        display: none;
    }

    #main.-too-small #contest-pane, #main.-too-small #task-pane,
    #main.-too-small #right-pane {
        display: none;
    }

    #main.-too-small #too-small {
        display: block;
    }

    Footer {
        background: $surface;
        color: $text;
    }

    ModalScreen {
        align: center middle;
        background: $background 85%;
    }

    #login-dialog, #confirm-dialog, #help-dialog, #submit-dialog,
    #download-dialog, #play-dialog, #report-dialog {
        width: 66;
        max-width: 92%;
        height: auto;
        max-height: 90%;
        padding: 1 2;
        background: $surface;
        border: solid $accent;
    }

    #download-dialog {
        height: 26;
    }

    #submit-dialog {
        max-height: 100%;
        padding: 0 1;
    }

    #submit-dialog .form-row {
        height: auto;
    }

    #submit-dialog .form-row Label {
        width: 18;
        height: 3;
        content-align: left middle;
    }

    #submit-dialog .form-row Input {
        width: 1fr;
    }

    #submit-dialog .dialog-hint {
        margin-top: 0;
    }

    .path-suggestions {
        max-height: 4;
        text-wrap: nowrap;
        text-overflow: ellipsis;
        scrollbar-size-vertical: 1;
        background: $background;
    }

    .path-suggestion-count {
        height: 1;
        color: $muted;
    }

    #download-categories {
        height: 8;
        background: $background;
    }

    #play-list, #confirm-list {
        height: auto;
        max-height: 12;
        background: $background;
    }

    OptionList > .option-list--option-highlighted,
    SelectionList > .option-list--option-highlighted {
        background: $accent;
        color: $background;
        text-style: bold reverse;
    }

    Input {
        background: $background;
        border: tall $border;
        color: $text;
    }

    Input:focus {
        border: tall $accent;
    }

    .dialog-title {
        height: 2;
        color: $accent;
        text-style: bold;
    }

    .dialog-hint {
        height: auto;
        margin-top: 1;
        color: $muted;
    }

    .form-error {
        height: auto;
        min-height: 1;
        color: $error;
        text-style: bold;
    }

    #login-error {
        height: 2;
        padding: 0 3;
        color: $muted;
        content-align: left middle;
        text-style: none;
    }

    #login-error.-error {
        color: $error;
        text-style: bold;
    }

    .dialog-actions {
        height: 3;
        align-horizontal: right;
    }

    .dialog-actions Button {
        min-width: 10;
        margin-left: 1;
    }
    """

    def __init__(self, manager_client: ManagerClient | None = None) -> None:
        super().__init__()
        self.register_theme(NAIJ_THEME)
        self.register_theme(MONO_THEME)
        self.theme = "naij-mono" if os.environ.get("NO_COLOR") is not None else "naij"
        self.session = TUIAuthSession()
        self.contests: list[dict[str, Any]] = []
        self.visible_contests: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.visible_tasks: list[dict[str, Any]] = []
        self.categories: list[str] = []
        self.submissions: list[dict[str, Any]] = []
        self.visible_submissions: list[dict[str, Any]] = []
        self._owned_submission_count = 0
        self._known_username = ""
        self._submissions_stale = True
        self._unlisted_submission = False
        self._submission_list_request: _SubmissionTask | None = None
        self._submission_list_worker: Worker | None = None
        self._submission_detail_request: _SubmissionSelection | None = None
        self._submission_detail_worker: Worker | None = None
        self._submission_poll_key: _SubmissionSelection | None = None
        self._submission_poller: Worker | None = None
        self._submission_final_busy = False
        self._entity_filter: _EntityFilterEdit | None = None
        self._entity_render_lock = asyncio.Lock()
        self._rendered_filters: dict[str, str] = {}
        self.current_contest: dict[str, Any] | None = None
        self.current_task: dict[str, Any] | None = None
        self.current_submission: dict[str, Any] | None = None
        self.submission_focus = "list"
        self.active_pane = "contests"
        self.active_view = 1
        self.layout_mode = "wide"
        self.contest_generation = 0
        self.task_generation = 0
        self.submission_generation = 0
        self._login_open = False
        self.manager_client = manager_client
        self.play_snapshot: dict[str, Any] = {}
        self.play_operations: dict[tuple[str, str], dict] = {}
        self.log_lines: deque[str] = deque(maxlen=2000)
        self.logs_following = False
        self.log_generation = 0
        self.log_reference: tuple[str, str] | None = None

    def _manager(self) -> ManagerClient:
        if self.manager_client is None:
            self.manager_client = ManagerClient.from_state()
        return self.manager_client

    def compose(self) -> ComposeResult:
        yield Static("Nitro AI Judge · Contest browser", id="header-line")
        with Horizontal(id="main"):
            with Vertical(id="contest-pane"):
                yield Static("Contests", id="contest-title")
                yield Input(placeholder="Filter contests", id="contest-filter")
                yield ListView(id="contest-list")
            with Vertical(id="task-pane"):
                yield Static("Tasks", id="task-title")
                yield Input(placeholder="Filter tasks", id="task-filter")
                yield ListView(id="task-list")
            with Vertical(id="right-pane"):
                yield Tabs(
                    Tab("1 Overview", id="tab-overview"),
                    Tab("2 Data", id="tab-data"),
                    Tab("3 Submissions", id="tab-submissions"),
                    Tab("4 Play", id="tab-play"),
                    active="tab-overview",
                    id="view-nav",
                )
                with ContentSwitcher(initial="view-overview", id="task-views"):
                    with VerticalScroll(id="view-overview", classes="task-view"):
                        yield Input(placeholder="Search statement · F3 next · Shift+F3 previous · Esc close", id="overview-filter")
                        yield Static("", id="overview-search-result", markup=False)
                        yield Markdown(
                            "Select a contest to begin.",
                            id="overview",
                        )
                    with VerticalScroll(id="view-data", classes="task-view"):
                        yield Static(
                            "Select a task to inspect its data.",
                            id="data-content",
                            markup=False,
                        )
                    with Vertical(id="view-submissions", classes="task-view"):
                        with Horizontal(id="submission-actions"):
                            yield Static(
                                "Your submissions",
                                id="submission-title",
                                classes="section-title",
                                markup=False,
                            )
                            yield Button(
                                "New submission",
                                id="new-submission",
                                variant="success",
                            )
                            yield Button("Set final", id="submission-final", disabled=True)
                        yield Input(
                            placeholder="Filter submissions",
                            id="submission-filter",
                        )
                        yield ListView(id="submission-list")
                        with VerticalScroll(id="submission-detail-scroll"):
                            yield Static(
                                "Select a submission.",
                                id="submission-detail",
                                markup=False,
                            )
                    with VerticalScroll(id="view-play", classes="task-view"):
                        with Horizontal(classes="dialog-actions"):
                            yield Button("Cancel operation", id="play-cancel", disabled=True)
                            yield Button("Follow logs", id="play-follow")
                        yield Static("", id="play-operation", markup=False)
                        with VerticalScroll(id="play-log-scroll"):
                            yield Static("", id="play-live-logs", markup=False)
                        yield Static(
                            "Select a contest to inspect local play.",
                            id="play-content",
                            markup=False,
                        )
            yield Static(
                "Terminal too small\nResize to at least 60 × 20",
                id="too-small",
            )
        yield Static("Starting…", id="status-line", markup=False)
        yield Footer()

    async def on_mount(self) -> None:
        if os.environ.get("NO_COLOR") is not None:
            self.screen.add_class("-no-color")
        self._restore_cache()
        await self.render_left()
        self._render_view_nav()
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()
        self.authenticate()

    def on_resize(self, event: Any) -> None:
        self._apply_layout(event.size.width, event.size.height)

    def _apply_layout(self, width: int, height: int) -> None:
        # Resize/tab events already queued by Textual may be delivered while the
        # default screen is being torn down.  The layout no longer exists then.
        mains = self.query("#main")
        if not mains:
            return
        main = mains.first(Horizontal)
        main.remove_class(
            "-compact",
            "-contests-only",
            "-tasks-only",
            "-right-only",
            "-too-small",
        )
        if width < 60 or height < 20:
            self.layout_mode = "too-small"
            main.add_class("-too-small")
        elif width < 100:
            self.layout_mode = "compact"
            main.add_class("-compact")
            main.add_class(
                {
                    "contests": "-contests-only",
                    "tasks": "-tasks-only",
                    "right": "-right-only",
                }[self.active_pane]
            )
        else:
            self.layout_mode = "wide"
        self.query_one("#header-line").display = self.layout_mode != "too-small"
        self.query_one("#status-line").display = self.layout_mode != "too-small"
        self.query_one(Footer).display = self.layout_mode != "too-small"
        self._mark_focus()

    def _restore_cache(self) -> None:
        self.contests = cached_items("contests", "all") or cached_items(
            "contests", "featured"
        )
        context = load_context()
        contest = selected_contest(context)
        if contest:
            self.current_contest = next(
                (item for item in self.contests if contest_ref(item) == contest),
                {
                    "organizationSlug": contest[0],
                    "competitionSlug": contest[1],
                    "title": contest[1],
                },
            )
            self.active_pane = "tasks"
            self.tasks = cached_items("tasks", f"{contest[0]}/{contest[1]}")
            task_id = selected_task(context)
            if task_id:
                self.current_task = next(
                    (
                        item
                        for item in self.tasks
                        if str(item.get("id")) == str(task_id)
                    ),
                    None,
                )
                if self.current_task:
                    self._restore_submission_cache(context)
                    self._restore_task_file_cache(context)
                    self._render_task_overview(self.current_task)
        self._update_header()
        if self.contests or self.tasks:
            self.set_status("Cached data shown · connecting…")

    @property
    def task_cache_key(self) -> str:
        if not self.current_contest or not self.current_task:
            return ""
        org, comp = contest_ref(self.current_contest)
        return f"{org}/{comp}/{self.current_task.get('id')}"

    def _contest_is_current(self, generation: int, org: str, comp: str) -> bool:
        return (
            generation == self.contest_generation
            and self.current_contest is not None
            and contest_ref(self.current_contest) == (org, comp)
        )

    def _task_is_current(
        self,
        contest_generation: int,
        task_generation: int,
        org: str,
        comp: str,
        task_id: str,
    ) -> bool:
        return (
            self._contest_is_current(contest_generation, org, comp)
            and task_generation == self.task_generation
            and self.current_task is not None
            and str(self.current_task.get("id")) == task_id
        )

    def _stop_submission_reads(self) -> None:
        self._stop_submission_poll()
        if self._submission_detail_worker is not None:
            self._submission_detail_worker.cancel()
            self._submission_detail_worker = None
        self._submission_detail_request = None

    def _stop_submission_list_refresh(self) -> None:
        if self._submission_list_worker is not None:
            self._submission_list_worker.cancel()
            self._submission_list_worker = None
        self._submission_list_request = None

    def _clear_submission_context(self) -> None:
        self._stop_submission_reads()
        self._stop_submission_list_refresh()
        self.submission_generation += 1
        self.current_submission = None
        self.submissions = []
        self.visible_submissions = []
        self._owned_submission_count = 0
        self._unlisted_submission = False
        self._submissions_stale = True
        self._rendered_filters.pop("submission-filter", None)
        self.submission_focus = "list"
        self.query_one("#submission-detail", Static).update("Select a submission.")
        self._update_submission_title()
        if self.active_view == 3:
            self.render_submissions_worker()

    def _clear_task_context(self) -> None:
        self.task_generation += 1
        self.current_task = None
        self.categories = []
        self.query_one("#overview", Markdown).update("Select a task to begin.")
        self.query_one("#data-content", Static).update(
            "Select a task to inspect its data."
        )
        self._clear_submission_context()

    def set_status(self, message: str, kind: str = "") -> None:
        status = self.query_one("#status-line", Static)
        status.remove_class("-error", "-success", "-warning")
        if kind:
            status.add_class(f"-{kind}")
        prefix = "[!] " if kind in {"error", "warning"} else ("[OK] " if kind == "success" else "")
        status.update(prefix + message)

    def _update_header(self) -> None:
        parts: list[tuple[str, str]] = []
        if self.current_contest:
            org, comp = contest_ref(self.current_contest)
            parts.append((f"{org}/{comp}", "bold"))
        if self.current_task:
            number = next(
                (
                    str(index)
                    for index, task in enumerate(self.tasks, 1)
                    if str(task.get("id")) == str(self.current_task.get("id"))
                ),
                str(self.current_task.get("id")),
            )
            parts.append(
                (f"{number}. {self.current_task.get('title') or '?'}", "bold")
            )
        if self.session.state:
            parts.append(
                (str(self.session.state.get("username") or "signed in"), "dim")
            )
        header = Text()
        header.append(
            "Nitro AI Judge",
            style="bold reverse"
            if os.environ.get("NO_COLOR") is not None
            else f"bold {ACCENT}",
        )
        for value, style in parts:
            header.append("  ›  ", style="dim")
            header.append(value, style=style)
        self.query_one("#header-line", Static).update(header)

    @staticmethod
    def _highlight_key(view: ListView) -> tuple[str, ...] | None:
        item = view.highlighted_child
        return item.entity_key if isinstance(item, EntityItem) else None

    @staticmethod
    def _highlight_entity(view: ListView, key: tuple[str, ...] | None) -> None:
        view.index = 0 if key is None else next(
            (
                index
                for index, item in enumerate(view.children)
                if isinstance(item, EntityItem) and item.entity_key == key
            ),
            0,
        )

    async def _render_entity_list(
        self,
        name: str,
        query: str,
        items: Iterable[EntityItem],
        selected: tuple[str, ...] | None,
    ) -> EntityItem | None:
        view = self.query_one(f"#{name}-list", ListView)
        previous = self._highlight_key(view)

        async def replace_items() -> None:
            await view.clear()
            await view.extend(items)
            edit = self._entity_filter
            if edit is not None and edit.view is view:
                self._highlight_entity(view, edit.highlight)
                edit.highlight = self._highlight_key(view) or edit.highlight
            else:
                self._highlight_entity(view, (previous or selected) if query else selected)
            self._rendered_filters[f"{name}-filter"] = query

        # A cancelled render must not leave the list between clear and mount.
        await _finish_dom_update(replace_items())
        item = view.highlighted_child
        return item if isinstance(item, EntityItem) else None

    @staticmethod
    def _contest_item(contest: dict[str, Any]) -> EntityItem:
        reference = contest_ref(contest)
        return EntityItem(
            contest,
            contest_label(contest),
            key=reference,
            completion="/".join(reference),
        )

    async def render_contests(self) -> None:
        async with self._entity_render_lock:
            query = self.query_one("#contest-filter", Input).value
            self.visible_contests = [
                item
                for item in self.contests
                if _matches(f"{item.get('title', '')} {'/'.join(contest_ref(item))}", query)
            ]
            self.query_one("#contest-title", Static).update(
                f"Contests  {len(self.visible_contests)}/{len(self.contests)}"
            )
            await self._render_entity_list(
                "contest",
                query,
                (self._contest_item(item) for item in self.visible_contests),
                contest_ref(self.current_contest) if self.current_contest else None,
            )

    async def render_tasks(self) -> None:
        async with self._entity_render_lock:
            query = self.query_one("#task-filter", Input).value
            visible_numbered = [
                (number, item)
                for number, item in enumerate(self.tasks, 1)
                if _matches(
                    f"{number} {item.get('title', '')} {item.get('synopsis', '')} {item.get('id', '')}",
                    query,
                )
            ]
            self.visible_tasks = [item for _, item in visible_numbered]
            self.query_one("#task-title", Static).update(
                f"Tasks  {len(self.visible_tasks)}/{len(self.tasks)}"
            )
            await self._render_entity_list(
                "task",
                query,
                (
                    EntityItem(
                        item,
                        task_label(item, number),
                        key=(str(item.get("id")),),
                        completion=str(number),
                    )
                    for number, item in visible_numbered
                ),
                (str(self.current_task.get("id")),) if self.current_task else None,
            )

    async def render_left(self) -> None:
        await self.render_contests()
        await self.render_tasks()

    @on(Input.Changed, "#contest-filter, #task-filter, #submission-filter")
    async def entity_filter_changed(self, event: Input.Changed) -> None:
        await self._render_entity_filter(event.input)

    async def _render_entity_filter(self, field: Input) -> None:
        while True:
            async with self._entity_render_lock:
                if self._rendered_filters.get(field.id or "") == field.value:
                    return
            if field.id == "contest-filter":
                await self.render_contests()
            elif field.id == "task-filter":
                await self.render_tasks()
            else:
                await self.render_submissions()

    @work(group="task-render", exclusive=True)
    async def render_tasks_worker(self) -> None:
        await self.render_tasks()

    @on(ListView.Highlighted, "#contest-list")
    def contest_highlighted(self, event: ListView.Highlighted) -> None:
        if (
            isinstance(event.item, EntityItem)
            and event.item is event.list_view.highlighted_child
            and self.active_pane == "contests"
        ):
            self._render_context_preview(event.item.entity, "contests")

    @on(ListView.Highlighted, "#task-list")
    def task_highlighted(self, event: ListView.Highlighted) -> None:
        if (
            isinstance(event.item, EntityItem)
            and event.item is event.list_view.highlighted_child
            and self.active_pane == "tasks"
        ):
            self._render_context_preview(event.item.entity, "tasks")

    @on(ListView.Selected, "#contest-list")
    def contest_selected(self, event: ListView.Selected) -> None:
        if not isinstance(event.item, EntityItem):
            return
        self.open_contest(event.item.entity)

    @on(ListView.Selected, "#task-list")
    def task_selected(self, event: ListView.Selected) -> None:
        if not isinstance(event.item, EntityItem):
            return
        self.open_task(event.item.entity)

    def _render_context_preview(
        self, entity: dict[str, Any], pane: str
    ) -> None:
        if pane == "contests":
            org, comp = contest_ref(entity)
            title = entity.get("title") or comp
            start = format_datetime_ms(entity.get("competitionStart"))
            end = format_datetime_ms(entity.get("competitionEnd"))
            text = f"# {title}\n\n`{org}/{comp}`"
            if entity.get("competitionStart") or entity.get("competitionEnd"):
                text += f"\n\n{start} → {end}"
            text += "\n\nPress Enter to open tasks."
        else:
            number = next(
                (
                    index
                    for index, item in enumerate(self.tasks, 1)
                    if item is entity
                ),
                "?",
            )
            text = (
                f"# {number}. {entity.get('title') or '?'}\n\n"
                f"{entity.get('synopsis') or 'No synopsis available.'}\n\n"
                "Press Enter to open the task."
            )
        self.query_one("#overview", Markdown).update(text)

    def open_contest(self, contest: dict[str, Any]) -> None:
        self._close_entity_filter()
        self._pause_logs()
        self.query_one("#play-log-scroll", VerticalScroll).remove_class("-open")
        self.query_one("#play-operation", Static).update("")
        self.contest_generation += 1
        self._clear_task_context()
        self.play_snapshot = {}
        self.query_one("#play-content", Static).update(
            "Select Play to load this contest's local state."
        )
        self.current_contest = contest
        self.active_pane = "tasks"
        org, comp = contest_ref(contest)
        set_contest(contest)
        self.tasks = cached_items("tasks", f"{org}/{comp}")
        self.query_one("#task-filter", Input).value = ""
        self.render_tasks_worker()
        self._update_header()
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()
        self.set_status("Cached tasks shown · refreshing…")
        self.refresh_tasks()

    def open_task(self, task: dict[str, Any]) -> None:
        self._close_entity_filter()
        self.task_generation += 1
        self._clear_submission_context()
        self.current_task = task
        context = set_task(task)
        self._restore_submission_cache(context)
        self._restore_task_file_cache(context)
        self.active_view = 1
        self.active_pane = "right"
        self._render_task_overview(task)
        self._show_active_view()
        self._update_header()
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()
        self.set_status("Cached task shown · refreshing…")
        self.refresh_task()
        self.refresh_categories()

    def _render_task_overview(self, task: dict[str, Any]) -> None:
        title = str(task.get("title") or "?")
        statement = str(
            task.get("statement")
            or task.get("synopsis")
            or "No statement is available."
        ).strip()
        markdown = statement if statement.startswith("#") else f"# {title}\n\n{statement}"
        self.overview_source = markdown
        self.query_one("#overview", Markdown).update(markdown)
        self._update_overview_search()

    def _render_view_nav(self) -> None:
        self._refresh_context_bindings()
        self._update_final_button()
        tabs = self.query_one("#view-nav", Tabs)
        tabs.active = (
            "tab-overview",
            "tab-data",
            "tab-submissions",
            "tab-play",
        )[self.active_view - 1]
        count = (
            f" · {len(self.visible_submissions)}/{self._owned_submission_count}"
            if self.active_view == 3
            else ""
        )
        tabs.get_tab("tab-submissions").label = f"3 Submissions{count}"

    @on(Tabs.TabActivated, "#view-nav")
    def view_tab_activated(self, event: Tabs.TabActivated) -> None:
        # A programmatic tab update can leave this event queued until after
        # Textual has removed the final screen during shutdown.
        if not self.is_running or not self.screen_stack or not self.query("#main"):
            return
        number = {
            "tab-overview": 1,
            "tab-data": 2,
            "tab-submissions": 3,
            "tab-play": 4,
        }.get(event.tab.id)
        if number is not None and number != self.active_view:
            self.action_view(number)

    def _show_active_view(self) -> None:
        if not self.query("#task-views"):
            return
        ids = ("view-overview", "view-data", "view-submissions", "view-play")
        self.query_one("#task-views", ContentSwitcher).current = ids[
            self.active_view - 1
        ]
        self._render_view_nav()
        if self.active_view != 3:
            self._stop_submission_reads()
            self._stop_submission_list_refresh()
        if self.active_view != 4:
            self._pause_logs()
        elif self.current_contest:
            self._render_play_operation()
        if self.active_view == 3:
            self.render_submissions_worker()
            self.refresh_submissions()
        elif self.active_view == 4 and self.current_contest:
            self.refresh_play_status()

    async def _adopt_submission_owner(self, username: str) -> None:
        if not username or username == self._known_username:
            return
        account = self.session.account_generation
        async with self._entity_render_lock:
            if account != self.session.account_generation:
                return
            self._known_username = username
            if self.current_task:
                self._restore_submission_cache(load_context())
                await self._render_submissions()

    async def _connected(self, state: dict[str, Any], message: str, kind: str = "") -> None:
        username = get_username(state)
        if not username:
            raise LoginRequired("Saved login does not identify an account.")
        account = self.session.account_generation
        await self._adopt_submission_owner(username)
        if account != self.session.account_generation:
            return
        self.session.install(state)
        self._update_header()
        self._update_final_button()
        self.set_status(message, kind)
        if self.current_contest:
            self.refresh_tasks()
            if self.current_task:
                self.refresh_task()
                self.refresh_categories()
                if self._submission_view_active():
                    self._resume_pending_submission_poll_current()
                    self.refresh_submissions()
        else:
            self.refresh_contests()

    @work(group="authenticate", exclusive=True)
    async def authenticate(self) -> None:
        account = self.session.account_generation
        try:
            state = await asyncio.to_thread(load_state)
            if account != self.session.account_generation:
                return
            if not state:
                self.require_login("Sign in to load live contest data.")
                return
            await self._adopt_submission_owner(get_username(state))
            if account != self.session.account_generation:
                return
            fresh = await self.session.restore(state)
            if not fresh:
                self.require_login("Saved login expired.")
                return
            await self._connected(fresh, "Connected · refreshing…")
        except (CredentialsError, LoginRequired) as exc:
            self.require_login(str(exc))
        except Exception as exc:
            self.require_login(f"Could not restore login: {exc}.")

    def require_login(self, message: str) -> None:
        if not self._login_open:
            self._login_open = True
            self.session.clear()
            self._stop_submission_reads()
            self._stop_submission_list_refresh()
            self._submissions_stale = True
            self._update_header()
            self._update_submission_title()
            self._render_view_nav()
            self.login_flow()
        self.set_status(f"{message} Cached data remains available.", "error")

    @work(group="login-flow", exclusive=True)
    async def login_flow(self) -> None:
        try:
            login = await self.push_screen_wait(LoginScreen())
            if not login:
                self.set_status("Offline · cached data remains available.")
                return
            await self.session.save_login(login["tokens"], login["username"])
            state = await asyncio.to_thread(load_state)
            if not state:
                raise LoginRequired("Login response did not contain usable credentials.")
            await self._connected(state, "Signed in · refreshing…", "success")
        except (CredentialsError, LoginRequired, OSError) as exc:
            self.set_status(f"Could not sign in: {exc} Cached data remains available.", "error")
        finally:
            self._login_open = False

    def _network_error(self, context: str, exc: BaseException) -> None:
        if isinstance(exc, LoginRequired) or _auth_failure(exc):
            self.require_login(f"{context}: authentication required.")
        else:
            self.set_status(
                f"{context}: {exc}. Cached data remains available.",
                "error",
            )

    @work(group="contests", exclusive=True)
    async def refresh_contests(self) -> None:
        self.set_status("Loading contests…")
        try:
            contests = await self.session.call(
                load_competitions,
                page=None,
                page_size=TUI_CONTEST_PAGE_SIZE,
                featured=None,
                all_pages=True,
            )
            self.contests = contests
            update_cache("contests", "all", contests)
            await self.render_contests()
            self.set_status(f"{len(contests)} contests", "success")
        except Exception as exc:
            self._network_error("Could not load contests", exc)

    @work(group="tasks", exclusive=True)
    async def refresh_tasks(self) -> None:
        if not self.current_contest:
            return
        generation = self.contest_generation
        org, comp = contest_ref(self.current_contest)
        self.set_status("Loading tasks…")
        try:
            tasks = await self.session.call(load_tasks, org, comp)
            if not self._contest_is_current(generation, org, comp):
                return
            statements = {
                str(item.get("id")): item.get("statement")
                for item in self.tasks
                if item.get("statement")
            }
            tasks = [
                (
                    {**task, "statement": statements[str(task.get("id"))]}
                    if str(task.get("id")) in statements
                    and not task.get("statement")
                    else task
                )
                for task in tasks
            ]
            self.tasks = tasks
            update_cache("tasks", f"{org}/{comp}", tasks)
            await self.render_tasks()
            self.set_status(f"{len(tasks)} tasks", "success")
        except Exception as exc:
            if self._contest_is_current(generation, org, comp):
                self._network_error("Could not load tasks", exc)

    @work(group="task", exclusive=True)
    async def refresh_task(self) -> None:
        if not self.current_contest or not self.current_task:
            return
        contest_generation = self.contest_generation
        task_generation = self.task_generation
        org, comp = contest_ref(self.current_contest)
        task_id = str(self.current_task.get("id"))
        try:
            payload = await self.session.call(
                load_task_view, org, comp, task_id
            )
            if not self._task_is_current(
                contest_generation, task_generation, org, comp, task_id
            ):
                return
            task = payload["task"]
            loaded_task_id = str(task.get("id"))
            existing = next(
                (
                    item
                    for item in self.tasks
                    if str(item.get("id")) == loaded_task_id
                ),
                {},
            )
            task = {**existing, **task}
            found = any(
                str(item.get("id")) == loaded_task_id for item in self.tasks
            )
            self.tasks = [
                task if str(item.get("id")) == loaded_task_id else item
                for item in self.tasks
            ]
            if not found:
                self.tasks.append(task)
            update_cache("tasks", f"{org}/{comp}", self.tasks)
            self.current_task = task
            set_task(task)
            self._render_task_overview(task)
            self._update_header()
            self.set_status("Task loaded", "success")
        except Exception as exc:
            if self._task_is_current(
                contest_generation, task_generation, org, comp, task_id
            ):
                self._network_error("Could not load task", exc)

    def _render_task_files(self, categories: list[str] | None, *, cached: bool = False) -> None:
        self.categories = categories or []
        view = self.query_one("#data-content", Static)
        if categories is None:
            view.update("Loading task data…")
            return
        lines = ["Cached task data" if cached else "Available task data", ""]
        lines.extend(f"• {task_file_label(category)}" for category in categories)
        if categories:
            lines.extend(("", "Press d to choose files and a destination."))
        else:
            lines.append("No downloadable data was found.")
        view.update("\n".join(lines))

    def _restore_task_file_cache(self, context: dict[str, Any]) -> None:
        contest = selected_contest(context)
        task = selected_task(context)
        if contest and task:
            self._render_task_files(cached_task_file_categories(*contest, task, context=context), cached=True)

    @work(group="categories", exclusive=True)
    async def refresh_categories(self) -> None:
        if not self.current_contest or not self.current_task:
            return
        contest_generation = self.contest_generation
        task_generation = self.task_generation
        org, comp = contest_ref(self.current_contest)
        task_id = str(self.current_task.get("id"))
        try:
            categories = await self.session.call(
                load_task_file_categories, org, comp, task_id
            )
            if not self._task_is_current(
                contest_generation, task_generation, org, comp, task_id
            ):
                return
            self._render_task_files(categories)
        except Exception as exc:
            if self._task_is_current(
                contest_generation, task_generation, org, comp, task_id
            ):
                if isinstance(exc, (TaskFilePermissionError, AuthenticationRequired, AuthenticationRedirect, LoginRequired)):
                    self._render_task_files([])
                self._network_error("Could not load task data", exc)

    def _update_overview_search(self) -> None:
        fields = self.query("#overview-filter")
        results = self.query("#overview-search-result")
        if not fields or not results:
            return
        field = fields.first(Input)
        source = getattr(self, "overview_source", "") or str((self.current_task or {}).get("statement") or "")
        query = field.value
        result = results.first(Static)
        active = bool(query and field.has_class("-open"))
        result.set_class(active, "-open")
        self.query_one("#overview", Markdown).display = not active
        self.overview_matches = list(re.finditer(re.escape(query), source, re.IGNORECASE)) if query else []
        if not active:
            return
        count = len(self.overview_matches)
        self.overview_match_index = getattr(self, "overview_match_index", 0) % max(1, count)
        text = Text(source)
        for index, match in enumerate(self.overview_matches):
            text.stylize("bold reverse" if index == self.overview_match_index else "underline", match.start(), match.end())
        result.update(text)
        if self.query("#status-line"):
            self.set_status(f"Match {self.overview_match_index + 1 if count else 0}/{count} · F3 next · Shift+F3 previous · Esc closes")
        if count:
            self.call_after_refresh(self._scroll_overview_match)

    def _scroll_overview_match(self) -> None:
        from textual.geometry import Region
        if not getattr(self, "overview_matches", []):
            return
        match = self.overview_matches[self.overview_match_index]
        result = self.query_one("#overview-search-result", Static)
        prefix = Text(self.overview_source[:match.start()])
        row = max(0, len(prefix.wrap(self.console, max(1, result.content_region.width))) - 1)
        self.query_one("#view-overview", VerticalScroll).scroll_to_region(
            Region(0, result.virtual_region.y + row, 1, 1), animate=False, top=True, immediate=True,
        )

    def action_search_next(self, direction: int) -> None:
        if self.active_view == 1 and self.query_one("#overview-filter", Input).has_class("-open"):
            self.overview_match_index = getattr(self, "overview_match_index", 0) + direction
            self._update_overview_search()

    @on(Input.Changed, "#overview-filter")
    def overview_filter_changed(self) -> None:
        self.overview_match_index = 0
        self._update_overview_search()

    @on(Input.Submitted, "#overview-filter")
    def overview_filter_submitted(self) -> None:
        self.query_one("#view-overview", VerticalScroll).focus()

    @staticmethod
    def _submission_key(submission: dict[str, Any]) -> tuple[str, str]:
        return _submission_id(submission), submission_mode(submission)

    @classmethod
    def _submission_item(cls, submission: dict[str, Any]) -> EntityItem:
        key = cls._submission_key(submission)
        label = submission_label(submission).replace("\n", f" · {key[1]}\n", 1)
        return EntityItem(submission, label, key=key, completion=key[0])

    @staticmethod
    def _submission_matches(submission: dict[str, Any], query: str) -> bool:
        return not query or _matches(
            _submission_id(submission) + " " + " ".join(
                str(submission.get(key) or "")
                for key in ("username", "author", "state", "note", "verdictMessage", "verdict")
            ) + " " + submission_mode(submission),
            query,
        )

    def _owned_submissions(self) -> list[dict[str, Any]]:
        return owned_submissions(self.submissions, self._known_username or None)

    def _update_submission_title(self, owned: list[dict[str, Any]] | None = None) -> None:
        title = "Your submissions"
        if self._submissions_stale:
            if owned is None:
                owned = self._owned_submissions()
            item = owned[0] if owned else self.current_submission or {}
            owner = submission_owner(item)
            if owner:
                title = f"Stale cache · {owner}"
        self.query_one("#submission-title", Static).update(title)

    @classmethod
    def _stored_submission_key(cls, value: Any) -> tuple[str, str] | None:
        if isinstance(value, dict):
            return cls._submission_key(value)
        if isinstance(value, str):
            return value, "partial"
        return None

    def _save_submission_selection(
        self, submission: dict[str, Any] | None, *, previous: Any = None
    ) -> None:
        if not self.current_contest or not self.current_task:
            return
        contest = contest_ref(self.current_contest)
        task = str(self.current_task["id"])
        previous_key = self._stored_submission_key(previous)

        def select(context: dict[str, Any]) -> None:
            if selected_contest(context) != contest or selected_task(context) != task:
                return
            if submission is not None:
                context["submission"] = submission
            elif self._stored_submission_key(context.get("submission")) == previous_key:
                context.pop("submission", None)

        mutate_context(select)

    def _set_submission_selection(
        self, submission: dict[str, Any] | None, *, unlisted: bool = False, save: bool = True
    ) -> None:
        previous = self.current_submission
        key = None
        if submission is not None:
            key = self._submission_key(submission)
            if submission.get("id") != key[0] or submission.get("_mode") != key[1]:
                submission = {**submission, "id": key[0], "_mode": key[1]}
        if key != self._stored_submission_key(previous):
            self.submission_generation += 1
            self._stop_submission_reads()
        self._unlisted_submission = unlisted
        if previous != submission:
            self.current_submission = submission
            if save:
                self._save_submission_selection(submission, previous=previous)
        self.query_one("#submission-detail", Static).update(
            submission_details(submission) if submission else "Select a submission."
        )

    def _restore_submission_cache(self, context: dict[str, Any]) -> None:
        self.submissions = cached_owned_submissions(
            self.task_cache_key, self._known_username or None, context=context
        )
        self._submissions_stale = True
        stored = context.get("submission")
        key = self._stored_submission_key(stored)
        row = next((row for row in self.submissions if self._submission_key(row) == key), None)
        if row is not None and isinstance(stored, dict):
            stored_owner = submission_owner(stored)
            if stored_owner:
                row = {**stored, **row} if stored_owner == submission_owner(row) else None
        self._set_submission_selection(row, save=False)
        if self.current_submission != stored:
            self._save_submission_selection(self.current_submission, previous=stored)
        self._update_submission_title()

    def _reconcile_submission(
        self, owned: list[dict[str, Any]], query: str, *, received: bool = False
    ) -> None:
        current = self.current_submission
        if current is None:
            return
        key = self._submission_key(current)
        row = next((row for row in owned if self._submission_key(row) == key), None)
        if row is not None and self._submission_matches(row, query):
            # A pending list synopsis can lag behind feedback that has already
            # reached a terminal state. Keep the newer feedback in that case.
            lagging = current.get("state") and not submission_pending(current) and submission_pending(row)
            merged = {**current, **row} if received and not lagging else {**row, **current}
            self._set_submission_selection(merged)
        elif not (
            row is None
            and self._unlisted_submission
            and submission_owner(current) == self._known_username
            and self._submission_matches(current, query)
        ):
            self._set_submission_selection(None)

    async def render_submissions(self) -> None:
        async with self._entity_render_lock:
            await self._render_submissions()

    async def _render_submissions(self, *, received: bool = False) -> None:
        query = self.query_one("#submission-filter", Input).value
        owned = self._owned_submissions()
        self.visible_submissions = [
            row for row in owned if self._submission_matches(row, query)
        ]
        self._owned_submission_count = len(owned)
        preview = self._entity_filter is not None
        if not preview or received:
            self._reconcile_submission(owned, "" if preview else query, received=received)
        selected = self._stored_submission_key(self.current_submission)
        await self._render_entity_list(
            "submission", query, (self._submission_item(row) for row in self.visible_submissions), selected
        )
        self._update_submission_title(owned)
        self._render_view_nav()
        self._resume_pending_submission_poll_current()

    @work(group="submission-render", exclusive=True)
    async def render_submissions_worker(self) -> None:
        await self.render_submissions()

    def _submission_view_active(self) -> bool:
        return self.active_pane == "right" and self.active_view == 3

    def _submission_task(self) -> _SubmissionTask | None:
        username = self.session.username
        if not username or not self.current_contest or not self.current_task:
            return None
        org, comp = contest_ref(self.current_contest)
        return _SubmissionTask(
            username, self.session.account_generation, self.contest_generation,
            self.task_generation, org, comp, str(self.current_task["id"]),
        )

    def _submission_task_is_current(self, scope: _SubmissionTask) -> bool:
        return (
            scope.account_generation == self.session.account_generation
            and scope.username == self.session.username
            and self._task_is_current(
                scope.contest_generation, scope.task_generation, scope.org, scope.comp, scope.task_id
            )
        )

    def _selected_visible_submission(self, *, unlisted: bool = False) -> dict[str, Any] | None:
        submission = self.current_submission
        if not self._submission_view_active() or not submission or not _submission_id(submission):
            return None
        username = self.session.username
        if not username or submission_owner(submission) != username:
            return None
        key = self._submission_key(submission)
        query = self.query_one("#submission-filter", Input).value
        if any(
            self._submission_key(row) == key and self._submission_matches(row, query)
            for row in self.visible_submissions
        ):
            return submission
        if unlisted and self._unlisted_submission and self._submission_matches(submission, query):
            return submission
        return None

    def _submission_request(self) -> _SubmissionSelection | None:
        submission = self._selected_visible_submission(unlisted=True)
        if submission is None:
            return None
        scope = self._submission_task()
        if scope is not None:
            return _SubmissionSelection(scope, self._submission_key(submission), self.submission_generation)
        return None

    def _submission_request_is_current(self, request: _SubmissionSelection) -> bool:
        if not self._submission_task_is_current(request.task) or request.generation != self.submission_generation:
            return False
        submission = self._selected_visible_submission(unlisted=True)
        return submission is not None and self._submission_key(submission) == request.key

    def _final_candidate(self, *, require_highlight: bool = True) -> dict[str, Any] | None:
        if self._entity_filter is not None:
            return None
        submission = self._selected_visible_submission()
        if submission is None or not submission.get("state") or submission_pending(submission):
            return None
        if require_highlight and self._highlight_key(
            self.query_one("#submission-list", ListView)
        ) != self._submission_key(submission):
            return None
        return submission

    def _can_toggle_final(self) -> bool:
        return not self._submission_final_busy and self._final_candidate() is not None

    def _update_final_button(self) -> None:
        final = self.query_one("#submission-final", Button)
        final.disabled = not self._can_toggle_final()
        final.label = "Unset final" if (self.current_submission or {}).get("isFinal") else "Set final"

    @on(Button.Pressed, "#new-submission")
    def new_submission_clicked(self) -> None:
        self.action_submit()

    @on(Button.Pressed, "#submission-final")
    def final_clicked(self) -> None:
        self.action_toggle_final()

    def action_toggle_final(self) -> None:
        if self._can_toggle_final():
            self.final_selection_flow()

    @work(group="submission-final")
    async def final_selection_flow(self) -> None:
        submission = self._final_candidate()
        if self._submission_final_busy or submission is None:
            return
        request = self._submission_request()
        if request is None:
            return
        submission_id = request.key[0]
        final = not bool(submission.get("isFinal"))

        def still_selected() -> dict[str, Any] | None:
            if self._submission_request_is_current(request):
                return self._final_candidate(require_highlight=False)
            return None

        self._submission_final_busy = True
        self._render_view_nav()
        try:
            confirmed = await self.push_screen_wait(ConfirmScreen(
                f"{'Set' if final else 'Unset'} submission {submission_id} as final? This changes your final selection."
            ))
            candidate = still_selected()
            if not confirmed or candidate is None or bool(candidate.get("isFinal")) == final:
                return
            await self.session.call(set_submission_final, submission_id, final, retry_auth_redirect=False)
            async with self._entity_render_lock:
                candidate = still_selected()
                if candidate is None:
                    return
                self._stop_submission_reads()
                self._stop_submission_list_refresh()
                update_cached_submission_final(
                    self.task_cache_key, submission_id, final, username=request.task.username
                )
                self.submissions = [
                    {**row, "isFinal": final}
                    if _submission_id(row) == submission_id and submission_owner(row) == request.task.username
                    else row
                    for row in self.submissions
                ]
                self._set_submission_selection({**candidate, "isFinal": final}, save=False)
                await self._render_submissions()
            if still_selected() is not None:
                self.set_status(
                    f"Submission {submission_id} {'set as' if final else 'unset as'} final.",
                    "success",
                )
                self.refresh_submissions()
        except Exception as exc:
            if still_selected() is not None:
                self._network_error("Could not update final submission", exc)
        finally:
            self._submission_final_busy = False
            if self.is_running and self.query("#submission-final"):
                self._render_view_nav()

    @on(ListView.Highlighted, "#submission-list")
    def submission_highlighted(self) -> None:
        if self.is_running and self.query("#submission-filter"):
            self._update_final_button()
            self._refresh_context_bindings()

    @on(ListView.Selected, "#submission-list")
    def submission_selected(self, event: ListView.Selected) -> None:
        if self.active_view == 3 and isinstance(event.item, EntityItem):
            # Mouse selection can arrive before the list's focus event.
            self.active_pane = "right"
            self._open_submission(event.item)

    def _open_submission(self, item: EntityItem) -> None:
        if not self._submission_view_active():
            return
        self._close_entity_filter()
        query = self.query_one("#submission-filter", Input).value
        row = next(
            (
                row for row in self.visible_submissions
                if self._submission_key(row) == item.entity_key and self._submission_matches(row, query)
            ),
            None,
        )
        if row is None:
            return
        current = self.current_submission
        if current is not None and self._submission_key(current) == item.entity_key:
            row = {**row, **current}
        self._set_submission_selection(row)
        self._render_view_nav()
        self.refresh_submission_details()

    def refresh_submissions(self) -> None:
        scope = self._submission_task()
        if scope is None or not self._submission_view_active():
            return
        worker = self._submission_list_worker
        if self._submission_list_request == scope and worker is not None and not worker.is_finished:
            return
        self._stop_submission_list_refresh()
        self._submission_list_request = scope
        self._submission_list_worker = self._fetch_submissions(scope)

    @work(group="submissions")
    async def _fetch_submissions(self, scope: _SubmissionTask) -> None:
        if not self._submission_task_is_current(scope) or not self._submission_view_active():
            return
        self.set_status("Loading submissions…")
        try:
            partial, complete = await asyncio.gather(*(
                self.session.call(
                    load_submissions,
                    scope.org,
                    scope.comp,
                    scope.task_id,
                    author=scope.username,
                    page=None,
                    page_size=DEFAULT_SUBMISSION_PAGE_SIZE,
                    mode=mode,
                )
                for mode in ("partial", "complete")
            ))
            async with self._entity_render_lock:
                if not self._submission_task_is_current(scope) or not self._submission_view_active():
                    return
                self.submissions = [
                    *({**item, "_mode": "partial"} for item in partial[0]),
                    *({**item, "_mode": "complete"} for item in complete[0]),
                ]
                cache_submission_query(
                    self.task_cache_key, self.submissions, username=scope.username, author=scope.username,
                    page=None, page_size=DEFAULT_SUBMISSION_PAGE_SIZE, mode="both",
                    complete=max(partial[1], complete[1]) < MAX_PAGINATION_PAGES,
                )
                self._submissions_stale = False
                await self._render_submissions(received=True)
            if self._submission_task_is_current(scope) and self._submission_view_active():
                self.set_status(f"{self._owned_submission_count} submissions", "success")
        except Exception as exc:
            if self._submission_task_is_current(scope) and self._submission_view_active():
                self._submissions_stale = True
                self._update_submission_title()
                self._network_error("Could not load submissions", exc)

    def refresh_submission_details(self) -> None:
        submission = self.current_submission
        request = self._submission_request()
        if submission is None or request is None or self._entity_filter is not None:
            return
        if submission_pending(submission):
            self._resume_pending_submission_poll_current()
            return
        worker = self._submission_detail_worker
        if self._submission_detail_request == request and worker is not None and not worker.is_finished:
            return
        self._submission_detail_request = request
        self._submission_detail_worker = self._fetch_submission_details(request)

    async def _read_submission(self, request: _SubmissionSelection) -> dict[str, Any]:
        submission_id, mode = request.key
        scope = request.task
        return await self.session.call(
            _load_submission_with_auth, submission_id,
            org=scope.org, comp=scope.comp, task_id=scope.task_id, mode=mode,
        )

    def _accept_submission_feedback(
        self, request: _SubmissionSelection, response: dict[str, Any]
    ) -> bool:
        current = self.current_submission
        if current is None or not self._submission_request_is_current(request):
            return False
        submission_id, mode = request.key
        owner = submission_owner(response)
        if (_submission_id(response) or submission_id) != submission_id or (
            owner and owner != request.task.username
        ):
            raise RuntimeError("Submission feedback did not match the selected record.")
        submission = {
            **current, **response, "id": submission_id, "username": request.task.username, "_mode": mode,
        }
        self._set_submission_selection(submission, unlisted=self._unlisted_submission)
        self._render_view_nav()
        return True

    @work(group="submission-detail")
    async def _fetch_submission_details(self, request: _SubmissionSelection) -> None:
        if not self._submission_request_is_current(request):
            return
        try:
            if self._accept_submission_feedback(request, await self._read_submission(request)):
                self._resume_pending_submission_poll_current()
        except Exception as exc:
            if self._submission_request_is_current(request):
                self._network_error("Could not load submission", exc)

    @work(group="play-status", exclusive=True)
    async def refresh_play_status(self) -> None:
        if not self.current_contest:
            return
        generation = self.contest_generation
        org, comp = contest_ref(self.current_contest)
        try:
            client = self._manager()
            snapshot, log_value = await asyncio.gather(
                asyncio.to_thread(client.competition, org, comp),
                asyncio.to_thread(client.logs, org, comp, tail=80),
            )
            if not self._contest_is_current(generation, org, comp):
                return
            self.play_snapshot = snapshot
            if isinstance(snapshot.get("operation"), dict):
                self.play_operations[(org, comp)] = snapshot["operation"]
            self._render_play_operation()
            status = {
                **snapshot,
                "state": snapshot.get("workspace_state") or "missing",
                "manager_url": f"{client.base_url}/nitro/",
                "jupyter_url": (
                    f"{client.base_url}{snapshot['jupyter_url']}"
                    if snapshot.get("jupyter_url")
                    else None
                ),
                "proxy_url": (
                    f"{client.base_url}{snapshot['proxy_url']}"
                    if snapshot.get("proxy_url")
                    else None
                ),
                "gpu": snapshot.get("gpu") or "manager-selected",
                "images": ", ".join(
                    str(item.get("name"))
                    for item in (snapshot.get("images") or {}).values()
                    if isinstance(item, dict) and item.get("name")
                ),
                "logs": log_value.get("logs") or "",
            }
            self.query_one("#play-content", Static).update(play_details(status))
            self.set_status(f"Play: {status.get('state') or 'unknown'}", "success")
        except Exception as exc:
            if not self._contest_is_current(generation, org, comp):
                return
            self.play_snapshot = {}
            self.query_one("#play-content", Static).update(
                "PLAY MANAGER UNAVAILABLE\n\n"
                f"{exc}\n\nInstall or repair with:\n"
                "naij play manager install --yes\n\n"
                "Stable dashboard: http://localhost:51123/nitro/"
            )
            self.set_status(f"Could not load Play status: {exc}", "error")

    def action_view(self, number: int) -> None:
        if number < 1 or number > 4:
            return
        self._close_entity_filter()
        self.active_view = number
        self.active_pane = "right"
        if number == 1 and self.current_task:
            self._render_task_overview(self.current_task)
        self._show_active_view()
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        edit = self._entity_filter
        if action in {
            "move_entity_filter", "complete_entity_filter", "accept_entity_filter", "cancel_entity_filter",
        }:
            if edit is None or self.focused is not edit.field:
                return False
            if action == "complete_entity_filter":
                return edit.field.cursor_at_end and edit.field.selection.is_empty
            return True
        if edit is not None and action in {
            "open", "refresh", "download", "submit", "toggle_final",
            "play_menu", "cancel_play", "toggle_logs", "view", "search_next",
        }:
            return False
        return super().check_action(action, parameters)

    def action_filter(self) -> None:
        if self._entity_filter is not None:
            return
        if self.active_pane == "right" and self.active_view == 1:
            self.overview_original_scroll = self.query_one("#view-overview", VerticalScroll).scroll_y
            self.query_one("#overview-filter", Input).add_class("-open").focus()
            self._apply_layout(self.size.width, self.size.height)
            return
        if self.active_pane == "right" and self.active_view == 3:
            name = "submission"
        elif self.active_pane == "contests":
            name = "contest"
        else:
            self.active_pane = "tasks"
            name = "task"
        field = self.query_one(f"#{name}-filter", Input)
        view = self.query_one(f"#{name}-list", ListView)
        highlight = self._highlight_key(view)
        self._entity_filter = _EntityFilterEdit(field, view, field.value, highlight, highlight)
        field.add_class("-open")
        self._apply_layout(self.size.width, self.size.height)
        self.set_focus(field)
        self._update_entity_filter_controls()

    def _update_entity_filter_controls(self) -> None:
        editing = self._entity_filter is not None
        self.query_one("#new-submission", Button).disabled = editing
        self.query_one("#play-follow", Button).disabled = editing
        operation = self.play_operations.get(contest_ref(self.current_contest), {}) if self.current_contest else {}
        self.query_one("#play-cancel", Button).disabled = editing or operation.get("status") not in {"queued", "running"}
        self._update_final_button()
        self._refresh_context_bindings()

    def _close_entity_filter(self, *, focus_list: bool = False) -> None:
        edit = self._entity_filter
        if edit is None:
            return
        self._entity_filter = None
        edit.field.remove_class("-open")
        if edit.view.id == "submission-list":
            self._reconcile_submission(self._owned_submissions(), edit.field.value)
            if focus_list:
                self.submission_focus = "list"
                self._resume_pending_submission_poll_current()
        if focus_list:
            self.set_focus(edit.view)
        self._update_entity_filter_controls()

    async def action_move_entity_filter(self, direction: int) -> None:
        edit = self._entity_filter
        if edit is None:
            return
        await self._render_entity_filter(edit.field)
        if direction < 0:
            edit.view.action_cursor_up()
        else:
            edit.view.action_cursor_down()
        edit.highlight = self._highlight_key(edit.view) or edit.highlight

    async def action_complete_entity_filter(self) -> None:
        edit = self._entity_filter
        if edit is None:
            return
        await self._render_entity_filter(edit.field)
        item = edit.view.highlighted_child
        if isinstance(item, EntityItem):
            edit.field.value = item.completion
            edit.field.cursor_position = len(item.completion)

    async def action_accept_entity_filter(self) -> None:
        edit = self._entity_filter
        if edit is not None:
            await self._render_entity_filter(edit.field)
            self._close_entity_filter(focus_list=True)

    async def action_cancel_entity_filter(self) -> None:
        edit = self._entity_filter
        if edit is not None:
            with edit.field.prevent(Input.Changed):
                edit.field.value = edit.original_value
            await self._render_entity_filter(edit.field)
            self._highlight_entity(edit.view, edit.original_highlight)
            self._close_entity_filter(focus_list=True)

    def action_open(self) -> None:
        focused = self.focused
        if isinstance(focused, Input):
            return
        if self.active_pane == "contests":
            view = self.query_one("#contest-list", ListView)
            if view.index is None or view.index >= len(self.visible_contests):
                return
            self.open_contest(self.visible_contests[view.index])
        elif self.active_pane == "tasks":
            view = self.query_one("#task-list", ListView)
            if view.index is None or view.index >= len(self.visible_tasks):
                return
            self.open_task(self.visible_tasks[view.index])
        elif self.active_view == 3:
            item = self.query_one("#submission-list", ListView).highlighted_child
            if isinstance(item, EntityItem):
                self._open_submission(item)
        elif self.active_view == 4:
            self.action_play_menu()

    def action_back(self) -> None:
        field = self.query_one("#overview-filter", Input)
        if self.active_view == 1 and field.has_class("-open"):
            field.remove_class("-open")
            field.value = ""
            self._update_overview_search()
            viewport = self.query_one("#view-overview", VerticalScroll)
            viewport.focus()
            self.call_after_refresh(viewport.scroll_to, y=getattr(self, "overview_original_scroll", 0), animate=False)
            return
        if isinstance(self.focused, Input):
            return
        if self.active_pane == "right":
            self.active_pane = "tasks"
        elif self.active_pane == "tasks":
            self.active_pane = "contests"
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()

    def action_left(self) -> None:
        if isinstance(self.focused, Input):
            return
        if self.active_pane == "right" and self.active_view > 1:
            self.action_view(self.active_view - 1)
            return
        if self.active_pane == "right":
            self.active_pane = "tasks"
        elif self.active_pane == "tasks":
            self.active_pane = "contests"
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()

    def action_right(self) -> None:
        if isinstance(self.focused, Input):
            return
        if self.active_pane == "contests":
            self.active_pane = "tasks"
            self._apply_layout(self.size.width, self.size.height)
            self._focus_active()
        elif self.active_pane == "tasks":
            self.active_pane = "right"
            self._apply_layout(self.size.width, self.size.height)
            self._focus_active()
        elif self.active_view < 4:
            self.action_view(self.active_view + 1)

    def action_down(self) -> None:
        view = self.focused
        if isinstance(view, (ListView, OptionList, SelectionList)):
            view.action_cursor_down()
        elif isinstance(view, VerticalScroll):
            view.scroll_down(immediate=True)

    def action_up(self) -> None:
        view = self.focused
        if isinstance(view, (ListView, OptionList, SelectionList)):
            view.action_cursor_up()
        elif isinstance(view, VerticalScroll):
            view.scroll_up(immediate=True)

    def action_next_pane(self) -> None:
        if isinstance(self.screen, ModalScreen):
            self.screen.focus_next()
            return
        if self.active_pane == "right" and self.active_view == 3:
            self._toggle_submission_focus()
            return
        panes = ("contests", "tasks", "right")
        self.active_pane = panes[(panes.index(self.active_pane) + 1) % len(panes)]
        if (
            self.active_pane == "right"
            and self.active_view == 1
            and self.current_task
        ):
            self._render_task_overview(self.current_task)
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()

    def action_previous_pane(self) -> None:
        if isinstance(self.screen, ModalScreen):
            self.screen.focus_previous()
            return
        if self.active_pane == "right" and self.active_view == 3:
            self._toggle_submission_focus()
            return
        panes = ("contests", "tasks", "right")
        self.active_pane = panes[(panes.index(self.active_pane) - 1) % len(panes)]
        if (
            self.active_pane == "right"
            and self.active_view == 1
            and self.current_task
        ):
            self._render_task_overview(self.current_task)
        self._apply_layout(self.size.width, self.size.height)
        self._focus_active()


    def _focus_submission_list(self) -> None:
        self.submission_focus = "list"
        self.query_one("#submission-list", ListView).focus()

    def _focus_submission_detail(self) -> None:
        self.submission_focus = "detail"
        self.query_one("#submission-detail-scroll", VerticalScroll).focus()

    def _toggle_submission_focus(self) -> None:
        if self.submission_focus == "detail":
            self._focus_submission_list()
        else:
            self._focus_submission_detail()
    def _focus_active(self) -> None:
        self._sync_submission_view()
        self._refresh_context_bindings()
        if self.layout_mode == "too-small":
            return
        if self.active_pane == "contests":
            self.query_one("#contest-list", ListView).focus()
        elif self.active_pane == "tasks":
            self.query_one("#task-list", ListView).focus()
        elif self.active_view == 3:
            if self.submission_focus == "detail" and self.current_submission is not None:
                self._focus_submission_detail()
            else:
                self._focus_submission_list()
        else:
            self.query_one(
                f"#view-{('overview', 'data', 'submissions', 'play')[self.active_view - 1]}"
            ).focus()
        self._mark_focus()

    def _mark_focus(self) -> None:
        if not self.is_mounted:
            return
        self.query_one("#contest-pane").set_class(
            self.active_pane == "contests", "-focused"
        )
        self.query_one("#task-pane").set_class(
            self.active_pane == "tasks", "-focused"
        )
        self.query_one("#right-pane").set_class(
            self.active_pane == "right", "-focused"
        )

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        if event.widget is not self.focused:
            return
        edit = self._entity_filter
        if edit is not None and event.widget is not edit.field:
            self._close_entity_filter()
        ids = {
            widget.id
            for widget in event.widget.ancestors_with_self
            if widget.id is not None
        }
        pane = next(
            (
                name
                for name, pane_id in (
                    ("contests", "contest-pane"),
                    ("tasks", "task-pane"),
                    ("right", "right-pane"),
                )
                if pane_id in ids
            ),
            None,
        )
        if pane is not None:
            self.active_pane = pane
            self._mark_focus()
            if self.is_running:
                self._sync_submission_view()

    def _sync_submission_view(self) -> None:
        if self._submission_view_active():
            self._resume_pending_submission_poll_current()
        else:
            self._stop_submission_reads()
            self._stop_submission_list_refresh()
        self._update_final_button()

    async def action_quit(self) -> None:
        self._stop_submission_reads()
        self._stop_submission_list_refresh()
        await super().action_quit()

    def action_refresh(self) -> None:
        if not self.session.state:
            self.require_login("Sign in to refresh.")
        elif self.active_pane == "contests":
            self.refresh_contests()
        elif self.active_pane == "tasks":
            self.refresh_tasks()
        elif self.active_view == 3:
            self.refresh_submissions()
            self.refresh_submission_details()
        elif self.active_view == 4:
            self.refresh_play_status()
        elif self.current_task:
            self.refresh_task()
            if self.active_view == 2:
                self.refresh_categories()

    def context_actions(self) -> list[str]:
        if self._entity_filter is not None:
            return ["accept_entity_filter", "complete_entity_filter", "cancel_entity_filter", "quit"]
        if self.active_pane in {"contests", "tasks"}:
            return ["filter", "open", "refresh", "help", "quit"]
        if self.active_view == 1:
            return ["filter", "download", "refresh", "help", "quit"] if self.current_task else ["help", "quit"]
        if self.active_view == 2:
            return ["download", "refresh", "help", "quit"] if self.current_task else ["help", "quit"]
        if self.active_view == 3:
            return (["toggle_final"] if self._can_toggle_final() else []) + ["submit", "filter", "help", "quit"]
        operation = self.play_operations.get(contest_ref(self.current_contest), {}) if self.current_contest else {}
        return (["cancel_play"] if operation.get("status") in {"queued", "running"} else ["refresh"]) + ["toggle_logs", "play_menu", "help", "quit"]

    def _refresh_context_bindings(self) -> None:
        if not self.is_running or not self.screen_stack:
            return
        visible = set(self.context_actions())
        primary_keys = {binding.key for binding in self.BINDINGS if binding.action in visible and binding.key != "ctrl+d"}
        # Only presentation changes: hidden bindings still work in other panes.
        for key, bindings in self._bindings.key_to_bindings.items():
            self._bindings.key_to_bindings[key] = [replace(binding, show=binding.action in visible and key in primary_keys) for binding in bindings]
        self.refresh_bindings()

    def action_help(self) -> None:
        if self.active_pane == "contests":
            context = "Contests: / filters contests; Enter opens the highlighted competition."
        elif self.active_pane == "tasks":
            context = "Tasks: / filters tasks; Enter opens the highlighted task."
        else:
            context = (
                "Overview: / searches locally; F3/Shift+F3 move matches; Esc restores the statement.",
                "Data: d opens downloads; Space selects categories in the form.",
                "Submissions: / filters rows; Tab toggles list/detail; j/k scroll feedback; f toggles final selection with confirmation.",
                "Play: p actions; c cancels the displayed active operation; g follows/pauses logs; r refreshes status.",
            )[self.active_view - 1]
        hints = [f"{binding.key}: {binding.description}" for binding in self.BINDINGS if binding.action in self.context_actions() and binding.key != "ctrl+d"]
        self.push_screen(HelpScreen(context + "\n" + " · ".join(hints)))

    def action_download(self) -> None:
        if not self.current_task:
            self.set_status("Select a task before downloading.", "error")
        elif not self.session.state:
            self.require_login("Sign in before downloading.")
        elif not self.categories:
            self.set_status("No downloadable categories are available.", "error")
        else:
            self.download_flow()

    @work(group="download-flow", exclusive=True)
    async def download_flow(self) -> None:
        request = await self.push_screen_wait(DownloadScreen(self.categories))
        if request:
            await self.perform_download(request)

    async def perform_download(
        self, request: DownloadRequest, *, force: bool = False
    ) -> None:
        if not self.current_contest or not self.current_task:
            return
        if request.output_path and os.path.exists(request.output_path) and not force:
            force = await self.push_screen_wait(
                ConfirmScreen(f"Overwrite {request.output_path}?")
            )
            if not force:
                return
        org, comp = contest_ref(self.current_contest)
        task_id = str(self.current_task.get("id"))
        self.set_status("Downloading task data…")
        while True:
            try:
                results = await self.session.call(
                    download_task_data,
                    org,
                    comp,
                    task_id,
                    categories=request.categories,
                    output_dir=request.output_dir,
                    output_path=request.output_path,
                    force=force,
                    show_progress=False,
                )
                self._show_download_results(results)
                return
            except RuntimeError as exc:
                if "Refusing to overwrite" in str(exc) and not force:
                    force = await self.push_screen_wait(
                        ConfirmScreen(f"{exc}\nOverwrite existing files?")
                    )
                    if force:
                        continue
                    return
                self._network_error("Download failed", exc)
                return
            except Exception as exc:
                self._network_error("Download failed", exc)
                return

    def _show_download_results(self, results: list[dict[str, Any]]) -> None:
        warnings = sum(bool(item.get("warning")) for item in results)
        saved = sum(bool(item.get("path")) for item in results)
        if not warnings:
            self.set_status(f"Downloaded {saved} item(s).", "success")
            return

        message = f"Downloaded {saved} item(s) · {warnings} warning(s)."
        self.set_status(message, "warning")
        sections = []
        for item in results:
            lines = [task_file_label(item["category"])]
            path = item.get("path")
            warning = item.get("warning")
            if warning and path and str(path).lower().endswith(".zip") and not item.get("extracted"):
                lines.extend((f"Archive retained: {path}", "Extraction skipped."))
            elif path:
                label = "Extracted to" if item.get("extracted") else "Saved to"
                lines.append(f"{label}: {path}")
            if warning:
                lines.append(f"Warning: {warning}")
            sections.append("\n".join(lines))
        self.push_screen(TextReportScreen("Download results", message, "\n\n".join(sections)))

    def action_submit(self) -> None:
        if self._entity_filter is not None:
            return
        if not self.current_task:
            self.set_status("Select a task before submitting.", "error")
        elif not self.session.state:
            self.require_login("Sign in before submitting.")
        else:
            self.submit_flow()

    @work(group="submit-flow", exclusive=True)
    async def submit_flow(self) -> None:
        scope = self._submission_task()
        if scope is None:
            return
        proxy = runtime().submission_proxy
        if not proxy and self.current_task.get("hasPreJudgingScript") is True:
            self.set_status(
                "This task requires Contestant Cloud pre-judging. Submit from the competition "
                "notebook, or configure the Contestant Cloud submission proxy.",
                "error",
            )
            return
        request = None
        notice = ""
        invalid_field = "output"
        while self._submission_task_is_current(scope):
            request = await self.push_screen_wait(SubmitScreen(
                source_required=proxy, draft=request, notice=notice, invalid_field=invalid_field,
            ))
            if not request or not self._submission_task_is_current(scope):
                return
            self.set_status("Uploading submission…")
            try:
                result = await self.session.call(
                    create_submission,
                    scope.org,
                    scope.comp,
                    scope.task_id,
                    request.output_path,
                    request.source_path,
                    request.note,
                    expand_legacy_paths=proxy,
                    retry_auth_redirect=False,
                )
            except (CloudSessionRequired, SubmissionPathError) as exc:
                notice = f"[!] {exc}"
                invalid_field = exc.field if isinstance(exc, SubmissionPathError) else "output"
                self.set_status("Review the submission form before retrying.", "error")
            except Exception as exc:
                if self._submission_task_is_current(scope):
                    self._network_error("Submission failed", exc)
                    if isinstance(exc, ProxySubmissionError):
                        message = str(exc)
                        if exc.output or "\n" in message or len(message) > self.size.width - 20:
                            self.push_screen(TextReportScreen("Submission refused", message, exc.output))
                return
            else:
                break
        else:
            return

        try:
            submission_id = _submission_id(result)
            if not submission_id:
                raise RuntimeError("Submission response did not contain an ID")
            if not self._submission_task_is_current(scope):
                self.set_status(
                    f"Submission {submission_id} queued for {scope.org}/{scope.comp} task "
                    f"{scope.task_id}; selection changed, so polling was not started.",
                    "success",
                )
                return
            self._close_entity_filter()
            field = self.query_one("#submission-filter", Input)
            with field.prevent(Input.Changed):
                field.value = ""
            self._set_submission_selection(
                {"id": submission_id, "username": scope.username, "state": "pending", "_mode": "partial"},
                unlisted=True,
            )
            self.active_view = 3
            self.active_pane = "right"
            self._show_active_view()
            self._apply_layout(self.size.width, self.size.height)
            self._focus_active()
            message = result.get("message", "") if proxy else ""
            self.set_status(f"Submission {submission_id} queued." + (f" {message}" if message else ""), "success")
            if proxy:
                script_output = result.get("prejudgingScriptOutput", "")
                if script_output or "\n" in message or len(message) > self.size.width - 30:
                    self.push_screen(TextReportScreen("Submission receipt", message, script_output))
        except Exception as exc:
            if self._submission_task_is_current(scope):
                self._network_error("Submission failed", exc)

    @work(group="submission-poll")
    async def poll_submission(self, request: _SubmissionSelection) -> None:
        submission_id = request.key[0]
        try:
            while self._submission_request_is_current(request):
                current = self.current_submission
                if current is None or not submission_pending(current):
                    return
                if not self._accept_submission_feedback(request, await self._read_submission(request)):
                    return
                submission = self.current_submission
                if submission is None or not submission_pending(submission):
                    self.set_status(f"Submission {submission_id} finished.", "success")
                    self.refresh_submissions()
                    return
                self.set_status(f"Submission {submission_id}: {submission['state']}")
                await asyncio.sleep(SUBMISSION_POLL_INTERVAL)
        except Exception as exc:
            if self._submission_request_is_current(request):
                self._network_error("Could not poll submission", exc)

    def _stop_submission_poll(self) -> None:
        if self._submission_poller is not None:
            self._submission_poller.cancel()
            self._submission_poller = None
        self._submission_poll_key = None

    def _resume_pending_submission_poll_current(self) -> None:
        submission = self.current_submission
        request = self._submission_request()
        if submission is None or request is None or not submission_pending(submission):
            self._stop_submission_poll()
            return
        worker = self._submission_poller
        if self._submission_poll_key == request and worker is not None and not worker.is_finished:
            return
        if self._entity_filter is None:
            self._stop_submission_poll()
            self._submission_poll_key = request
            self._submission_poller = self.poll_submission(request)

    def action_play_menu(self) -> None:
        if not self.current_contest:
            self.set_status("Select a contest before using Play.", "error")
        else:
            self.play_menu_flow()

    @work(group="play-menu", exclusive=True)
    async def play_menu_flow(self) -> None:
        action = await self.push_screen_wait(
            PlayMenu(
                str(self.play_snapshot.get("workspace_state") or "missing"),
                str(self.play_snapshot.get("image_state") or "missing"),
            )
        )
        if not action:
            return
        if action in {"delete-container", "delete-image"}:
            org, comp = contest_ref(self.current_contest or {})
            message = (
                f"Remove containers and network for {org}/{comp}?\n"
                "Workspace data will be preserved."
                if action == "delete-container"
                else f"Delete cached competition images for {org}/{comp}?\n"
                "Workspace data will be preserved; images must be pulled again."
            )
            confirmed = await self.push_screen_wait(
                ConfirmScreen(message)
            )
            if not confirmed:
                return
        await self.perform_play_action(action)

    def _render_play_operation(self) -> None:
        reference = contest_ref(self.current_contest) if self.current_contest else None
        operation = self.play_operations.get(reference, {})
        cancellable = operation.get("status") in {"queued", "running"}
        self.query_one("#play-cancel", Button).disabled = self._entity_filter is not None or not cancellable
        if not operation:
            self.query_one("#play-operation", Static).update("")
            return
        elapsed = max(0, time.time() - float(operation.get("created_at") or time.time()))
        error = operation.get("error") or {}
        text = (f"Operation {operation.get('id')} · {operation.get('action')} · {operation.get('status')}\n"
                f"Stage: {operation.get('stage') or '?'} · {int(elapsed)}s\n{operation.get('message') or ''}")
        if error:
            text += "\n" + str(error.get("message") or error) + "\n" + "\n".join(error.get("logs") or [])
        self.query_one("#play-operation", Static).update(text)
        self._refresh_context_bindings()

    @on(Button.Pressed, "#play-cancel")
    def cancel_play_clicked(self) -> None:
        self.action_cancel_play()

    def action_cancel_play(self) -> None:
        if self._entity_filter is None and self.active_view == 4 and self.current_contest:
            reference = contest_ref(self.current_contest)
            operation = self.play_operations.get(reference, {})
            if operation.get("status") in {"queued", "running"}:
                self.cancel_play_operation(reference, str(operation["id"]))

    @work(group="play-cancel", exclusive=True)
    async def cancel_play_operation(self, reference: tuple[str, str], operation_id: str) -> None:
        try:
            operation = await asyncio.to_thread(self._manager().cancel, operation_id)
            self.play_operations[reference] = operation
            if self.current_contest and contest_ref(self.current_contest) == reference:
                self._render_play_operation()
                self.set_status(f"Operation {operation_id}: {operation.get('status')}")
        except Exception as exc:
            if self.current_contest and contest_ref(self.current_contest) == reference:
                self.set_status(f"Could not cancel operation: {exc}", "error")

    def _pause_logs(self) -> None:
        self.log_generation += 1
        self.logs_following = False
        self.workers.cancel_group(self, "play-log-follow")
        self.query_one("#play-follow", Button).label = "Follow logs"

    @on(Button.Pressed, "#play-follow")
    def follow_logs_clicked(self) -> None:
        self.action_toggle_logs()

    def action_toggle_logs(self) -> None:
        if self._entity_filter is not None or self.active_view != 4 or not self.current_contest:
            return
        if self.logs_following:
            self._pause_logs()
            self.set_status("Logs paused · g resumes")
        else:
            reference = contest_ref(self.current_contest)
            if self.log_reference != reference:
                self.log_lines.clear()
                self.log_reference = reference
            self.logs_following = True
            self.log_generation += 1
            self.query_one("#play-follow", Button).label = "Pause logs"
            self.query_one("#play-log-scroll", VerticalScroll).add_class("-open")
            self.follow_play_logs(reference, self.log_generation)

    @work(group="play-log-follow", exclusive=True)
    async def follow_play_logs(self, reference: tuple[str, str], generation: int) -> None:
        replay = list(self.log_lines)[-200:]
        replay_index = 0
        try:
            async for line in self._manager().async_follow_logs(*reference):
                if not self.current_contest or contest_ref(self.current_contest) != reference or self.active_view != 4:
                    return
                if replay_index < len(replay) and line == replay[replay_index]:
                    replay_index += 1
                    continue
                replay_index = len(replay)
                viewport = self.query_one("#play-log-scroll", VerticalScroll)
                bottom = viewport.scroll_y >= viewport.max_scroll_y - 1
                self.log_lines.append(line[:8192])
                self.query_one("#play-live-logs", Static).update("\n".join(self.log_lines))
                if bottom:
                    self.call_after_refresh(viewport.scroll_end, animate=False)
            if generation == self.log_generation:
                self.set_status("Log stream ended · g retries", "error")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if generation == self.log_generation:
                self.set_status(f"Log stream disconnected: {exc} · g retries", "error")
        finally:
            if generation == self.log_generation and self.is_mounted:
                self.logs_following = False
                self.query_one("#play-follow", Button).label = "Follow logs"

    async def perform_play_action(self, action: str) -> None:
        if not self.current_contest:
            return
        org, comp = contest_ref(self.current_contest)
        self.active_view = 4
        self.active_pane = "right"
        self._show_active_view()
        self.set_status(f"Play {action}…")
        reference = (org, comp)
        accepted_id = None
        def selected() -> bool:
            return bool(self.current_contest and contest_ref(self.current_contest) == reference)
        try:
            client = self._manager()
            if action == "logs":
                logs_value = await asyncio.to_thread(client.logs, org, comp, tail=200)
                logs = str(logs_value.get("logs") or "")
                content = Text("RECENT LOGS\n\n", style="bold")
                content.append(logs or "No recent logs.")
                content.append("\n\np actions · r refresh", style="dim")
                self.query_one("#play-content", Static).update(content)
                self.set_status("Play logs loaded.", "success")
                return
            elif action == "open":
                open_info = await asyncio.to_thread(client.open_info, org, comp)
                url = open_info.get("jupyter_url")
                if not await asyncio.to_thread(webbrowser.open, str(url)):
                    raise RuntimeError(f"Open {url} manually")
                self.set_status("Jupyter opened.", "success")
                return
            elif action == "dashboard":
                url = f"{client.base_url}/nitro/"
                if not await asyncio.to_thread(webbrowser.open, url):
                    raise RuntimeError(f"Open {url} manually")
                self.set_status("Play dashboard opened.", "success")
                return
            else:
                accepted = await asyncio.to_thread(
                    client.action,
                    org,
                    comp,
                    action,
                    pull="missing" if action in {"play", "recreate"} else None,
                    wait_timeout=120 if action in {"play", "recreate"} else None,
                )
                accepted_id = str(accepted["operation_id"])
                operation = accepted.get("operation") or {"id": accepted_id, "action": action, "status": "queued", "stage": "queued", "created_at": time.time()}
                self.play_operations[reference] = operation
                if selected():
                    self._render_play_operation()
                def progress(event: dict) -> None:
                    if self.play_operations.get(reference, {}).get("id") != accepted_id:
                        return
                    self.play_operations[reference].update(status="running", stage=event.get("stage"), message=event.get("message"))
                    if selected():
                        self._render_play_operation()
                result = await _wait_for_play_operation(
                    client, accepted_id,
                    timeout=None if action in {"pull", "play", "recreate"} else 600,
                    progress=progress,
                )
                self.play_operations[reference] = {**operation, **result, "status": result.get("status") or "complete"}
            if selected():
                self._render_play_operation()
                self.set_status(f"Play {action} completed.", "success")
                self.refresh_play_status()
        except Exception as exc:
            if accepted_id:
                # Read the terminal record: cancellation can race completion.
                try:
                    self.play_operations[reference] = await asyncio.to_thread(client.operation, accepted_id)
                except Exception:
                    self.play_operations[reference].update(status="failed", message=str(exc))
            if selected():
                self._render_play_operation()
                self.set_status(f"Play {action} failed: {exc}", "error")


def run_tui() -> int:
    try:
        _migrate_manager_if_needed()
    except Exception as exc:
        print(f"Play manager migration failed: {exc}")
        return 1
    result = NitroTUI().run(mouse=True)
    return int(result or 0)
