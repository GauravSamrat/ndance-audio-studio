"""Main Studio window for M2A: editor foundation, no audio playback/rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QThreadPool, QTimer, Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QDoubleSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.constants import ASSET_TYPES
from ..core.errors import AssError
from ..importer.manual import import_audio_file
from ..library.library import AssetLibrary
from ..production import (
    MAX_DURATION_FRAMES,
    Production,
    canonical_source_frames,
    create_blank_production,
)
from ..production.templates import DEFAULT_DURATION_FRAMES, TEMPLATES, list_templates
from ..studio import (
    CommandError,
    ExternalChangeError,
    ResolvedProduction,
    StudioController,
    add_clip,
    add_track,
    delete_clip,
    move_clip,
    remove_track,
    resolve_production,
    set_track_mute,
    set_track_solo,
    trim_clip,
)
from .panels.inspector import InspectorPanel
from .state import UiState
from .theme import app_icon, make_icon, stylesheet
from .watcher import ProjectFileWatcher
from .widgets.library_panel import ASSET_MIME_TYPE, LibraryPanel
from .widgets.timeline import (
    SNAP_GRID_FRAMES,
    TimelineCanvas,
    TimelineView,
)
from .widgets.transport import TransportBar
from .workers import ResolveWorker

APP_TITLE = "Abundance Sound Studio"
RESOLVE_DEBOUNCE_MS = 120


class MainWindow(QMainWindow):
    """Studio shell. All mutations go through ``StudioController`` commands."""

    def __init__(
        self,
        controller: StudioController | None = None,
        ui_state: UiState | None = None,
        *,
        prompt_on_close: bool = True,
        show_dialogs: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller if controller is not None else StudioController()
        self.ui_state = ui_state if ui_state is not None else UiState()
        self.prompt_on_close = prompt_on_close
        self.show_dialogs = show_dialogs

        self._playhead_frame = 0
        self._resolved: ResolvedProduction | None = None
        self._resolution_source: Production | None = None
        self._manifest_assets: tuple = ()
        self._resolve_generation = 0
        self._resolve_running = False
        self._resolve_pending = False
        self._workers: dict[int, ResolveWorker] = {}
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(1)
        self._external_change_pending = False
        self._external_prompt_open = False
        self.last_error: str | None = None
        self._closing = False

        self.setWindowIcon(app_icon())
        self.setStyleSheet(stylesheet())
        self.resize(1360, 840)
        self.setMinimumSize(980, 620)

        self._resolve_timer = QTimer(self)
        self._resolve_timer.setSingleShot(True)
        self._resolve_timer.setInterval(RESOLVE_DEBOUNCE_MS)
        self._resolve_timer.timeout.connect(self._start_resolve_worker)

        self._build_ui()
        self._build_actions()
        self._build_menus()

        self._watcher = ProjectFileWatcher(self)
        self._watcher.externalChangeDetected.connect(self._on_external_change_detected)

        self.controller.add_listener(self._on_controller_changed)
        self._restore_ui_state()

        # Initial library from the controller or persisted UI preference.
        library = self.controller.library
        if library is None:
            saved_root = self.ui_state.library_root
            if saved_root and Path(saved_root).is_dir():
                self.controller.set_library(AssetLibrary(Path(saved_root)))
        self.refresh_library()
        self._on_controller_changed()
        self._set_status("Ready — M2A editor foundation. Audio preview and rendering arrive in M2B.")

    # ================================================================== build
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.transport = TransportBar()
        root.addWidget(self.transport)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.library_panel = LibraryPanel()
        self.timeline_view = TimelineView()
        self.timeline = self.timeline_view.canvas
        self.inspector = InspectorPanel(self.controller)
        self.splitter.addWidget(self.library_panel)
        self.splitter.addWidget(self.timeline_view)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([270, 760, 330])
        root.addWidget(self.splitter, 1)
        self.setCentralWidget(central)

        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("StatusBar")
        self.statusBar().addWidget(self.status_label, 1)
        self.licence_status_label = QLabel("")
        self.licence_status_label.setObjectName("StatusBar")
        self.statusBar().addPermanentWidget(self.licence_status_label)

        # Library panel wiring
        self.library_panel.importRequested.connect(self.open_import_dialog)
        self.library_panel.refreshRequested.connect(self.refresh_library)
        self.library_panel.addRequested.connect(self.add_asset_to_selected_track)

        # Timeline wiring
        self.timeline_view.addTrackRequested.connect(self.add_track_of_role)
        self.timeline.selectionChanged.connect(self._on_canvas_selection)
        self.timeline.playheadChanged.connect(self._on_playhead_changed)
        self.timeline.trackMuteToggled.connect(self._on_track_mute_toggled)
        self.timeline.trackSoloToggled.connect(self._on_track_solo_toggled)
        self.timeline.clipMovePreview.connect(self._on_clip_move_preview)
        self.timeline.clipTrimPreview.connect(self._on_clip_trim_preview)
        self.timeline.clipGestureFinished.connect(self._on_clip_gesture_finished)
        self.timeline.clipGestureCancelled.connect(self._on_clip_gesture_cancelled)
        self.timeline.assetDropped.connect(self._on_asset_dropped)

        # Inspector wiring
        self.inspector.errorRaised.connect(self._on_edit_error)

    def _build_actions(self) -> None:
        self.new_action = QAction("New Project", self)
        self.new_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_action.triggered.connect(lambda: self._action_new_blank())

        self.open_action = QAction("Open Project…", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._action_open)

        self.save_action = QAction("Save", self)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(lambda: self.save_project())

        self.save_as_action = QAction("Save As…", self)
        self.save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.triggered.connect(lambda: self.save_project_as())

        self.import_action = QAction("Import Audio into Library…", self)
        self.import_action.setShortcut(QKeySequence("Ctrl+I"))
        self.import_action.triggered.connect(self.open_import_dialog)

        self.choose_library_action = QAction("Choose Asset Library Folder…", self)
        self.choose_library_action.triggered.connect(self._action_choose_library)

        self.recent_menu = None  # filled in _build_menus

        self.exit_action = QAction("Exit", self)
        self.exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.exit_action.triggered.connect(self.close)

        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo)
        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcuts([QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Shift+Z")])
        self.redo_action.triggered.connect(self.redo)

        self.delete_action = QAction("Delete Selected Clip", self)
        self.delete_action.setShortcut(QKeySequence.StandardKey.Delete)
        self.delete_action.triggered.connect(self.delete_selected_clip)

        self.preview_action = QAction("Preview Mix (M2B)", self)
        self.preview_action.setIcon(make_icon("play", "#6fbf8f"))
        self.preview_action.setToolTip("Audio preview playback arrives in M2B.")
        self.preview_action.setEnabled(False)
        self.export_action = QAction("Export WAV (M2B)", self)
        self.export_action.setToolTip("Audio rendering and export arrive in M2B.")
        self.export_action.setEnabled(False)

        self.zoom_in_action = QAction("Zoom In", self)
        self.zoom_in_action.setShortcut(QKeySequence.StandardKey.ZoomIn)
        self.zoom_in_action.triggered.connect(lambda: self.timeline.zoom_in())
        self.zoom_out_action = QAction("Zoom Out", self)
        self.zoom_out_action.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self.zoom_out_action.triggered.connect(lambda: self.timeline.zoom_out())
        self.reset_zoom_action = QAction("Reset Zoom", self)
        self.reset_zoom_action.setShortcut(QKeySequence("Ctrl+0"))
        self.reset_zoom_action.triggered.connect(lambda: self.timeline.reset_zoom())
        self.refresh_library_action = QAction("Refresh Library", self)
        self.refresh_library_action.setShortcut(QKeySequence("F5"))
        self.refresh_library_action.triggered.connect(self.refresh_library)
        self.about_action = QAction("About", self)
        self.about_action.triggered.connect(self._action_about)

    def _build_menus(self) -> None:
        menu = self.menuBar()

        self.file_menu = menu.addMenu("&File")
        self.file_menu.addAction(self.new_action)
        self.template_menu = self.file_menu.addMenu("New from Template")
        self.template_actions: dict[str, QAction] = {}
        for spec in list_templates():
            action = QAction(spec.default_title, self)
            action.setData(spec.template_id)
            action.setToolTip(f"{spec.description} ({spec.duration_frames // 44_100} s)")
            action.triggered.connect(
                lambda _checked=False, template_id=spec.template_id: self._action_new_from_template(template_id)
            )
            self.template_menu.addAction(action)
            self.template_actions[spec.template_id] = action
        self.file_menu.addAction(self.open_action)
        self.recent_menu = self.file_menu.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self._populate_recent_menu)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.save_action)
        self.file_menu.addAction(self.save_as_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.import_action)
        self.file_menu.addAction(self.choose_library_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.preview_action)
        self.file_menu.addAction(self.export_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.exit_action)

        self.edit_menu = menu.addMenu("&Edit")
        self.edit_menu.addAction(self.undo_action)
        self.edit_menu.addAction(self.redo_action)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.delete_action)

        self.track_menu = menu.addMenu("&Track")
        self.add_track_menu = self.track_menu.addMenu("Add Track")
        for role in ASSET_TYPES:
            action = self.add_track_menu.addAction(f"{role.capitalize()} track")
            action.triggered.connect(lambda _checked=False, r=role: self.add_track_of_role(r))
        self.remove_track_action = QAction("Remove Selected Track", self)
        self.remove_track_action.triggered.connect(self.remove_selected_track)
        self.track_menu.addAction(self.remove_track_action)

        self.view_menu = menu.addMenu("&View")
        self.view_menu.addAction(self.zoom_in_action)
        self.view_menu.addAction(self.zoom_out_action)
        self.view_menu.addAction(self.reset_zoom_action)
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.refresh_library_action)

        self.help_menu = menu.addMenu("&Help")
        self.help_menu.addAction(self.about_action)

        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("MainToolBar")
        toolbar.setMovable(False)
        toolbar.addAction(self.new_action)
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.save_action)
        toolbar.addSeparator()
        toolbar.addAction(self.undo_action)
        toolbar.addAction(self.redo_action)
        toolbar.addSeparator()
        toolbar.addAction(self.import_action)
        toolbar.addSeparator()
        toolbar.addAction(self.preview_action)
        toolbar.addAction(self.export_action)

    # ================================================================ ui state
    def _restore_ui_state(self) -> None:
        geometry = self.ui_state.geometry()
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = self.ui_state.window_state()
        if state is not None:
            self.restoreState(state)
        sizes = self.ui_state.splitter_sizes()
        if sizes:
            self.splitter.setSizes(sizes)

    def _persist_ui_state(self) -> None:
        if self._closing:
            return
        try:
            self.ui_state.set_window_state(self.saveGeometry(), self.saveState())
            self.ui_state.set_splitter_sizes(self.splitter.sizes())
        except Exception:
            pass

    def _populate_recent_menu(self) -> None:
        self.recent_menu.clear()
        recents = self.ui_state.recent_projects()
        if not recents:
            empty = self.recent_menu.addAction("(no recent projects)")
            empty.setEnabled(False)
            return
        for path in recents:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _checked=False, p=path: self._action_open_recent(p))

    # ================================================================= status
    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def _show_error(self, title: str, message: str) -> None:
        self.last_error = f"{title}: {message}"
        self._set_status(f"{title}: {message}")
        if self.show_dialogs:
            QMessageBox.warning(self, title, message)

    def _ask_yes_no(self, title: str, message: str, *, default_no: bool = True) -> bool:
        if not self.show_dialogs:
            return not default_no
        buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        default = QMessageBox.StandardButton.No if default_no else QMessageBox.StandardButton.Yes
        answer = QMessageBox.question(self, title, message, buttons, default)
        return answer == QMessageBox.StandardButton.Yes

    def _ask_discard_changes(self, action_label: str) -> bool:
        """Return True when it is OK to replace the current document."""
        if self.controller.production is None or not self.controller.is_dirty:
            return True
        if not self.show_dialogs:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unsaved Changes")
        box.setText(f"Save changes to '{self.controller.production.title}' before {action_label}?")
        box.setInformativeText("Unsaved changes will be lost if you don't save them.")
        save_button = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_button)
        box.setEscapeButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            return self.save_project()
        if clicked is discard_button:
            return True
        return False

    # ============================================================ controller sync
    def _invalidate_resolved(self) -> None:
        self._resolved = None
        self.timeline.set_resolved(None)

    def _on_controller_changed(self) -> None:
        if self._closing:
            return
        production = self.controller.production
        if production is not None:
            self._playhead_frame = max(0, min(self._playhead_frame, production.duration_frames))
        else:
            self._playhead_frame = 0
        self.timeline.set_production(production)
        self.timeline.set_selection(
            self.controller.selected_clip_id, self.controller.selected_track_id
        )
        self.timeline.set_playhead(self._playhead_frame)
        self.transport.set_position(
            self._playhead_frame, 0 if production is None else production.duration_frames
        )
        resolved = self.controller.resolved
        self._resolved = resolved if isinstance(resolved, ResolvedProduction) else None
        self.timeline.set_resolved(self._resolved)
        self.inspector.refresh(
            production,
            resolved=self._resolved,
            selected_track_id=self.controller.selected_track_id,
            selected_clip_id=self.controller.selected_clip_id,
        )
        self._refresh_actions_and_title()
        # Resolution is a pure function of (production, library): only reschedule
        # when the production object actually changed. Library changes reschedule
        # explicitly via refresh_library().
        if production is not self._resolution_source:
            self._resolution_source = production
            self._schedule_resolve()

    def _refresh_actions_and_title(self) -> None:
        production = self.controller.production
        dirty = self.controller.is_dirty
        if production is None:
            self.setWindowTitle(f"No Project — {APP_TITLE} {__version__}")
        else:
            path_note = f" [{self.controller.path.name}]" if self.controller.path else ""
            # Qt's "[*]" placeholder is rendered as "*" only while windowModified is true.
            self.setWindowTitle(f"{production.title}{path_note}[*] — {APP_TITLE} {__version__}")
        self.setWindowModified(dirty)
        has_project = production is not None
        self.save_action.setEnabled(has_project)
        self.save_as_action.setEnabled(has_project)
        self.delete_action.setEnabled(
            has_project and self.controller.selected_clip_id is not None
        )
        self.remove_track_action.setEnabled(
            has_project and self.controller.selected_track_id is not None
        )
        self.import_action.setEnabled(self.controller.library is not None)
        self.undo_action.setEnabled(self.controller.can_undo)
        self.redo_action.setEnabled(self.controller.can_redo)
        self.undo_action.setText(
            f"Undo {self.controller.undo_label}" if self.controller.can_undo else "Undo"
        )
        self.redo_action.setText(
            f"Redo {self.controller.redo_label}" if self.controller.can_redo else "Redo"
        )
        # Preview/export remain disabled throughout M2A.
        self.preview_action.setEnabled(False)
        self.export_action.setEnabled(False)

    # ================================================================ documents
    def _after_document_installed(self) -> None:
        self._playhead_frame = 0
        self._external_change_pending = False
        self._resolution_source = None
        self.controller.set_resolved(None)
        self._on_controller_changed()
        self.timeline_view.ensure_frame_visible(0)
        self.timeline_view.scroll_area.verticalScrollBar().setValue(0)

    def new_blank(self, *, title: str = "Untitled Production", duration_frames: int | None = None) -> Production:
        """Create a fresh blank project (programmatic; menus confirm discard first)."""
        kwargs: dict[str, Any] = {"title": title}
        if duration_frames is not None:
            kwargs["duration_frames"] = duration_frames
        production = self.controller.new_blank(**kwargs)
        self._watcher.clear()
        self._after_document_installed()
        self._set_status(f"New blank project '{production.title}' ({production.duration_frames} frames).")
        return production

    def new_from_template(self, template_id: str, *, title: str | None = None) -> Production:
        """Create a new document from a template (never applied to an existing project)."""
        production = self.controller.new_from_template(template_id, title=title)
        self._watcher.clear()
        self._after_document_installed()
        self._set_status(
            f"New project '{production.title}' from template '{template_id}' "
            f"({len(production.tracks)} tracks, {production.duration_frames} frames)."
        )
        return production

    def _action_new_blank(self) -> None:
        if not self._ask_discard_changes("creating a new project"):
            return
        self.new_blank()

    def _action_new_from_template(self, template_id: str) -> None:
        if not self._ask_discard_changes("creating a new project from a template"):
            return
        try:
            self.new_from_template(template_id)
        except Exception as exc:
            self._show_error("New from Template", str(exc))

    def open_project_path(self, path: Path | str) -> bool:
        target = Path(path)
        try:
            self.controller.open_project(target)
        except Exception as exc:
            self._show_error("Open Project", str(exc))
            return False
        fingerprint = self.controller.fingerprint
        if fingerprint is not None:
            self._watcher.rewatch(target, fingerprint)
        self.ui_state.add_recent_project(str(target))
        self.ui_state.set_last_project_dir(str(target.parent))
        self._after_document_installed()
        self._set_status(f"Opened '{target}'.")
        return True

    def _action_open(self) -> None:
        if not self._ask_discard_changes("opening another project"):
            return
        start_dir = self.ui_state.last_project_dir or ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", start_dir, "Production files (*.json);;All files (*.*)"
        )
        if path:
            self.open_project_path(path)

    def _action_open_recent(self, path: str) -> None:
        if not self._ask_discard_changes("opening a recent project"):
            return
        if not Path(path).is_file():
            self._show_error("Open Recent", f"File no longer exists: '{path}'.")
            return
        self.open_project_path(path)

    def save_project(self) -> bool:
        production = self.controller.production
        if production is None:
            return False
        if self.controller.path is None:
            return self.save_project_as()
        try:
            saved = self.controller.save_project()
        except ExternalChangeError as exc:
            self._handle_save_conflict(str(exc))
            return False
        except Exception as exc:
            self._show_error("Save Failed", str(exc))
            return False
        path = self.controller.path
        fingerprint = self.controller.fingerprint
        if path is not None and fingerprint is not None:
            self._watcher.rewatch(path, fingerprint)
            self.ui_state.add_recent_project(str(path))
            self.ui_state.set_last_project_dir(str(path.parent))
        self._set_status(f"Saved '{path}' ({saved.updated_at}).")
        return True

    def save_project_as(self, path: Path | str | None = None, *, overwrite: bool | None = None) -> bool:
        production = self.controller.production
        if production is None:
            return False
        destination: Path | None = Path(path) if path is not None else None
        if destination is None:
            start_dir = self.ui_state.last_project_dir or ""
            suggested = str(Path(start_dir) / "production.json") if start_dir else "production.json"
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Save Project As", suggested, "Production files (*.json);;All files (*.*)"
            )
            if not chosen:
                return False
            destination = Path(chosen)
            if destination.suffix.lower() != ".json":
                destination = destination.with_suffix(".json")
        if overwrite is None:
            overwrite = False
            if destination.exists():
                if not self._ask_yes_no(
                    "Overwrite File",
                    f"'{destination}' already exists. Overwrite it with the current project?",
                ):
                    return False
                overwrite = True
        try:
            self.controller.save_project(destination, overwrite=overwrite)
        except Exception as exc:
            self._show_error("Save As Failed", str(exc))
            return False
        fingerprint = self.controller.fingerprint
        if fingerprint is not None:
            self._watcher.rewatch(destination, fingerprint)
        self.ui_state.add_recent_project(str(destination))
        self.ui_state.set_last_project_dir(str(destination.parent))
        self._on_controller_changed()
        self._set_status(f"Saved as '{destination}'.")
        return True

    def _handle_save_conflict(self, message: str) -> None:
        self._external_change_pending = True
        self._set_status(
            "Save blocked: the file changed on disk. Choose Reload from the prompt, Keep Editing, or Save As."
        )
        if self.show_dialogs:
            self._prompt_external_change(str(self.controller.path))

    def reload_project_from_disk(self) -> bool:
        path = self.controller.path
        if path is None:
            return False
        try:
            self.controller.reload_from_disk()
        except Exception as exc:
            self._show_error("Reload Failed", str(exc))
            return False
        fingerprint = self.controller.fingerprint
        if fingerprint is not None:
            self._watcher.rewatch(path, fingerprint)
        self._external_change_pending = False
        self._after_document_installed()
        self._set_status(f"Reloaded '{path}' from disk; undo history was reset.")
        return True

    # ======================================================= external changes
    def _on_external_change_detected(self, path: str) -> None:
        if self._closing or self.controller.path is None:
            return
        self._external_change_pending = True
        self._set_status(f"External change detected in '{path}'.")
        if self._external_prompt_open:
            return
        if self.show_dialogs:
            self._prompt_external_change(path)

    def _ask_external_change(self, path: str) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Project Changed on Disk")
        box.setText(f"'{Path(path).name}' was changed by another program.")
        box.setInformativeText(
            "Reload replaces the editor contents with the file and resets undo history. "
            "Keep Editing leaves this window as it is. Save As writes to another file."
        )
        reload_button = box.addButton("Reload from Disk", QMessageBox.ButtonRole.AcceptRole)
        keep_button = box.addButton("Keep Editing", QMessageBox.ButtonRole.RejectRole)
        save_as_button = box.addButton("Save As…", QMessageBox.ButtonRole.ActionRole)
        box.setDefaultButton(keep_button)
        box.setEscapeButton(keep_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is reload_button:
            return "reload"
        if clicked is save_as_button:
            return "save_as"
        return "keep"

    def _prompt_external_change(self, path: str) -> None:
        self._external_prompt_open = True
        try:
            choice = self._ask_external_change(path)
        finally:
            self._external_prompt_open = False
        self._apply_external_change_choice(choice)

    def _apply_external_change_choice(self, choice: str) -> None:
        if choice == "reload":
            self.reload_project_from_disk()
        elif choice == "save_as":
            self.save_project_as()
        else:
            self._external_change_pending = True
            self._set_status(
                "External change left untouched — editor keeps its current state. "
                "Use Save As to write elsewhere or File → Open to reload later."
            )

    def has_external_change(self) -> bool:
        return self.controller.has_external_change()

    # ================================================================== library
    def refresh_library(self) -> None:
        library = self.controller.library
        if library is None:
            self._manifest_assets = ()
            self.library_panel.set_assets(
                (),
                library_available=False,
                status="No asset library selected (File → Choose Asset Library Folder…).",
            )
            self._invalidate_resolved()
            self.controller.set_resolved(None)
            self._refresh_actions_and_title()
            self._schedule_resolve(force=True)
            return
        try:
            manifest = library.load()
        except Exception as exc:
            self._manifest_assets = ()
            self.library_panel.set_assets(
                (), library_available=False, status=f"Library manifest unavailable: {exc}"
            )
            self._invalidate_resolved()
            self.controller.set_resolved(None)
            self._set_status(f"Library unavailable: {exc}")
            self._refresh_actions_and_title()
            self._schedule_resolve(force=True)
            return
        self._manifest_assets = tuple(manifest.assets)
        self.library_panel.set_assets(
            self._manifest_assets,
            library_available=True,
            status=f"Library: {library.root}",
        )
        self._invalidate_resolved()
        self.controller.set_resolved(None)
        self._refresh_actions_and_title()
        self._schedule_resolve(force=True)

    def set_library_root(self, path: Path | str | None) -> None:
        if path is None or str(path).strip() == "":
            self.controller.set_library(None)
            self.ui_state.set_library_root(None)
        else:
            target = Path(path)
            self.controller.set_library(AssetLibrary(target))
            self.ui_state.set_library_root(str(target))
        self.refresh_library()
        self._set_status(
            "Asset library cleared." if path is None else f"Asset library set to '{path}'."
        )

    def _action_choose_library(self) -> None:
        start_dir = self.ui_state.library_root or ""
        folder = QFileDialog.getExistingDirectory(self, "Choose Asset Library Folder", start_dir)
        if folder:
            if not Path(folder).is_dir():
                self._show_error("Choose Library", f"Folder does not exist: '{folder}'.")
                return
            self.set_library_root(folder)

    def open_import_dialog(self) -> None:
        if self.controller.library is None:
            if not self.show_dialogs:
                self._show_error("Import Audio", "Choose an asset library folder first.")
                return
            folder = QFileDialog.getExistingDirectory(
                self, "Choose Asset Library Folder for Import", self.ui_state.library_root or ""
            )
            if not folder:
                return
            self.set_library_root(folder)
            if self.controller.library is None:
                return
        from .dialogs import ImportAudioDialog

        dialog = ImportAudioDialog(self, initial_dir=self.ui_state.last_import_dir)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.import_audio_path(dialog.source_path(), dialog.asset_type())

    def import_audio_path(self, source: Path | str, asset_type: str = "other"):
        """Import via the M1 importer (unknown licence default). Returns the asset or None."""
        library = self.controller.library
        if library is None:
            self._show_error("Import Audio", "Choose an asset library folder first.")
            return None
        if asset_type not in ASSET_TYPES:
            self._show_error("Import Audio", f"Unknown asset type: {asset_type!r}.")
            return None
        try:
            asset = import_audio_file(library, Path(source), asset_type=asset_type)
        except AssError as exc:
            self._show_error("Import Audio", str(exc))
            return None
        except Exception as exc:
            self._show_error("Import Audio", str(exc))
            return None
        self.ui_state.set_last_import_dir(str(Path(source).parent))
        if self.controller.library is not None:
            self.ui_state.set_library_root(str(self.controller.library.root))
        self.refresh_library()
        self.library_panel.select_asset(asset.asset_id)
        self._set_status(
            f"Imported '{asset.filename}' as {asset.asset_id} ({asset.asset_type}); "
            "licence defaults to unknown (not cleared for commercial use)."
        )
        return asset

    # Backwards-friendly alias matching the internal helper name in the plan.
    _import_audio_path = import_audio_path

    def _asset_lookup(self, asset_id: str):
        library = self.controller.library
        if library is None:
            return None
        for asset in self._manifest_assets:
            if asset.asset_id == asset_id:
                return asset
        try:
            manifest = library.load()
        except Exception:
            return None
        return manifest.by_id.get(asset_id)

    def add_asset_to_track(
        self,
        asset_id: str,
        track_id: str,
        timeline_start_frame: int | None = None,
    ) -> str | None:
        """Verify an asset and add it as a full-length clip on a compatible role track.

        Returns the new clip_id on success, or None (with an error status) on failure.
        """
        controller = self.controller
        production = controller.production
        library = controller.library
        if production is None:
            self._show_error("Add Clip", "No production is open.")
            return None
        if library is None:
            self._show_error("Add Clip", "Choose an asset library first.")
            return None
        track = production.find_track(track_id)
        if track is None:
            self._show_error("Add Clip", f"Unknown track: '{track_id}'.")
            return None
        asset = self._asset_lookup(asset_id)
        if asset is None:
            self._show_error("Add Clip", f"Asset '{asset_id}' is not in the library manifest.")
            return None
        if asset.asset_type != track.role:
            self._show_error(
                "Add Clip",
                f"Asset '{asset_id}' is type '{asset.asset_type}', which cannot be placed on "
                f"track '{track.name}' (role '{track.role}').",
            )
            return None
        if not asset.has_audio_file or asset.checksum is None:
            self._show_error("Add Clip", f"Asset '{asset_id}' has no audio file.")
            return None
        try:
            info = library.verify_asset(asset_id)
        except Exception as exc:
            self._show_error("Add Clip", f"Asset '{asset_id}' failed verification: {exc}")
            return None
        canonical_len = canonical_source_frames(info.frames, info.sample_rate)
        if canonical_len < 1:
            self._show_error("Add Clip", f"Asset '{asset_id}' is too short at 44,100 Hz.")
            return None
        if timeline_start_frame is None:
            start = self._playhead_frame
        else:
            start = max(0, int(timeline_start_frame))
        if start + canonical_len > MAX_DURATION_FRAMES:
            start = max(0, MAX_DURATION_FRAMES - canonical_len)
        previous_ids = {clip.clip_id for _, clip in production.iter_clips()}
        try:
            updated = controller.apply(
                "Add clip",
                add_clip,
                track_id=track.track_id,
                asset_id=asset.asset_id,
                asset_sha256=asset.checksum.value,
                asset_type=asset.asset_type,
                timeline_start_frame=start,
                source_in_frame=0,
                source_out_frame=canonical_len,
            )
        except Exception as exc:
            self._show_error("Add Clip", str(exc))
            return None
        new_ids = [clip.clip_id for _, clip in updated.iter_clips() if clip.clip_id not in previous_ids]
        new_clip_id = new_ids[0] if new_ids else None
        if new_clip_id is not None:
            controller.select_clip(new_clip_id)
        self._set_status(
            f"Added '{asset.filename or asset.asset_id}' to track '{track.name}' at frame {start} "
            f"({canonical_len} canonical frames)."
        )
        return new_clip_id

    def _add_asset_to_track(
        self, asset_id: str, track_id: str, timeline_start_frame: int | None = None
    ) -> str | None:
        return self.add_asset_to_track(asset_id, track_id, timeline_start_frame)

    def add_asset_to_selected_track(self, asset_id: str) -> str | None:
        track_id = self.controller.selected_track_id
        if self.controller.production is None:
            self._show_error("Add Clip", "Create or open a project first.")
            return None
        if track_id is None:
            self._show_error("Add Clip", "Select a track on the timeline first.")
            return None
        return self.add_asset_to_track(asset_id, track_id, self._playhead_frame)

    def _on_asset_dropped(self, payload: Any, frame: int, track_index: int) -> None:
        production = self.controller.production
        if production is None or not isinstance(payload, dict):
            return
        if not (0 <= track_index < len(production.tracks)):
            self._show_error("Add Clip", "Drop a clip on a track lane.")
            return
        track = production.tracks[track_index]
        if payload.get("asset_type") != track.role:
            self._show_error(
                "Add Clip",
                f"Asset type '{payload.get('asset_type')}' cannot be placed on track '{track.name}' "
                f"(role '{track.role}').",
            )
            return
        asset_id = str(payload.get("asset_id", ""))
        expected_sha = payload.get("asset_sha256")
        asset = self._asset_lookup(asset_id)
        current_sha = None if asset is None or asset.checksum is None else asset.checksum.value
        if asset is None:
            self._show_error("Add Clip", f"Asset '{asset_id}' is not in the library manifest.")
            return
        if current_sha is None or current_sha != expected_sha:
            self._show_error(
                "Add Clip",
                f"Asset '{asset_id}' in the library no longer matches the dragged checksum snapshot. "
                "Refresh the library and drag it again.",
            )
            return
        self.add_asset_to_track(asset_id, track.track_id, int(frame))

    # ================================================================== tracks
    def add_track_of_role(self, role: str):
        production = self.controller.production
        if production is None:
            self._show_error("Add Track", "Create or open a project first.")
            return None
        if role not in ASSET_TYPES:
            self._show_error("Add Track", f"Unknown role: {role!r}.")
            return None
        label = {"music": "Music", "narration": "Narration", "ambient": "Ambience", "sfx": "SFX", "stem": "Stem", "other": "Other"}[role]
        existing_names = {track.name for track in production.tracks}
        index = 1
        name = label
        while name in existing_names:
            index += 1
            name = f"{label} {index}"
        previous_ids = {track.track_id for track in production.tracks}
        try:
            updated = self.controller.apply("Add track", add_track, name=name, role=role)
        except Exception as exc:
            self._show_error("Add Track", str(exc))
            return None
        new_ids = [track.track_id for track in updated.tracks if track.track_id not in previous_ids]
        if new_ids:
            self.controller.select_track(new_ids[0])
        self._set_status(f"Added {role} track '{name}'.")
        return new_ids[0] if new_ids else None

    def remove_selected_track(self) -> bool:
        track_id = self.controller.selected_track_id
        production = self.controller.production
        if production is None or track_id is None:
            return False
        track = production.find_track(track_id)
        if track is None:
            return False
        if track.clips and self.show_dialogs:
            if not self._ask_yes_no(
                "Remove Track",
                f"Track '{track.name}' contains {len(track.clips)} clip(s). Remove the track and its clips?",
                default_no=True,
            ):
                return False
        try:
            self.controller.apply("Remove track", remove_track, track_id)
        except Exception as exc:
            self._show_error("Remove Track", str(exc))
            return False
        self.controller.clear_selection()
        self._set_status(f"Removed track '{track.name}'.")
        return True

    # ================================================================ playback
    def _on_playhead_changed(self, frame: int) -> None:
        production = self.controller.production
        if production is not None:
            frame = max(0, min(int(frame), production.duration_frames))
        self._playhead_frame = max(0, int(frame))
        self.timeline.set_playhead(self._playhead_frame)
        self.transport.set_position(
            self._playhead_frame, 0 if production is None else production.duration_frames
        )

    def set_playhead(self, frame: int) -> None:
        self._on_playhead_changed(frame)

    # =============================================================== selection
    def _on_canvas_selection(self, clip_id: object, track_id: object) -> None:
        try:
            if clip_id is not None:
                self.controller.select_clip(str(clip_id))
            elif track_id is not None:
                self.controller.select_track(str(track_id))
            else:
                self.controller.clear_selection()
        except CommandError as exc:
            self._on_edit_error(str(exc))

    def _on_edit_error(self, message: str) -> None:
        self.last_error = message
        self._set_status(f"Edit rejected: {message}")
        if self.show_dialogs and message:
            # Inline validation errors stay in the status bar; modal only for explicit requests.
            pass

    # ========================================================= track toggles
    def _on_track_mute_toggled(self, track_id: str, mute: bool) -> None:
        self._apply_simple("Mute track" if mute else "Unmute track", set_track_mute, track_id, mute)

    def _on_track_solo_toggled(self, track_id: str, solo: bool) -> None:
        self._apply_simple("Solo track" if solo else "Unsolo track", set_track_solo, track_id, solo)

    def _apply_simple(self, label: str, command, *args) -> None:
        if self.controller.production is None:
            return
        try:
            self.controller.apply(label, command, *args)
        except Exception as exc:
            self._on_edit_error(str(exc))

    # ======================================== clip gestures (coalesced drags)
    def _on_clip_move_preview(self, clip_id: str, new_start: int) -> None:
        if self.controller.production is None:
            return
        try:
            self.controller.update_gesture(
                f"move:{clip_id}", "Move clip", move_clip, clip_id, int(new_start)
            )
        except Exception as exc:
            self._on_edit_error(str(exc))

    def _on_clip_trim_preview(
        self,
        clip_id: str,
        timeline_start: int,
        source_in: int,
        source_out: int,
        fade_in: int,
        fade_out: int,
    ) -> None:
        if self.controller.production is None:
            return
        try:
            self.controller.update_gesture(
                f"trim:{clip_id}",
                "Trim clip",
                trim_clip,
                clip_id,
                timeline_start_frame=int(timeline_start),
                source_in_frame=int(source_in),
                source_out_frame=int(source_out),
                fade_in_frames=int(fade_in),
                fade_out_frames=int(fade_out),
            )
        except Exception as exc:
            self._on_edit_error(str(exc))

    def _on_clip_gesture_finished(self) -> None:
        if self.controller.gesture_active:
            self.controller.finish_gesture()
            self._set_status("Clip edit committed.")

    def _on_clip_gesture_cancelled(self) -> None:
        if self.controller.gesture_active:
            self.controller.cancel_gesture()
            self._set_status("Clip drag cancelled (Esc).")

    # ============================================================ undo / delete
    def undo(self) -> None:
        if self.controller.production is not None and self.controller.can_undo:
            self.controller.undo()
            self._set_status(f"Undo — {self.controller.redo_label or 'edit'}.")

    def redo(self) -> None:
        if self.controller.production is not None and self.controller.can_redo:
            self.controller.redo()
            self._set_status(f"Redo — {self.controller.undo_label or 'edit'}.")

    def delete_selected_clip(self) -> bool:
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox)):
            return False
        clip_id = self.controller.selected_clip_id
        if self.controller.production is None or clip_id is None:
            return False
        try:
            self.controller.apply("Delete clip", delete_clip, clip_id)
        except Exception as exc:
            self._on_edit_error(str(exc))
            return False
        self._set_status("Deleted clip.")
        return True

    # ================================================================ resolving
    def _schedule_resolve(self, *, force: bool = False) -> None:
        if self._closing:
            return
        if self.controller.production is None:
            self._resolve_timer.stop()
            self._resolution_source = None
            self._resolved = None
            self.timeline.set_resolved(None)
            self._update_licence_status()
            return
        if self._resolve_running:
            self._resolve_pending = True
            if force:
                self._resolve_timer.start()
            return
        self._resolve_timer.start()

    def _start_resolve_worker(self) -> None:
        production = self.controller.production
        if production is None or self._closing:
            return
        if self._resolve_running:
            self._resolve_pending = True
            return
        self._resolve_generation += 1
        request_id = self._resolve_generation
        worker = ResolveWorker(request_id, production, self.controller.library)
        worker.signals.resolved.connect(self._on_worker_resolved)
        worker.signals.failed.connect(self._on_worker_failed)
        self._workers[request_id] = worker
        self._resolve_running = True
        self._resolve_pending = False
        self._thread_pool.start(worker)

    def resolve_now(self) -> ResolvedProduction | None:
        """Synchronous resolution for deterministic tests and immediate refresh."""
        self._resolve_timer.stop()
        production = self.controller.production
        if production is None:
            return None
        self._resolution_source = production
        self._resolve_generation += 1
        result = resolve_production(production, self.controller.library)
        # Any in-flight worker is now stale by generation.
        if self.controller.production is production:
            self._apply_resolved(result)
        return result

    def _on_worker_resolved(self, request_id: int, result: object) -> None:
        self._workers.pop(request_id, None)
        self._resolve_running = False
        if self._closing:
            return
        if (
            isinstance(result, ResolvedProduction)
            and request_id == self._resolve_generation
            and self.controller.production is result.production
            and self.controller.production is not None
        ):
            self._apply_resolved(result)
        if self._resolve_pending:
            self._resolve_pending = False
            self._start_resolve_worker()

    def _on_worker_failed(self, request_id: int, message: str) -> None:
        self._workers.pop(request_id, None)
        self._resolve_running = False
        if self._closing:
            return
        self.last_error = f"Resolution failed: {message}"
        self._set_status(f"Resolution failed: {message}")
        if self._resolve_pending:
            self._resolve_pending = False
            self._start_resolve_worker()

    def _apply_resolved(self, result: ResolvedProduction) -> None:
        self._resolved = result
        self._resolution_source = result.production
        self.controller.set_resolved(result)
        self.timeline.set_resolved(result)
        self._update_licence_status()

    def _update_licence_status(self) -> None:
        resolved = self._resolved
        if resolved is None:
            self.licence_status_label.setText("")
            return
        counts = resolved.licence.counts()
        parts = []
        if counts.get("not_allowed"):
            parts.append(f"not allowed: {counts['not_allowed']} (hard block)")
        if counts.get("unresolved"):
            parts.append(f"unresolved: {counts['unresolved']}")
        if counts.get("conditional"):
            parts.append(f"conditional: {counts['conditional']}")
        if counts.get("unknown"):
            parts.append(f"unknown: {counts['unknown']}")
        if counts.get("allowed"):
            parts.append(f"allowed: {counts['allowed']}")
        text = "Licences — " + ", ".join(parts) if parts else "Licences — no clip assets"
        if resolved.problems:
            text = f"Unresolved clips: {len(resolved.problems)} · " + text
            self._set_status(
                f"Unresolved clips block preview/export: {len(resolved.problems)} problem(s). "
                f"First: [{resolved.problems[0].code}] {resolved.problems[0].message}"
            )
        elif resolved.licence.entries:
            self._set_status(
                f"Project resolved cleanly — {len(resolved.clips)} clip(s) verified. "
                "Preview and export remain disabled until M2B."
            )
        self.licence_status_label.setText(text)

    # ================================================================== close
    def _shutdown_background(self) -> None:
        self._closing = True
        self._resolve_timer.stop()
        self._resolve_generation += 1
        self._watcher.clear()
        self._thread_pool.waitForDone(3000)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        if self.prompt_on_close and self.controller.production is not None and self.controller.is_dirty:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Unsaved Changes")
            box.setText(f"Save changes to '{self.controller.production.title}' before closing?")
            save_button = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
            discard_button = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
            cancel_button = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(save_button)
            box.setEscapeButton(cancel_button)
            box.exec()
            clicked = box.clickedButton()
            if clicked is save_button:
                if not self.save_project():
                    event.ignore()
                    return
            elif clicked is not discard_button:
                event.ignore()
                return
        self._persist_ui_state()
        self.controller.remove_listener(self._on_controller_changed)
        self._shutdown_background()
        super().closeEvent(event)

    def _action_about(self) -> None:
        text = (
            f"<b>{APP_TITLE}</b> {__version__}<br><br>"
            "M2A editor foundation: project model, templates, timeline and Creative Direction notes.<br>"
            "Audio preview playback and WAV rendering arrive in M2B.<br><br>"
            "No AI generation, cloud services or model downloads are included."
        )
        if self.show_dialogs:
            QMessageBox.about(self, f"About {APP_TITLE}", text)


__all__ = ["MainWindow", "APP_TITLE", "RESOLVE_DEBOUNCE_MS"]
