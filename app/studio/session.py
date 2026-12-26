"""Document lifecycle: new blank/new-from-template, strict open, conflict-safe save."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..core.errors import AssError
from ..production import (
    DEFAULT_DURATION_FRAMES,
    Production,
    create_blank_production,
    create_from_template,
    fingerprint_bytes,
    fingerprint_file,
    load_production_with_fingerprint,
    production_to_bytes,
    save_production,
)
from ..production.errors import ProductionError


class SessionError(AssError):
    """A document lifecycle operation failed."""


class ExternalChangeError(SessionError):
    """The destination changed on disk since the expected fingerprint."""


@dataclass(frozen=True)
class LoadedProject:
    production: Production
    path: Path
    fingerprint: str


@dataclass(frozen=True)
class SavedProject:
    production: Production
    path: Path
    fingerprint: str


class StudioSession:
    """Qt-free project file service. Never touches library files."""

    def new_blank(
        self,
        *,
        title: str = "Untitled Production",
        duration_frames: int = DEFAULT_DURATION_FRAMES,
        now: str | None = None,
    ) -> Production:
        return create_blank_production(
            title=title, duration_frames=duration_frames, now=now
        )

    def new_from_template(
        self,
        template_id: str,
        *,
        title: str | None = None,
        now: str | None = None,
    ) -> Production:
        """Create a new document from a template. No existing-project apply API exists."""
        return create_from_template(template_id, title=title, now=now)

    def open(self, path: Path | str) -> LoadedProject:
        target = Path(path)
        production, fingerprint = load_production_with_fingerprint(target)
        return LoadedProject(production=production, path=target, fingerprint=fingerprint)

    def fingerprint_current(self, path: Path | str) -> str | None:
        target = Path(path)
        if not target.exists():
            return None
        if not target.is_file():
            raise SessionError(f"Project path is not a regular file: '{target}'.")
        try:
            return fingerprint_file(target)
        except ProductionError as exc:
            raise SessionError(str(exc)) from exc

    def has_external_change(self, path: Path | str, expected_fingerprint: str) -> bool:
        """True when the disk file is missing or differs from the expected bytes."""
        try:
            current = self.fingerprint_current(path)
        except SessionError:
            return True
        return current != expected_fingerprint

    def save(
        self,
        production: Production,
        path: Path | str,
        *,
        expected_fingerprint: str | None = None,
        overwrite: bool = False,
        now: str | None = None,
    ) -> SavedProject:
        """Atomically save, refusing to overwrite an unexpected external change.

        - Normal Save: pass the fingerprint recorded at open/last save.
        - Save As: pass ``overwrite=True`` only after the UI's overwrite prompt.
        """
        destination = Path(path)
        if destination.exists() and destination.is_dir():
            raise SessionError(f"Project destination is a directory: '{destination}'.")
        if destination.exists() and not overwrite:
            current = self.fingerprint_current(destination)
            if expected_fingerprint is None or current != expected_fingerprint:
                raise ExternalChangeError(
                    f"'{destination}' changed on disk or already exists. "
                    "Reload, keep editing, or confirm Save As overwrite."
                )
        saved = save_production(destination, production, now=now)
        fingerprint = fingerprint_bytes(production_to_bytes(saved))
        return SavedProject(production=saved, path=destination, fingerprint=fingerprint)


__all__ = [
    "SessionError",
    "ExternalChangeError",
    "LoadedProject",
    "SavedProject",
    "StudioSession",
]
