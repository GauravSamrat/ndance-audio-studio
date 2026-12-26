"""Debounced QFileSystemWatcher for external changes to the exact open project file."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, QTimer, Signal

from ..core.utils import sha256_file


class ProjectFileWatcher(QObject):
    """Emit when the watched production.json differs from the expected bytes.

    Watches the exact file plus its parent directory (needed for atomic replace
    notifications). Hidden temporary files and unrelated directory entries are
    ignored because the debounced check only hashes the exact project path.
    """

    externalChangeDetected = Signal(str)

    def __init__(self, parent=None, *, debounce_ms: int = 250) -> None:
        super().__init__(parent)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_filesystem_event)
        self._watcher.directoryChanged.connect(self._on_filesystem_event)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._check_now)
        self._path: Path | None = None
        self._expected: str | None = None

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def expected_fingerprint(self) -> str | None:
        return self._expected

    def watch(self, path: Path | str, expected_fingerprint: str) -> None:
        self._timer.stop()
        self.rewatch(Path(path), expected_fingerprint)

    def rewatch(self, path: Path | str, expected_fingerprint: str) -> None:
        target = Path(path)
        if self._path != target:
            self._remove_all_paths()
        self._path = target
        self._expected = expected_fingerprint
        self._ensure_paths()

    def set_expected_fingerprint(self, fingerprint: str | None) -> None:
        self._expected = fingerprint

    def clear(self) -> None:
        self._timer.stop()
        self._path = None
        self._expected = None
        self._remove_all_paths()

    def _remove_all_paths(self) -> None:
        files = self._watcher.files()
        if files:
            self._watcher.removePaths(files)
        dirs = self._watcher.directories()
        if dirs:
            self._watcher.removePaths(dirs)

    def _ensure_paths(self) -> None:
        if self._path is None:
            return
        parent = self._path.parent
        if parent.is_dir() and str(parent) not in self._watcher.directories():
            self._watcher.addPath(str(parent))
        if self._path.is_file() and str(self._path) not in self._watcher.files():
            self._watcher.addPath(str(self._path))

    def _on_filesystem_event(self, _path: str) -> None:
        if self._path is None or self._expected is None:
            return
        # Atomic replace can drop the watched file path on Windows; re-add.
        QTimer.singleShot(0, self._ensure_paths)
        self._timer.start()

    def _check_now(self) -> None:
        if self._path is None or self._expected is None:
            return
        self._ensure_paths()
        path = self._path
        if not path.exists():
            self.externalChangeDetected.emit(str(path))
            return
        if not path.is_file():
            self.externalChangeDetected.emit(str(path))
            return
        try:
            current = sha256_file(path)
        except OSError:
            self.externalChangeDetected.emit(str(path))
            return
        if current != self._expected:
            self.externalChangeDetected.emit(str(path))


__all__ = ["ProjectFileWatcher", "QEvent"]


_ = QEvent
