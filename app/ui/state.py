"""QSettings-backed UI state only (never production/library facts)."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSettings

_MAX_RECENT = 8


class UiState:
    """Persist window/panel/recent-folder preferences outside production.json."""

    def __init__(self, settings: QSettings | None = None) -> None:
        self.settings = settings if settings is not None else QSettings()

    # Library folder and last-used directories are UI preferences only.
    @property
    def library_root(self) -> str | None:
        value = self.settings.value("library/root", "")
        return str(value) if value else None

    def set_library_root(self, path: str | None) -> None:
        self.settings.setValue("library/root", path or "")
        self.settings.sync()

    @property
    def last_project_dir(self) -> str | None:
        value = self.settings.value("paths/project_dir", "")
        return str(value) if value else None

    def set_last_project_dir(self, path: str | None) -> None:
        self.settings.setValue("paths/project_dir", path or "")

    @property
    def last_import_dir(self) -> str | None:
        value = self.settings.value("paths/import_dir", "")
        return str(value) if value else None

    def set_last_import_dir(self, path: str | None) -> None:
        self.settings.setValue("paths/import_dir", path or "")

    def recent_projects(self) -> list[str]:
        value = self.settings.value("recent/projects", [])
        if isinstance(value, str):
            return [value] if value else []
        if value is None:
            return []
        return [str(item) for item in value if item]

    def add_recent_project(self, path: str) -> None:
        existing = [item for item in self.recent_projects() if item != path]
        existing.insert(0, path)
        self.settings.setValue("recent/projects", existing[:_MAX_RECENT])
        self.settings.sync()

    def geometry(self) -> QByteArray | None:
        value = self.settings.value("window/geometry")
        return value if isinstance(value, QByteArray) else None

    def window_state(self) -> QByteArray | None:
        value = self.settings.value("window/state")
        return value if isinstance(value, QByteArray) else None

    def set_window_state(self, geometry: QByteArray, state: QByteArray) -> None:
        self.settings.setValue("window/geometry", geometry)
        self.settings.setValue("window/state", state)
        self.settings.sync()

    def splitter_sizes(self) -> list[int] | None:
        value = self.settings.value("window/splitter")
        if value is None:
            return None
        try:
            sizes = [int(item) for item in value]
        except (TypeError, ValueError):
            return None
        return sizes if len(sizes) == 3 and all(size > 0 for size in sizes) else None

    def set_splitter_sizes(self, sizes: list[int]) -> None:
        self.settings.setValue("window/splitter", [int(size) for size in sizes])
        self.settings.sync()


__all__ = ["UiState"]
