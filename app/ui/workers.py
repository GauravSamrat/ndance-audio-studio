"""Qt worker wrappers for background, read-only production resolution."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Signal

from ..production import Production
from ..studio import ResolvedProduction, resolve_production


class ResolveSignals(QObject):
    resolved = Signal(int, object)
    failed = Signal(int, str)


class ResolveWorker(QRunnable):
    """Resolve one immutable production snapshot against a read-only library."""

    def __init__(self, request_id: int, production: Production, library) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.request_id = request_id
        self.production = production
        self.library = library
        self.signals = ResolveSignals()

    def run(self) -> None:  # pragma: no cover - exercised through Qt event loop
        try:
            result = resolve_production(self.production, self.library)
        except Exception as exc:  # report, never crash the worker thread
            self.signals.failed.emit(self.request_id, str(exc))
        else:
            self.signals.resolved.emit(self.request_id, result)


__all__ = ["ResolveSignals", "ResolveWorker", "ResolvedProduction"]
