"""Nonblocking, bounded local path suggestions for TUI inputs."""
from __future__ import annotations

from functools import partial
from heapq import nsmallest
import os

from textual import work
from textual.binding import Binding
from textual.containers import VerticalGroup, VerticalScroll
from textual.timer import Timer
from textual.widgets import Input, OptionList, Static
from textual.worker import Worker, WorkerState, get_current_worker

from .completion import iter_path_matches


def expand_path(value: str) -> str:
    return os.path.normpath(os.path.expanduser(value))


def _path_prompt(path: str, *, active: bool) -> str:
    trimmed = path.rstrip(os.path.sep + (os.path.altsep or ""))
    name = os.path.basename(trimmed) + path[len(trimmed):]
    return ("> " if active else "  ") + (name if name.isprintable() else repr(name))


class PathFormScroll(VerticalScroll, can_focus=False):
    """Scroll the form without taking focus from a field on a suggestion click."""


class _PathOptions(OptionList, can_focus=False):
    def __init__(self, field: PathInput) -> None:
        super().__init__(
            id=f"{field.id}-suggestions" if field.id else None,
            classes="path-suggestions",
            markup=False,
            compact=True,
        )
        self.field = field

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        index = event.option_index
        if index < self.option_count and self.get_option_at_index(index) is event.option:
            self.field._accept_path(index)


class PathInput(Input):
    """Choose local paths without changing input until an explicit acceptance."""

    BINDINGS = [
        Binding("ctrl+space", "request_paths", "List matching paths", show=False),
        Binding("up", "move_match(-1)", "Previous path", show=False),
        Binding("down", "move_match(1)", "Next path", show=False),
        Binding("right", "accept_path", "Accept path", show=False),
        Binding("right", "cursor_right", "Move cursor right", show=False),
        Binding("escape", "hide_paths", "Hide matching paths", show=False),
    ]

    def __init__(self, *args, directories_only: bool = False, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._directories_only = directories_only
        self._generation = 0
        self._timer: Timer | None = None
        self._worker: Worker[tuple[list[str], int]] | None = None
        self._paths: list[str] = []
        self._choices = _PathOptions(self)
        self._count = Static("", classes="path-suggestion-count", markup=False)
        self._choices.display = self._count.display = False

    def with_suggestions(self) -> VerticalGroup:
        return VerticalGroup(self, self._choices, self._count)

    def _cancel_scan(self) -> None:
        self._generation += 1
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None

    def action_hide_paths(self) -> None:
        self._cancel_scan()
        if self._paths:
            self._choices.display = self._count.display = False
            self._choices.clear_options()
            self._paths.clear()
            self.refresh_bindings()
        self._suggestion = ""

    def on_blur(self) -> None:
        self.action_hide_paths()

    def on_unmount(self) -> None:
        self._cancel_scan()

    def watch_selection(self) -> None:
        if self.is_mounted and self._paths:
            self.refresh_bindings()

    def watch_value(self, value: str) -> None:
        if not self.is_mounted:
            return
        self.action_hide_paths()
        if self.has_focus and value and not value.isspace():
            # Input edits set the cursor just after setting the value.
            self.call_next(self._debounce, self._generation, value)

    def _debounce(self, generation: int, value: str) -> None:
        if generation == self._generation and self.has_focus and self.cursor_at_end:
            self._timer = self.set_timer(
                0.12, partial(self._start_scan, generation, value)
            )

    def _start_scan(self, generation: int, value: str, *, explicit: bool = False) -> None:
        if generation != self._generation:
            return
        self._timer = None
        if self.has_focus and self.screen.is_active and (explicit or self.cursor_at_end):
            self._worker = self._scan_paths(value)

    @work(thread=True)
    def _scan_paths(self, value: str) -> tuple[list[str], int]:
        count = 0

        def matches():
            nonlocal count
            for path in iter_path_matches(
                value,
                directories_only=self._directories_only,
                cancelled=get_current_worker().cancelled_event.is_set,
            ):
                count += 1
                yield path

        return nsmallest(20, matches(), key=lambda path: (path.casefold(), path)), count

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.worker is not self._worker or event.state is not WorkerState.SUCCESS:
            return
        self._worker = None
        if not self.has_focus or not self.screen.is_active:
            return
        paths, count = event.worker.result
        if not paths:
            return
        self._paths = paths
        self._choices.set_options(
            _path_prompt(path, active=index == 0) for index, path in enumerate(paths)
        )
        self._choices.highlighted = 0
        shown = str(count) if len(paths) == count else f"{len(paths)} of {count}"
        self._count.update(f"{shown} {'match' if count == 1 else 'matches'}")
        self._choices.display = self._count.display = True
        self._preview_path(paths[0])
        self.refresh_bindings()
        self.call_after_refresh(self._reveal_paths)

    def _reveal_paths(self) -> None:
        if self.has_focus and self._paths and isinstance(self.parent, VerticalGroup):
            self.parent.scroll_visible(animate=False, immediate=True)
            self._choices.scroll_to_highlight()

    def _preview_path(self, path: str) -> None:
        self._suggestion = path if path.startswith(self.value) and path.isprintable() else ""

    def action_request_paths(self) -> None:
        self.action_hide_paths()
        self._start_scan(self._generation, self.value, explicit=True)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("hide_paths", "move_match"):
            return bool(self._paths)
        if action == "accept_path":
            return self._choices.highlighted is not None and self.cursor_at_end
        return super().check_action(action, parameters)

    def action_move_match(self, direction: int) -> None:
        previous = self._choices.highlighted
        if previous is None:
            return
        index = max(0, min(previous + direction, len(self._paths) - 1))
        if index != previous:
            self._choices.replace_option_prompt_at_index(
                previous, _path_prompt(self._paths[previous], active=False)
            )
            self._choices.replace_option_prompt_at_index(
                index, _path_prompt(self._paths[index], active=True)
            )
            self._choices.highlighted = index
            self._preview_path(self._paths[index])
        self._reveal_paths()

    def _accept_path(self, index: int) -> None:
        if self.has_focus and self.screen.is_active:
            path = self._paths[index]
            self.value = path
            self.cursor_position = len(path)
            self.action_hide_paths()

    def action_accept_path(self) -> None:
        index = self._choices.highlighted
        if index is not None:
            self._accept_path(index)
