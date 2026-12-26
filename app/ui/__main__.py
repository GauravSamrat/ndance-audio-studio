"""Launch the Studio UI: ``python -m app.ui``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

from .. import __version__
from .main_window import APP_TITLE, MainWindow
from .state import UiState
from .theme import app_icon, stylesheet


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ui",
        description="Abundance Sound Studio V4 — M2A editor foundation (no audio playback/rendering yet).",
    )
    parser.add_argument("--project", help="Path to a production.json file to open on startup.")
    parser.add_argument("--library", help="Path to a V4 asset library folder to use.")
    parser.add_argument(
        "--list-templates",
        action="store_true",
        help="Print the five built-in template ids and exit (no window is opened).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_templates:
        from ..production.templates import list_templates

        for spec in list_templates():
            print(f"{spec.template_id}: {spec.default_title} ({spec.duration_frames} frames)")
        return 0

    QCoreApplication.setOrganizationName("Abundance Sound Studio")
    QCoreApplication.setOrganizationDomain("abundance-sound-studio.local")
    QCoreApplication.setApplicationName("AbundanceSoundStudioV4")

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    app.setApplicationDisplayName(f"{APP_TITLE} {__version__}")
    app.setStyleSheet(stylesheet())
    app.setWindowIcon(app_icon())

    ui_state = UiState()
    window = MainWindow(ui_state=ui_state)
    if args.library:
        window.set_library_root(args.library)
    if args.project:
        window.open_project_path(Path(args.project))
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover - manual launch entry point
    raise SystemExit(main())


_ = QTimer
