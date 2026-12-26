"""Qt-free studio controller: document state, history, gestures, dirty state."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..core.errors import AssError
from ..library.library import AssetLibrary
from ..production import Production
from .commands import CommandError
from .session import ExternalChangeError, SessionError, StudioSession

MAX_HISTORY = 100


@dataclass(frozen=True)
class HistoryEntry:
    label: str
    before: Production
    after: Production


@dataclass
class ActiveGesture:
    key: str
    label: str
    before: Production
    last: Production


def _content_key(production: Production) -> dict[str, Any]:
    """Dirty-state content comparison ignores save-touched updated_at metadata."""
    data = production.to_dict()
    data.pop("updated_at", None)
    return data


class StudioController:
    """Single source of truth for the open production, history and selection.

    Qt-free; UI widgets call commands through :meth:`apply` or coalesced
    gesture methods and subscribe with :meth:`add_listener`.
    """

    def __init__(
        self,
        *,
        session: StudioSession | None = None,
        library: AssetLibrary | Path | str | None = None,
    ) -> None:
        self._session = session if session is not None else StudioSession()
        self._library: AssetLibrary | None = None
        if library is not None:
            self._library = library if isinstance(library, AssetLibrary) else AssetLibrary(Path(library))
        self._production: Production | None = None
        self._history: list[HistoryEntry] = []
        self._index = 0
        self._saved_production: Production | None = None
        self._path: Path | None = None
        self._fingerprint: str | None = None
        self._listeners: list[Callable[[], None]] = []
        self._selected_clip_id: str | None = None
        self._selected_track_id: str | None = None
        self._gesture: ActiveGesture | None = None
        self._resolved: Any = None

    # ------------------------------------------------------------------ state
    @property
    def session(self) -> StudioSession:
        return self._session

    @property
    def production(self) -> Production | None:
        return self._production

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def fingerprint(self) -> str | None:
        return self._fingerprint

    @property
    def library(self) -> AssetLibrary | None:
        return self._library

    @property
    def is_dirty(self) -> bool:
        if self._production is None:
            return False
        if self._saved_production is None:
            return True
        return _content_key(self._production) != _content_key(self._saved_production)

    @property
    def selected_clip_id(self) -> str | None:
        return self._selected_clip_id

    @property
    def selected_track_id(self) -> str | None:
        return self._selected_track_id

    @property
    def history_length(self) -> int:
        return len(self._history)

    @property
    def history_index(self) -> int:
        return self._index

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._index < len(self._history)

    @property
    def undo_label(self) -> str | None:
        return self._history[self._index - 1].label if self.can_undo else None

    @property
    def redo_label(self) -> str | None:
        return self._history[self._index].label if self.can_redo else None

    @property
    def gesture_active(self) -> bool:
        return self._gesture is not None

    @property
    def resolved(self) -> Any:
        """Most recent resolution result for the current production, if any."""
        return self._resolved

    def set_resolved(self, resolved: Any) -> None:
        """Attach the latest read-only resolution result (not part of history)."""
        self._resolved = resolved
        self._notify()

    # --------------------------------------------------------------- listeners
    def add_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self) -> None:
        for callback in tuple(self._listeners):
            callback()

    # ----------------------------------------------------------------- library
    def set_library(self, library: AssetLibrary | Path | str | None) -> None:
        if library is None:
            self._library = None
        elif isinstance(library, AssetLibrary):
            self._library = library
        else:
            self._library = AssetLibrary(Path(library))
        self._notify()

    # --------------------------------------------------------------- lifecycle
    def _require_production(self) -> Production:
        if self._production is None:
            raise CommandError("No production is open.")
        return self._production

    def _install(
        self,
        production: Production,
        *,
        saved: bool,
        path: Path | None,
        fingerprint: str | None,
    ) -> None:
        self._production = production
        self._history = []
        self._index = 0
        self._saved_production = production if saved else None
        self._path = path
        self._fingerprint = fingerprint
        self._gesture = None
        self._selected_clip_id = None
        self._selected_track_id = None
        self._resolved = None

    def new_blank(
        self,
        *,
        title: str = "Untitled Production",
        duration_frames: int | None = None,
        now: str | None = None,
    ) -> Production:
        kwargs: dict[str, Any] = {"title": title, "now": now}
        if duration_frames is not None:
            kwargs["duration_frames"] = duration_frames
        production = self._session.new_blank(**kwargs)
        self._install(production, saved=False, path=None, fingerprint=None)
        self._notify()
        return production

    def new_from_template(
        self,
        template_id: str,
        *,
        title: str | None = None,
        now: str | None = None,
    ) -> Production:
        """Create a fresh document. There is deliberately no apply-template API."""
        production = self._session.new_from_template(template_id, title=title, now=now)
        self._install(production, saved=False, path=None, fingerprint=None)
        self._notify()
        return production

    def open_project(self, path: Path | str) -> Production:
        loaded = self._session.open(path)
        self._install(
            loaded.production,
            saved=True,
            path=loaded.path,
            fingerprint=loaded.fingerprint,
        )
        self._notify()
        return loaded.production

    def reload_from_disk(self) -> Production:
        if self._path is None:
            raise CommandError("The production has not been saved to disk yet.")
        return self.open_project(self._path)

    def save_project(
        self,
        path: Path | str | None = None,
        *,
        overwrite: bool = False,
        now: str | None = None,
    ) -> Production:
        production = self._require_production()
        if self.gesture_active:
            self.finish_gesture()
        destination = Path(path) if path is not None else self._path
        if destination is None:
            raise CommandError("No destination path was supplied for the first save.")
        same_path = self._path is not None and destination == self._path
        expected = self._fingerprint if same_path else None
        saved = self._session.save(
            production,
            destination,
            expected_fingerprint=expected,
            overwrite=overwrite,
            now=now,
        )
        self._production = saved.production
        self._saved_production = saved.production
        self._path = saved.path
        self._fingerprint = saved.fingerprint
        self._notify()
        return saved.production

    def has_external_change(self) -> bool:
        if self._path is None or self._fingerprint is None:
            return False
        return self._session.has_external_change(self._path, self._fingerprint)

    # ---------------------------------------------------------------- history
    def _apply_state(self, production: Production) -> None:
        if not isinstance(production, Production):
            raise CommandError("A command must return a Production value.")
        self._production = production
        self._resolved = None
        if self._selected_clip_id is not None and production.find_clip(self._selected_clip_id) is None:
            self._selected_clip_id = None
        if self._selected_track_id is not None and production.find_track(self._selected_track_id) is None:
            self._selected_track_id = None
        if self._selected_clip_id is not None and self._selected_track_id is None:
            found = production.find_clip(self._selected_clip_id)
            self._selected_track_id = None if found is None else found[0].track_id

    def _append_history(self, label: str, before: Production, after: Production) -> None:
        self._history = self._history[: self._index]
        if len(self._history) >= MAX_HISTORY:
            self._history = self._history[len(self._history) - (MAX_HISTORY - 1) :]
        self._history.append(HistoryEntry(label=label, before=before, after=after))
        self._index = len(self._history)

    def apply(self, label: str, command: Callable[..., Production], *args: Any, **kwargs: Any) -> Production:
        """Run one validated command as one undoable history entry."""
        current = self._require_production()
        if self.gesture_active:
            self.finish_gesture()
            current = self._require_production()
        new_production = command(current, *args, **kwargs)
        if not isinstance(new_production, Production):
            raise CommandError("A command must return a Production value.")
        if new_production != current:
            self._append_history(label, current, new_production)
            self._apply_state(new_production)
            self._notify()
        return new_production

    # --------------------------------------------------------------- gestures
    def update_gesture(
        self,
        key: str,
        label: str,
        command: Callable[..., Production],
        *args: Any,
        **kwargs: Any,
    ) -> Production:
        """Apply a live gesture preview without committing a history entry yet."""
        current = self._require_production()
        if self._gesture is None:
            self._gesture = ActiveGesture(key=key, label=label, before=current, last=current)
        elif self._gesture.key != key:
            raise CommandError("Another interaction gesture is already in progress.")
        new_production = command(current, *args, **kwargs)
        if not isinstance(new_production, Production):
            raise CommandError("A command must return a Production value.")
        self._gesture.last = new_production
        if new_production != current:
            self._apply_state(new_production)
            self._notify()
        return new_production

    def finish_gesture(self) -> bool:
        """Commit the active gesture as one history entry; returns True if changed."""
        gesture = self._gesture
        if gesture is None:
            return False
        self._gesture = None
        if gesture.last != gesture.before:
            self._append_history(gesture.label, gesture.before, gesture.last)
            self._notify()
            return True
        self._notify()
        return False

    def cancel_gesture(self) -> bool:
        """Restore the pre-gesture state with no history entry."""
        gesture = self._gesture
        if gesture is None:
            return False
        self._gesture = None
        if self._production != gesture.before:
            self._apply_state(gesture.before)
            self._notify()
            return True
        return False

    def undo(self) -> Production:
        if self.gesture_active:
            self.finish_gesture()
        current = self._require_production()
        if not self.can_undo:
            return current
        entry = self._history[self._index - 1]
        self._index -= 1
        self._apply_state(entry.before)
        self._notify()
        return self._production

    def redo(self) -> Production:
        if self.gesture_active:
            self.finish_gesture()
        current = self._require_production()
        if not self.can_redo:
            return current
        entry = self._history[self._index]
        self._index += 1
        self._apply_state(entry.after)
        self._notify()
        return self._production

    # -------------------------------------------------------------- selection
    def select_clip(self, clip_id: str | None) -> None:
        if clip_id is None:
            if self._selected_clip_id is not None:
                self._selected_clip_id = None
                self._notify()
            return
        production = self._require_production()
        found = production.find_clip(clip_id)
        if found is None:
            raise CommandError(f"Unknown clip_id '{clip_id}'.")
        track, _ = found
        selected_track = track.track_id
        if self._selected_clip_id == clip_id and self._selected_track_id == selected_track:
            return
        self._selected_clip_id = clip_id
        self._selected_track_id = selected_track
        self._notify()

    def select_track(self, track_id: str | None) -> None:
        if track_id is None:
            if self._selected_track_id is not None or self._selected_clip_id is not None:
                self._selected_track_id = None
                self._selected_clip_id = None
                self._notify()
            return
        production = self._require_production()
        if production.find_track(track_id) is None:
            raise CommandError(f"Unknown track_id '{track_id}'.")
        if self._selected_clip_id is None and self._selected_track_id == track_id:
            return
        self._selected_clip_id = None
        self._selected_track_id = track_id
        self._notify()

    def clear_selection(self) -> None:
        if self._selected_clip_id is not None or self._selected_track_id is not None:
            self._selected_clip_id = None
            self._selected_track_id = None
            self._notify()


__all__ = [
    "MAX_HISTORY",
    "HistoryEntry",
    "StudioController",
    "ExternalChangeError",
    "SessionError",
    "AssError",
]
