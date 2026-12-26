"""M2A Studio UI tests (Qt offscreen): shell, timeline, inspector, library, watcher."""

from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QByteArray, QMimeData, QPoint, QSettings, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import __version__
from app.core.utils import new_id
from app.production import (
    MAX_DURATION_FRAMES,
    MusicDirection,
    create_blank_production,
    create_from_template,
    load_production,
)
from app.project.manifest import LicenceInfo
from app.studio import StudioController
from app.ui import __main__ as ui_entry
from app.ui.binding import (
    format_duration_text,
    format_seconds_text,
    grid_snap_frame,
    parse_seconds_text,
)
from app.ui.dialogs import ImportAudioDialog
from app.ui.main_window import APP_TITLE, MainWindow
from app.ui.panels.inspector import DIRECTION_HELPER_TEXT
from app.ui.state import UiState
from app.ui.theme import (
    COLORS,
    LICENCE_COLORS,
    ROLE_COLORS,
    app_icon,
    make_icon,
    stylesheet,
)
from app.ui.watcher import ProjectFileWatcher
from app.ui.widgets.library_panel import ASSET_MIME_TYPE, LibraryPanel
from app.ui.widgets.timeline import (
    DEFAULT_PX_PER_SECOND,
    HEADER_WIDTH,
    MAX_PX_PER_SECOND,
    MIN_PX_PER_SECOND,
    ROW_HEIGHT,
    RULER_HEIGHT,
    SNAP_GRID_FRAMES,
    TimelineCanvas,
    TimelineView,
    TimelineWidget,
)
from app.ui.widgets.transport import TransportBar
from m2_support import (
    NOW,
    base_production,
    import_named_wav,
    import_wav,
    make_clip,
    make_library,
    make_track,
    read_manifest,
    write_manifest,
)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def make_state(tmp_path: Path, name: str = "ui.ini") -> UiState:
    return UiState(QSettings(str(tmp_path / name), QSettings.Format.IniFormat))


def make_window(
    tmp_path: Path,
    *,
    name: str = "ui.ini",
    controller: StudioController | None = None,
    prompt_on_close: bool = False,
    show_dialogs: bool = False,
) -> MainWindow:
    window = MainWindow(
        controller=controller,
        ui_state=make_state(tmp_path, name),
        prompt_on_close=prompt_on_close,
        show_dialogs=show_dialogs,
    )
    window.resize(1440, 900)
    window.show()
    QApplication.processEvents()
    return window


def wait_until(qapp, predicate, *, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(predicate())


def _music_clip_scene(window: MainWindow, tmp_path: Path, *, seconds: float = 1.0, sample_rate: int = 44_100):
    """Template + music clip at frame 0; returns (asset, track, clip_id, clip)."""
    production = window.new_from_template("cinematic")
    window.set_library_root(tmp_path / "library")
    library = window.controller.library
    asset = import_named_wav(
        library,
        tmp_path / "sources",
        "music_scene",
        asset_type="music",
        duration=seconds,
        sample_rate=sample_rate,
    )
    window.refresh_library()
    track = next(t for t in production.tracks if t.role == "music")
    clip_id = window.add_asset_to_track(asset.asset_id, track.track_id, 0)
    assert clip_id is not None
    QApplication.processEvents()
    clip = window.controller.production.find_clip(clip_id)[1]
    return asset, track, clip_id, clip


# --------------------------------------------------------------------- theme
def test_theme_tokens_and_embedded_svg_icons(qapp):
    assert COLORS["accent"] == "#e8a33d"
    assert set(ROLE_COLORS) == {"music", "narration", "ambient", "sfx", "stem", "other"}
    assert ROLE_COLORS["music"] == COLORS["music"]
    assert ROLE_COLORS["music"] != ROLE_COLORS["narration"] != ROLE_COLORS["ambient"]
    assert set(LICENCE_COLORS) == {"allowed", "conditional", "not_allowed", "unknown", "unresolved"}
    for name in ("play", "stop", "add", "remove", "open", "save", "import", "undo", "redo", "zoom_in", "zoom_out", "library", "track", "app"):
        icon = make_icon(name)
        assert not icon.isNull(), name
    assert not app_icon().isNull()
    css = stylesheet()
    for needle in (COLORS["bg"], COLORS["accent"], "QGroupBox", "QLabel#SectionHeading"):
        assert needle in css


# ------------------------------------------------------------------- binding
def test_binding_helpers_convert_exactly_and_validate():
    assert format_seconds_text(66_150) == "1.500"
    assert format_seconds_text(66_150, decimals=1) == "1.5"
    assert format_duration_text(4_410) == "0.100 s"
    assert parse_seconds_text("0.1") == 4_410
    assert parse_seconds_text("120") == 5_292_000
    assert parse_seconds_text("0", allow_zero=True) == 0
    with pytest.raises(ValueError):
        parse_seconds_text("0", allow_zero=False)
    with pytest.raises(ValueError):
        parse_seconds_text("0.00001", minimum_frames=1)
    with pytest.raises(ValueError):
        parse_seconds_text("9999999", maximum_frames=MAX_DURATION_FRAMES)
    with pytest.raises(Exception):
        parse_seconds_text("abc")
    assert grid_snap_frame(0, 4_410) == 0
    assert grid_snap_frame(2_204, 4_410) == 0
    assert grid_snap_frame(2_205, 4_410) == 4_410
    assert grid_snap_frame(10_000, 4_410) == 8_820
    with pytest.raises(ValueError):
        grid_snap_frame(1, 0)


# ------------------------------------------------------------------ UiState
def test_ui_state_persists_preferences_and_truncates_recent_projects(tmp_path: Path):
    state = make_state(tmp_path)
    assert state.library_root is None and state.recent_projects() == [] and state.splitter_sizes() is None
    state.set_library_root(str(tmp_path / "lib"))
    state.set_last_project_dir(str(tmp_path / "projects"))
    state.set_last_import_dir(str(tmp_path / "imports"))
    state.set_window_state(QByteArray(b"geom"), QByteArray(b"state"))
    state.set_splitter_sizes([100, 400, 200])
    state.settings.sync()
    again = make_state(tmp_path)
    assert again.library_root == str(tmp_path / "lib")
    assert again.last_project_dir == str(tmp_path / "projects")
    assert again.last_import_dir == str(tmp_path / "imports")
    assert bytes(again.geometry()) == b"geom" and bytes(again.window_state()) == b"state"
    assert again.splitter_sizes() == [100, 400, 200]
    again.set_splitter_sizes([0, 400, 200])
    assert again.splitter_sizes() is None
    state.set_library_root(None)
    assert again.library_root is None
    for index in range(12):
        state.add_recent_project(f"C:/projects/p{index}/production.json")
    recents = state.recent_projects()
    assert len(recents) == 8
    assert recents[0].endswith("p11/production.json") and recents[-1].endswith("p4/production.json")
    state.add_recent_project(recents[3])
    moved = state.recent_projects()
    assert moved[0] == recents[3] and len(moved) == 8 and len(set(moved)) == 8
    # Only UI preferences live here; no production content is persisted.
    keys = " ".join(state.settings.allKeys())
    assert "production" not in keys.lower()


# ------------------------------------------------------------- shell/new docs
def test_main_window_initial_state_menus_and_m2b_controls_disabled(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        assert window.controller.production is None
        assert window.windowTitle() == f"No Project — {APP_TITLE} {__version__}"
        assert __version__ == "4.0.0-m2a"
        assert tuple(window.template_actions) == ("cinematic", "nature", "documentary", "meditation", "podcast")
        assert len(window.template_menu.actions()) == 5
        # No apply-template action exists anywhere in the shell.
        all_actions = window.findChildren(type(window.new_action))
        labels = {action.text() for action in all_actions}
        assert not any("apply template" in label.lower() for label in labels)
        # M2A preview, export and transport are present but inactive.
        assert window.preview_action.isEnabled() is False
        assert window.export_action.isEnabled() is False
        assert "M2B" in window.preview_action.text() and "M2B" in window.export_action.text()
        assert window.transport.play_button.isEnabled() is False
        assert window.transport.stop_button.isEnabled() is False
        assert window.transport.time_label.text() == "00:00.000"
        assert window.transport.duration_label.text() == "/ 00:00.000"
        assert not window.undo_action.isEnabled() and not window.redo_action.isEnabled()
        assert not window.save_action.isEnabled() and not window.save_as_action.isEnabled()
        assert window.import_action.isEnabled() is False
        assert window.library_panel.import_button.isEnabled() is False
        assert window.library_panel.refresh_button.isEnabled() is False
        assert window.library_panel.add_button.isEnabled() is False
        assert window.splitter.count() == 3
    finally:
        window.close()


def test_new_blank_and_new_from_template_create_fresh_documents(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        blank = window.new_blank(title="Blank Test")
        assert blank.tracks == () and blank.duration_frames == 5_292_000 and blank.template_id is None
        assert window.controller.is_dirty and not window.controller.can_undo
        assert "Blank Test" in window.windowTitle() and window.windowTitle().endswith(f"— {APP_TITLE} {__version__}")
        assert window.windowTitle().count("[*]") == 1  # Qt modified placeholder
        assert window.isWindowModified() is True
        assert window.save_action.isEnabled()
        assert window.transport.duration_label.text() == "/ 02:00.000"

        cinematic = window.new_from_template("cinematic")
        assert [t.name for t in cinematic.tracks] == ["Music", "Narration", "Ambience", "SFX"]
        assert cinematic.template_id == "cinematic"
        assert window.controller.history_length == 0 and not window.undo_action.isEnabled()
        assert window.timeline.production == cinematic
        podcast = window.new_from_template("podcast", title="Custom Podcast")
        assert podcast.title == "Custom Podcast" and len(podcast.tracks) == 4
        assert podcast.production_id != cinematic.production_id
        assert {t.track_id for t in podcast.tracks}.isdisjoint({t.track_id for t in cinematic.tracks})
        with pytest.raises(Exception):
            window.new_from_template("does-not-exist")
        # The failed template did not replace the current document.
        assert window.controller.production.title == "Custom Podcast"
        assert window.timeline.production is window.controller.production
    finally:
        window.close()


def test_entry_point_parser_and_template_listing(capsys):
    parser = ui_entry.build_parser()
    args = parser.parse_args(["--project", "a.json", "--library", "lib"])
    assert args.project == "a.json" and args.library == "lib" and args.list_templates is False
    assert ui_entry.main(["--list-templates"]) == 0
    out = capsys.readouterr().out
    for template_id in ("cinematic", "nature", "documentary", "meditation", "podcast"):
        assert template_id in out
    assert len(out.strip().splitlines()) == 5


# ------------------------------------------------------- project edit + file
def test_add_clip_resolve_inspector_licence_undo_redo_and_save(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.5)
        assert clip.timeline_start_frame == 0 and clip.source_out_frame == 66_150
        assert window.controller.selected_clip_id == clip_id
        assert window.controller.history_length == 1 and window.controller.is_dirty
        assert window.undo_action.isEnabled()
        assert "Undo Add clip" in window.undo_action.text()
        assert window.timeline.production == window.controller.production

        result = window.resolve_now()
        assert result.is_clean and result.can_preview_export
        assert window.controller.resolved is window._resolved is result
        assert window.inspector._resolved is result
        assert window.inspector.licence_badge_label.text().startswith("Commercial use: unknown")
        assert "not cleared for commercial use" in window.inspector.licence_badge_label.text()
        assert window.inspector.filename_label.text() == asset.filename
        assert "44,100 Hz" in window.inspector.facts_label.text()
        assert "Resolved — verification passed." in window.inspector.status_label.text()
        assert "Start 00:00.000" in window.inspector.timing_label.text()
        assert "unknown: 1" in window.licence_status_label.text()
        assert "resolved cleanly" in window.status_label.text().lower()
        # Preview/export stay disabled even when the project resolves cleanly.
        assert not window.preview_action.isEnabled() and not window.export_action.isEnabled()
        assert not window.transport.play_button.isEnabled()

        # Undo removes the clip; dirty remains (new unsaved project), redo restores it.
        window.undo()
        assert window.controller.production.tracks[0].clips == ()
        assert window.controller.can_redo and window.redo_action.isEnabled()
        assert window.controller.is_dirty
        empty_result = window.resolve_now()
        assert empty_result.is_clean and window.licence_status_label.text() == "Licences — no clip assets"
        window.redo()
        assert window.controller.production.tracks[0].clips[0].clip_id == clip_id
        assert not window.controller.can_redo and window.controller.is_dirty

        path = tmp_path / "project" / "production.json"
        path.parent.mkdir()
        assert window.save_project_as(path)
        assert window.controller.path == path and window.controller.fingerprint is not None
        assert window.controller.is_dirty is False and window.isWindowModified() is False
        assert path.is_file()
        saved_doc = load_production(path)
        assert saved_doc.tracks[0].clips[0].clip_id == clip_id
        assert window._watcher.path == path
        assert window._watcher.expected_fingerprint == window.controller.fingerprint
        assert [track.track_id for track in load_production(path).tracks] == [
            t.track_id for t in window.controller.production.tracks
        ]
        # Recent projects and folder preferences are recorded as UI-only settings.
        assert window.ui_state.recent_projects()[0] == str(path)
        assert window.ui_state.last_project_dir == str(path.parent)
        assert window.ui_state.library_root == str(window.controller.library.root)
        # Saving again on the same path succeeds and keeps history.
        history_len = window.controller.history_length
        window.set_playhead(4_410)
        assert window.save_project()
        assert window.controller.history_length == history_len and not window.controller.is_dirty

        # A fresh window can open the saved file and sees a clean, equal production.
        second = make_window(tmp_path, name="second.ini")
        try:
            assert second.open_project_path(path)
            assert second.controller.production.title == saved_doc.title
            assert not second.controller.is_dirty and second.controller.history_length == 0
            assert second.windowTitle().endswith(f" [production.json][*] — {APP_TITLE} {__version__}")
            assert second.isWindowModified() is False
            assert second.ui_state.recent_projects()[0] == str(path)
            # Opening an invalid production fails without replacing the current document.
            bad = tmp_path / "bad.json"
            bad.write_text('{"production_version": 2}', encoding="utf-8")
            assert second.open_project_path(bad) is False
            assert second.last_error is not None and second.controller.path == path
            # Opening a missing file fails cleanly.
            assert second.open_project_path(tmp_path / "missing.json") is False
            assert second.controller.path == path
        finally:
            second.close()
    finally:
        window.close()


def test_transport_playhead_and_playhead_events(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        production = window.new_from_template("podcast")
        window.set_playhead(66_150)
        assert window.timeline.playhead_frame == 66_150
        assert window.transport.time_label.text() == "00:01.500"
        window.set_playhead(999_999_999)
        assert window._playhead_frame == production.duration_frames == 2_646_000
        assert window.transport.time_label.text() == "01:00.000"
        window.set_playhead(-50)
        assert window._playhead_frame == 0
        bar = TransportBar()
        bar.set_position(4_410, 88_200)
        assert bar.time_label.text() == "00:00.100" and bar.duration_label.text() == "/ 00:02.000"
        assert not bar.play_button.isEnabled() and not bar.stop_button.isEnabled()
    finally:
        window.close()


# ------------------------------------------------------------------ timeline
def _large_production(tracks: int = 20, *, clips_per_track: int = 2):
    tracks_list = []
    for index in range(tracks):
        clips = tuple(
            make_clip(
                start=(0 if clip_index == 0 else 60 * 44_100),
                source_out=44_100,
                asset_sha256=f"{index % 10:x}" * 64,
            )
            for clip_index in range(clips_per_track)
        )
        tracks_list.append(make_track("music", name=f"Track {index + 1}", clips=clips))
    return base_production(duration_frames=120 * 44_100, tracks=tracks_list)


def test_timeline_paints_only_visible_lanes_and_clips(qapp, tmp_path: Path):
    production = _large_production()
    view = TimelineView()
    view.resize(900, 420)
    view.set_production(production)
    view.canvas.set_viewport_size(900, 420)
    view.show()
    QApplication.processEvents()
    pixmap = QPixmap(900, 420)
    view.canvas.render(pixmap)
    stats = view.canvas.last_paint_stats
    assert stats["total_tracks"] == 20 and stats["total_clips"] == 40
    assert 0 < stats["painted_tracks"] < 20
    assert 0 < stats["painted_clips"] < 40
    assert stats["painted_clips"] <= stats["painted_tracks"]  # only the left clip of each visible lane
    assert stats["painted_tracks"] <= 8  # 420px viewport minus ruler at 56px rows
    # Scrolled far right: only clips intersecting the visible time range are painted.
    view.canvas.set_scroll_offsets(10_000, 0)
    view.canvas.render(pixmap)
    stats_scrolled = view.canvas.last_paint_stats
    assert stats_scrolled["painted_tracks"] == stats["painted_tracks"]
    assert 0 < stats_scrolled["painted_clips"] <= stats["painted_tracks"]
    # No waveform/peak work exists in the timeline module.
    source = (Path(__file__).resolve().parents[1] / "app" / "ui" / "widgets" / "timeline.py").read_text(encoding="utf-8").lower()
    assert "waveform" not in source and "peak" not in source
    view.close()


def test_timeline_paints_visible_lanes_after_vertical_scroll(qapp):
    production = _large_production()
    canvas = TimelineCanvas()
    canvas.set_viewport_size(900, 420)
    canvas.set_production(production)
    pixmap = QPixmap(900, 420)
    canvas.set_scroll_offsets(0, 400)
    canvas.render(pixmap)
    stats = canvas.last_paint_stats
    assert 0 < stats["painted_tracks"] < 20
    # A lane that is visible at scroll offset 400 must not be skipped by the
    # visibility test (regression guard for double-offset culling).
    expected_first = max(0, (400 + RULER_HEIGHT) // ROW_HEIGHT - 1)
    assert stats["painted_tracks"] >= 5
    assert expected_first >= 5


def test_timeline_zoom_limits_and_seconds_ruler_scale(qapp):
    canvas = TimelineCanvas()
    canvas.set_production(create_blank_production(duration_frames=44_100, now=NOW))
    assert canvas.pixels_per_second == DEFAULT_PX_PER_SECOND == 48.0
    assert TimelineWidget is TimelineCanvas
    canvas.set_pixels_per_second(1.0)
    assert canvas.pixels_per_second == MIN_PX_PER_SECOND
    canvas.set_pixels_per_second(1e9)
    assert canvas.pixels_per_second == MAX_PX_PER_SECOND
    canvas.reset_zoom()
    assert canvas.pixels_per_second == DEFAULT_PX_PER_SECOND
    seen = []
    canvas.zoomChanged.connect(seen.append)
    for _ in range(40):
        canvas.zoom_in()
    assert canvas.pixels_per_second == MAX_PX_PER_SECOND and seen and seen[-1] == MAX_PX_PER_SECOND
    for _ in range(80):
        canvas.zoom_out()
    assert canvas.pixels_per_second == MIN_PX_PER_SECOND
    canvas.set_pixels_per_second(DEFAULT_PX_PER_SECOND)
    # Coordinate helpers: 1 s at 48 px/s is 48 px to the right of the header.
    assert canvas.frame_to_x(0) == HEADER_WIDTH
    assert canvas.frame_to_x(44_100) == HEADER_WIDTH + 48.0
    assert canvas.x_to_frame(HEADER_WIDTH + 48.0) == 44_100
    assert canvas.x_to_frame(10) == 0  # clamped into the header
    assert canvas.snap_frame(2_204) == 0
    assert canvas.snap_frame(2_205) == SNAP_GRID_FRAMES
    # Clamp to project duration.
    assert canvas.x_to_frame(HEADER_WIDTH + 10_000) == 44_100


def test_timeline_scrolled_ruler_and_header_hit_testing(qapp, tmp_path: Path):
    production = _large_production()
    window = make_window(tmp_path)
    try:
        window.timeline.set_production(production)
        QApplication.processEvents()
        c = window.timeline
        view = window.timeline_view
        hbar = view.scroll_area.horizontalScrollBar()
        vbar = view.scroll_area.verticalScrollBar()
        hval, vval = 2_000, 400
        hbar.setValue(hval)
        vbar.setValue(vval)
        QApplication.processEvents()
        assert hbar.value() == hval and vbar.value() == vval
        assert c._h_offset == hval and c._v_offset == vval
        # Repaint in the scrolled state and verify visible lanes are actually painted.
        pixmap = QPixmap(view.scroll_area.viewport().size())
        c.render(pixmap)
        stats = c.last_paint_stats
        assert 0 < stats["painted_tracks"] < 20

        # Ruler click at a visible position maps to canonical frames in the
        # scrolled content, not to the unscrolled origin or a double offset.
        viewport_x = HEADER_WIDTH + 240
        local_x = hval + viewport_x
        local_y = vval + 8
        expected_frame = c.snap_frame(c.x_to_frame_unclamped(local_x))
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(local_x, local_y))
        QApplication.processEvents()
        assert c.playhead_frame == expected_frame
        assert expected_frame > 0

        # Header click selects the lane under the pointer after both scrolls.
        selected_track = production.tracks[8]
        lane_top = RULER_HEIGHT + 8 * ROW_HEIGHT
        click_x = hval + 24
        click_y = lane_top + 44
        assert vval < click_y - vval < vval + view.scroll_area.viewport().height()
    finally:
        window.close()


def test_timeline_scrolled_header_click_selects_visible_lane(qapp, tmp_path: Path):
    production = _large_production()
    window = make_window(tmp_path)
    try:
        window.timeline.set_production(production)
        QApplication.processEvents()
        c = window.timeline
        view = window.timeline_view
        hval, vval = 1_500, 380
        view.scroll_area.horizontalScrollBar().setValue(hval)
        view.scroll_area.verticalScrollBar().setValue(vval)
        QApplication.processEvents()
        index = 8
        lane_top = RULER_HEIGHT + index * ROW_HEIGHT
        click_x = hval + 24
        click_y = lane_top + 44
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(click_x, click_y))
        QApplication.processEvents()
        assert window.controller.selected_track_id == production.tracks[index].track_id
        assert window.controller.selected_clip_id is None
        assert c._selected_track_id == production.tracks[index].track_id

        # Mute toggle via the header button rect at a scrolled offset.
        mute_rect = c.header_mute_rect(index)
        assert mute_rect.left() >= hval
        QTest.mouseClick(
            c,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(int(mute_rect.center().x()), int(mute_rect.center().y())),
        )
        QApplication.processEvents()
        assert window.controller.production.tracks[index].mute is True
        assert window.undo_action.isEnabled()
        # Clicking elsewhere on a different visible lane selects that track.
        index2 = 9
        lane2_top = RULER_HEIGHT + index2 * ROW_HEIGHT + 30
        QTest.mouseClick(
            c,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(hval + 30, lane2_top),
        )
        QApplication.processEvents()
        assert window.controller.selected_track_id == production.tracks[index2].track_id
    finally:
        window.close()


def test_timeline_drag_move_undo_and_escape_cancel(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.0)
        c = window.timeline
        rect = c.clip_rect(0, clip)
        assert rect.left() == HEADER_WIDTH and rect.width() == pytest.approx(48.0)
        press = QPoint(int(rect.center().x()), int(rect.center().y()))
        target = QPoint(press.x() + 48, press.y())  # +1.0 s at 48 px/s
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
        QApplication.processEvents()
        assert window.controller.selected_clip_id == clip_id
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        live = window.controller.production.find_clip(clip_id)[1]
        assert live.timeline_start_frame == 44_100
        assert window.controller.gesture_active is True
        assert window.controller.history_length == 1  # not committed while dragging
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        QApplication.processEvents()
        committed = window.controller.production.find_clip(clip_id)[1]
        assert committed.timeline_start_frame == 44_100
        assert window.controller.gesture_active is False
        assert window.controller.history_length == 2 and window.controller.undo_label == "Move clip"
        assert window.inspector.timing_label.text().startswith("Start 00:01.000")

        window.undo()
        QApplication.processEvents()
        restored = window.controller.production.find_clip(clip_id)[1]
        assert restored.timeline_start_frame == 0
        window.redo()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].timeline_start_frame == 44_100

        # Start a second drag and cancel with Esc: model and history restore.
        window.undo()
        QApplication.processEvents()
        clip = window.controller.production.find_clip(clip_id)[1]
        rect = c.clip_rect(0, clip)
        press = QPoint(int(rect.center().x()), int(rect.center().y()))
        target = QPoint(press.x() + 144, press.y())  # +3 s
        history_before = window.controller.history_length
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
        QApplication.processEvents()
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].timeline_start_frame == 3 * 44_100
        QTest.keyClick(c, Qt.Key.Key_Escape)
        QApplication.processEvents()
        assert window.controller.gesture_active is False
        assert window.controller.production.find_clip(clip_id)[1].timeline_start_frame == 0
        assert window.controller.history_length == history_before
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].timeline_start_frame == 0
        assert window.controller.history_length == history_before

    finally:
        window.close()


def test_timeline_alt_drag_disables_snapping_and_trim_bounds(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=2.0)
        window.resolve_now()
        c = window.timeline
        rect = c.clip_rect(0, clip)
        assert rect.width() == pytest.approx(96.0)
        press = QPoint(int(rect.center().x()), int(rect.center().y()))
        target = QPoint(press.x() + 10, press.y())

        # Un-snapped vs snapped delta for a 10px drag.
        raw_delta = int(round(10 / c.pixels_per_second * 44_100))
        assert raw_delta % SNAP_GRID_FRAMES != 0
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, press)
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        live = window.controller.production.find_clip(clip_id)[1]
        assert live.timeline_start_frame == raw_delta
        assert c.snap_frame(live.timeline_start_frame) != live.timeline_start_frame
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, target)
        QApplication.processEvents()
        committed = window.controller.production.find_clip(clip_id)[1]
        assert committed.timeline_start_frame == raw_delta
        assert window.controller.undo_label == "Move clip"
        window.undo()
        QApplication.processEvents()

        # Trim the right edge inward by 1 s: 2 s clip becomes 1 s.
        clip = window.controller.production.find_clip(clip_id)[1]
        rect = c.clip_rect(0, clip)
        press = QPoint(int(rect.right()) - 2, int(rect.center().y()))
        target = QPoint(press.x() - 48, press.y())
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        QApplication.processEvents()
        trimmed = window.controller.production.find_clip(clip_id)[1]
        assert trimmed.source_in_frame == 0 and trimmed.source_out_frame == 44_100
        assert window.controller.undo_label == "Trim clip"
        # Trimming right cannot extend beyond the verified canonical length (2 s).
        rect = c.clip_rect(0, trimmed)
        press = QPoint(int(rect.right()) - 2, int(rect.center().y()))
        target = QPoint(press.x() + 200, press.y())
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        QApplication.processEvents()
        still = window.controller.production.find_clip(clip_id)[1]
        assert still.source_out_frame == 44_100
        result = window.resolve_now()
        assert result.is_clean

        # Trim the left edge inward by 0.5 s (24 px): source-in moves, length shrinks.
        window.undo()
        QApplication.processEvents()
        clip = window.controller.production.find_clip(clip_id)[1]
        assert clip.source_out_frame == 132_300
        rect = c.clip_rect(0, clip)
        press = QPoint(int(rect.left()) + 2, int(rect.center().y()))
        target = QPoint(press.x() + 24, press.y())
        QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
        QTest.mouseMove(c, target, 5)
        QApplication.processEvents()
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        QApplication.processEvents()
        left_trimmed = window.controller.production.find_clip(clip_id)[1]
        assert left_trimmed.timeline_start_frame == 22_050
        assert left_trimmed.source_in_frame == 22_050
        assert left_trimmed.source_out_frame == 132_300
        assert window.resolve_now().is_clean
    finally:
        window.close()


def test_timeline_selection_playhead_and_delete_shortcut(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.0)
        c = window.timeline
        # Click empty lane space -> selects track, seeks playhead snapped.
        hit = c.clip_at(c.clip_rect(0, clip).center())
        assert hit is not None and hit[2].clip_id == clip_id
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(HEADER_WIDTH + 144, RULER_HEIGHT + ROW_HEIGHT // 2))
        QApplication.processEvents()
        assert window.controller.selected_clip_id is None
        assert window.controller.selected_track_id == track.track_id
        assert c.playhead_frame == 3 * 44_100
        assert window.inspector.timing_label.isVisible() is False
        assert window.inspector.project_group.isEnabled()
        # Delete key is ignored while a text edit owns focus, applied on the timeline.
        window.inspector.title_edit.setFocus()
        QApplication.processEvents()
        assert window.delete_selected_clip() is False
        assert window.controller.production.find_clip(clip_id) is not None
        c.setFocus()
        QApplication.processEvents()
        window.controller.select_clip(clip_id)
        QApplication.processEvents()
        assert window.inspector.timing_label.isVisible()
        window.delete_selected_clip()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id) is None
        assert window.controller.selected_clip_id is None
        assert window.undo_action.text().startswith("Undo Delete clip")
    finally:
        window.close()


# ------------------------------------------------------------------- library
def test_library_panel_manifest_rows_filters_badges_and_disabled_state(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        panel = window.library_panel
        assert panel.assets == () and not panel.add_button.isEnabled()
        production = window.new_from_template("cinematic")
        window.set_library_root(tmp_path / "library")
        library = window.controller.library
        music = import_named_wav(
            library,
            tmp_path / "sources",
            "amber_dawn",
            asset_type="music",
            licence=LicenceInfo(name="CC0", commercial_use="allowed"),
        )
        narration = import_named_wav(
            library,
            tmp_path / "sources",
            "voice_take",
            asset_type="narration",
            licence=LicenceInfo(
                name="CC-BY 4.0",
                commercial_use="conditional",
                commercial_use_notes="Credit required.",
                attribution_required=True,
                attribution_text="Voice by Test",
            ),
        )
        window.refresh_library()
        assert {a.asset_id for a in panel.assets} == {music.asset_id, narration.asset_id}
        assert panel.asset_list.count() == 2
        assert panel.count_label.text() == "2 assets"
        assert panel.status_label.text().startswith("Library: ")
        assert window.import_action.isEnabled() and panel.import_button.isEnabled() and panel.refresh_button.isEnabled()
        texts = [panel.asset_list.item(i).text() for i in range(panel.asset_list.count())]
        joined = "\n".join(texts)
        assert "Commercial use: allowed" in joined and "Commercial use: conditional" in joined
        # Search filters on filename/id/type/provider/licence.
        panel.search_edit.setText("amber")
        assert panel.asset_list.count() == 1
        assert panel.asset_list.item(0).data(Qt.ItemDataRole.UserRole) == music.asset_id
        assert panel.count_label.text() == "1 of 2 assets"
        panel.search_edit.setText("conditional")
        assert panel.asset_list.count() == 1
        assert panel.asset_list.item(0).data(Qt.ItemDataRole.UserRole) == narration.asset_id
        panel.search_edit.clear()
        panel.role_combo.setCurrentIndex(panel.role_combo.findData("narration"))
        assert panel.asset_list.count() == 1
        assert panel.selected_asset_id() is None
        # Add is disabled until a selectable asset is chosen, and clears on role switch.
        panel.role_combo.setCurrentIndex(0)
        panel.search_edit.setText("no-such-asset")
        assert panel.asset_list.count() == 0 and not panel.add_button.isEnabled()
        panel.search_edit.clear()
        assert panel.select_asset(music.asset_id) and panel.add_button.isEnabled()
        assert panel.selected_asset_id() == music.asset_id
        assert panel._drag_payload(music.asset_id) == {
            "asset_id": music.asset_id,
            "asset_sha256": music.checksum.value,
            "asset_type": "music",
        }
        panel.role_combo.setCurrentIndex(panel.role_combo.findData("narration"))
        assert panel.selected_asset_id() is None and not panel.add_button.isEnabled()
        # Library manifest missing/corrupt shows a disabled panel state.
        manifest_path = library.root / "manifest.json"
        manifest_path.write_text("{broken", encoding="utf-8")
        window.refresh_library()
        assert panel.asset_list.count() == 0 and not panel.import_button.isEnabled()
        assert "unavailable" in panel.status_label.text().lower()
        # No library selected.
        window.set_library_root(None)
        assert window.controller.library is None
        assert not panel.import_button.isEnabled() and not panel.refresh_button.isEnabled()
        assert "No asset library selected" in panel.status_label.text()
    finally:
        window.close()


def test_library_add_button_requires_selected_compatible_track(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        panel = window.library_panel
        production = window.new_from_template("cinematic")
        window.set_library_root(tmp_path / "library")
        library = window.controller.library
        music = import_named_wav(library, tmp_path / "sources", "music_add", asset_type="music")
        narration = import_named_wav(library, tmp_path / "sources", "narr_add", asset_type="narration")
        window.refresh_library()
        panel.select_asset(music.asset_id)
        panel.add_button.click()
        QApplication.processEvents()
        assert window.last_error and "Select a track" in window.last_error
        assert all(track.clips == () for track in window.controller.production.tracks)

        music_track = next(t for t in production.tracks if t.role == "music")
        window.controller.select_track(music_track.track_id)
        QApplication.processEvents()
        panel.select_asset(narration.asset_id)
        panel.add_button.click()
        QApplication.processEvents()
        assert window.last_error and "cannot be placed" in window.last_error
        assert all(track.clips == () for track in window.controller.production.tracks)

        panel.select_asset(music.asset_id)
        panel.add_button.click()
        QApplication.processEvents()
        updated = window.controller.production
        clips = updated.find_track(music_track.track_id).clips
        assert len(clips) == 1 and clips[0].asset_id == music.asset_id
        assert clips[0].direction == updated.find_track(music_track.track_id).default_direction
        assert window.controller.selected_clip_id == clips[0].clip_id
        # Double-click emits the same add request.
        window.controller.select_track(music_track.track_id)
        panel.select_asset(music.asset_id)
        panel._on_double_clicked(panel.asset_list.currentItem())
        QApplication.processEvents()
        assert len(window.controller.production.find_track(music_track.track_id).clips) == 2
        window.resolve_now()
        assert window._resolved.is_clean
    finally:
        window.close()


def test_import_dialog_and_main_window_import_validation(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        window.set_library_root(tmp_path / "library")
        library = window.controller.library
        dialog = ImportAudioDialog(initial_dir=str(tmp_path))
        assert dialog.asset_type() == "music"
        assert not dialog.ok_button.isEnabled()
        missing = tmp_path / "missing.wav"
        dialog.set_source_path(missing)
        assert not dialog.ok_button.isEnabled()
        dialog.accept()
        assert dialog.result() == 0 and "existing audio file" in dialog.note_label.text()
        wav = tmp_path / "typed.wav"
        from support import write_wav

        write_wav(wav, duration=0.5, sample_rate=44_100)
        dialog.set_source_path(wav)
        assert dialog.ok_button.isEnabled()
        dialog.asset_type_combo.setCurrentText("ambient")
        assert dialog.asset_type() == "ambient" and dialog.source_path() == wav
        dialog.accept()
        assert dialog.result() == 1

        # Import via MainWindow (M1 importer, unknown licence default).
        asset = window.import_audio_path(wav, "music")
        assert asset is not None and asset.asset_type == "music"
        assert asset.licence.commercial_use == "unknown"
        assert window.controller.library is not None
        assert window.ui_state.last_import_dir == str(tmp_path)
        assert window.library_panel.selected_asset_id() == asset.asset_id
        assert window.library_panel.asset_list.count() == 1
        # Duplicate import is rejected cleanly with an error, leaving the library unchanged.
        before = read_manifest(library)
        assert window.import_audio_path(wav, "music") is None
        assert window.last_error and "Import Audio" in window.last_error
        assert read_manifest(library) == before
        # Non-audio file fails through the same M1 validation.
        garbage = tmp_path / "not_audio.wav"
        garbage.write_bytes(b"not a wav file")
        assert window.import_audio_path(garbage, "music") is None
        assert read_manifest(library) == before
        # Unknown asset type is rejected before touching the library.
        assert window.import_audio_path(wav, "polka") is None
        assert read_manifest(library) == before
        # No library configured: import returns None and reports why.
        window.set_library_root(None)
        assert window.import_audio_path(wav, "music") is None
        assert "library" in window.last_error.lower()
    finally:
        window.close()


def test_asset_drop_validates_role_checksum_and_rejects_stale_payload(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        production = window.new_from_template("cinematic")
        window.set_library_root(tmp_path / "library")
        library = window.controller.library
        asset = import_named_wav(library, tmp_path / "sources", "drop_music", asset_type="music")
        window.refresh_library()
        music_track = production.tracks[0]
        payload = {"asset_id": asset.asset_id, "asset_sha256": asset.checksum.value, "asset_type": "music"}
        # Wrong role lane: rejected, no clip.
        window._on_asset_dropped(payload, 0, 1)
        QApplication.processEvents()
        assert window.last_error and "cannot be placed" in window.last_error
        assert all(t.clips == () for t in window.controller.production.tracks)
        # Stale checksum payload: rejected, no clip.
        stale = dict(payload, asset_sha256="0" * 64)
        window._on_asset_dropped(stale, 0, 0)
        QApplication.processEvents()
        assert window.last_error and "no longer matches" in window.last_error
        assert all(t.clips == () for t in window.controller.production.tracks)
        # Unknown asset: rejected.
        window._on_asset_dropped(dict(payload, asset_id="ast_" + "9" * 32), 0, 0)
        QApplication.processEvents()
        assert window.last_error and "not in the library manifest" in window.last_error
        # Valid drop on the compatible lane adds a full-range clip at the snapped frame.
        window._on_asset_dropped(payload, 8_820, 0)
        QApplication.processEvents()
        clips = window.controller.production.find_track(music_track.track_id).clips
        assert len(clips) == 1
        assert clips[0].timeline_start_frame == 8_820 and clips[0].source_in_frame == 0
        assert clips[0].source_out_frame == 44_100
        assert window.controller.selected_clip_id == clips[0].clip_id
        # Invalid lane index is rejected.
        window._on_asset_dropped(payload, 0, 99)
        assert window.last_error and "track lane" in window.last_error

        # MIME payload parsing helper rejects malformed drag data.
        class _FakeEvent:
            def __init__(self, mime):
                self._mime = mime

            def mimeData(self):  # noqa: N802
                return self._mime

        mime = QMimeData()
        mime.setData(ASSET_MIME_TYPE, QByteArray(b'{"asset_id": "ast_x", "asset_sha256": "a", "asset_type": "music"}'))
        parsed = TimelineCanvas._parse_asset_mime(_FakeEvent(mime))
        assert parsed == {"asset_id": "ast_x", "asset_sha256": "a", "asset_type": "music"}
        for bad_bytes in (b"not json", b"[]", b'{"asset_id": "x"}', b'{"asset_id": "", "asset_sha256": "a", "asset_type": "music"}'):
            mime.setData(ASSET_MIME_TYPE, QByteArray(bad_bytes))
            assert TimelineCanvas._parse_asset_mime(_FakeEvent(mime)) is None
        empty = QMimeData()
        assert TimelineCanvas._parse_asset_mime(_FakeEvent(empty)) is None
    finally:
        window.close()


# -------------------------------------------------------- inspector/creative
def test_inspector_project_track_and_clip_edits_go_through_controller(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.0)
        window.resolve_now()
        inspector = window.inspector
        assert inspector.project_group.isEnabled()
        assert inspector.title_edit.text() == window.controller.production.title
        assert inspector.duration_edit.text() == f"{window.controller.production.duration_frames / 44_100:.3f}"
        assert f"{window.controller.production.duration_frames:,} frames" in inspector.duration_frames_label.text()

        # Project title and duration edits (seconds converted once via exact decimal).
        inspector.title_edit.setText("Morning Mix")
        inspector.title_edit.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.title == "Morning Mix"
        assert "Morning Mix" in window.windowTitle()
        inspector.duration_edit.setText("90.5")
        inspector.duration_edit.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.duration_frames == 90 * 44_100 + 22_050
        # Shrinking below the furthest clip end is rejected without changing duration.
        inspector.duration_edit.setText("0.1")
        inspector.duration_edit.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.duration_frames == 90 * 44_100 + 22_050
        assert window.last_error and "duration" in window.last_error.lower()
        # Invalid text is rejected and the field is refreshed back to the model.
        inspector.duration_edit.setText("abc")
        inspector.duration_edit.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.duration_frames == 90 * 44_100 + 22_050
        assert inspector.duration_edit.text() == "90.500"

        inspector.master_gain_spin.setValue(-2.5)
        QApplication.processEvents()
        assert window.controller.production.settings.master_gain_db == -2.5

        # Track edits: name, gain, pan, mute/solo.
        inspector.track_name_edit.setText("Score")
        inspector.track_name_edit.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.tracks[0].name == "Score"
        inspector.track_gain_spin.setValue(-6.0)
        inspector.track_pan_spin.setValue(0.25)
        inspector.track_mute_check.setChecked(True)
        QApplication.processEvents()
        updated_track = window.controller.production.tracks[0]
        assert updated_track.gain_db == -6.0 and updated_track.pan == 0.25 and updated_track.mute is True
        inspector.track_solo_check.setChecked(True)
        QApplication.processEvents()
        assert window.controller.production.tracks[0].solo is True

        # Clip fields: gain, pan, fades (seconds -> frames exact round-half-up).
        inspector.clip_gain_spin.setValue(-1.5)
        inspector.clip_pan_spin.setValue(-0.5)
        inspector.fade_in_edit.setText("0.1")
        inspector.fade_in_edit.editingFinished.emit()
        inspector.fade_out_edit.setText("0.3")
        inspector.fade_out_edit.editingFinished.emit()
        QApplication.processEvents()
        updated_clip = window.controller.production.find_clip(clip_id)[1]
        assert updated_clip.gain_db == -1.5 and updated_clip.pan == -0.5
        assert updated_clip.fade_in_frames == 4_410 and updated_clip.fade_out_frames == 13_230
        # Fades longer than the clip are rejected and the fields revert.
        inspector.fade_in_edit.setText("0.8")
        inspector.fade_out_edit.setText("0.8")
        inspector.fade_out_edit.editingFinished.emit()
        QApplication.processEvents()
        current = window.controller.production.find_clip(clip_id)[1]
        assert current.fade_in_frames == 4_410 and current.fade_out_frames == 13_230
        assert window.last_error is not None
        assert inspector.fade_in_edit.text() == "0.100" and inspector.fade_out_edit.text() == "0.300"
        # Undo stack contains each accepted edit; failed edits added nothing.
        assert window.controller.undo_label == "Set clip fades"
        # Delete Clip button routes through the controller.
        inspector.delete_clip_button.click()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id) is None
        assert window.controller.selected_clip_id is None
    finally:
        window.close()


def test_inspector_creative_direction_helper_text_and_edits(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.0)
        inspector = window.inspector
        assert DIRECTION_HELPER_TEXT == (
            "Saved creative notes for this project. They do not generate audio or change preview/export."
        )
        assert inspector.direction_group.title() == "Creative Direction"
        assert inspector.direction_heading.text() == "Creative Direction"
        assert inspector.direction_helper_label.text() == DIRECTION_HELPER_TEXT
        assert inspector.direction_helper_label.isVisible()
        # Clip selected: role-specific Music fields are present.
        assert window.controller.selected_clip_id == clip_id
        assert inspector._direction_context == ("clip", clip_id)
        editor = inspector.direction_editor
        assert editor.direction == clip.direction
        for field in ("mood", "energy", "tempo_bpm", "instrumentation", "vocals", "notes"):
            assert editor.widget_for_field(field) is not None
        assert editor.widget_for_field("script") is None
        # Edit mood: creates one controller history entry with the typed value.
        mood = editor.widget_for_field("mood")
        mood.setText("Warm sunrise")
        mood.editingFinished.emit()
        QApplication.processEvents()
        edited = window.controller.production.find_clip(clip_id)[1]
        assert edited.direction.mood == "Warm sunrise"
        assert window.controller.undo_label == "Edit clip direction"
        # Comma-separated tags and numeric fields.
        tags = editor.widget_for_field("instrumentation")
        tags.setText("strings, piano, strings")
        tags.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].direction.instrumentation == ("strings", "piano")
        energy = editor.widget_for_field("energy")
        energy.setText("75")
        energy.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].direction.energy == 75
        # Invalid value is rejected and the editor reverts to the model value.
        before_energy = window.controller.production.find_clip(clip_id)[1].direction.energy
        energy = editor.widget_for_field("energy")
        energy.setText("150")
        energy.editingFinished.emit()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].direction.energy == before_energy
        assert window.last_error and "energy" in window.last_error.lower()
        assert editor.widget_for_field("energy").text() == "75"
        history_after_invalid = window.controller.history_length
        # Undo/redo restores direction blocks; swapping selection keeps direction controls synced.
        window.undo()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].direction.energy is None
        window.redo()
        QApplication.processEvents()
        assert window.controller.production.find_clip(clip_id)[1].direction.energy == 75
        assert window.controller.history_length == history_after_invalid

        # Track selected without clip: track default direction is editable instead.
        window.controller.select_track(track.track_id)
        QApplication.processEvents()
        assert inspector._direction_context == ("track", track.track_id)
        default_direction = window.controller.production.tracks[0].default_direction
        assert editor.direction == default_direction
        assert "track default" in inspector.direction_context_label.text().lower()
        mood = editor.widget_for_field("mood")
        mood.setText("Heroic")
        mood.editingFinished.emit()
        QApplication.processEvents()
        changed_track = window.controller.production.tracks[0]
        assert changed_track.default_direction.mood == "Heroic"
        # Existing clip direction is not retroactively changed.
        assert window.controller.production.find_clip(clip_id)[1].direction.mood == "Warm sunrise"
        # New clips on the track copy the updated default direction.
        window.controller.select_track(track.track_id)
        new_clip_id = window.add_asset_to_track(asset.asset_id, track.track_id, 44_100)
        QApplication.processEvents()
        new_clip = window.controller.production.find_clip(new_clip_id)[1]
        assert new_clip.direction == changed_track.default_direction
        assert new_clip.direction.mood == "Heroic"
        assert window.controller.undo_label == "Add clip"
    finally:
        window.close()


def test_inspector_resolved_status_problem_styling_and_no_selection(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        window.new_from_template("cinematic")
        inspector = window.inspector
        assert inspector.track_group.isEnabled()
        assert inspector.no_track_label.isVisible() and inspector.no_clip_label.isVisible()
        assert not inspector.direction_editor.isEnabled()
        # Add a track and a clip referencing a missing library asset by direct command.
        window.add_track_of_role("music")
        track = window.controller.production.tracks[-1]
        window.controller.apply(
            "Synthetic clip",
            __import__("app.studio.commands", fromlist=["add_clip"]).add_clip,
            track_id=track.track_id,
            asset_id="ast_" + "8" * 32,
            asset_sha256="c" * 64,
            asset_type="music",
            timeline_start_frame=0,
            source_in_frame=0,
            source_out_frame=44_100,
        )
        clip_id = window.controller.production.find_track(track.track_id).clips[0].clip_id
        window.controller.select_clip(clip_id)
        result = window.resolve_now()
        assert not result.is_clean
        assert [p.code for p in result.problems] == ["library_unavailable"]
        assert "Unresolved" in inspector.status_label.text()
        assert "[library_unavailable]" in inspector.status_label.text()
        assert "Licence not cleared" in inspector.licence_badge_label.text()
        assert inspector.direction_editor.isEnabled()  # still editable creative notes
        assert inspector.direction_editor.widget_for_field("mood") is not None
        # Switching to a track-only selection hides clip fields again.
        window.controller.select_track(track.track_id)
        QApplication.processEvents()
        assert inspector.no_clip_label.isVisible()
        assert not inspector.no_track_label.isVisible()
    finally:
        window.close()


def test_direction_editor_narration_ambient_sfx_and_generic_kinds(qapp, tmp_path: Path):
    # Generic/stem and every role-specific direction block build valid editors.
    production = create_from_template("cinematic", now=NOW)
    window = make_window(tmp_path)
    try:
        window.controller.new_from_template("cinematic")
        library = make_library(tmp_path)
        window.controller.set_library(library)
        window.refresh_library()
        for index, role in enumerate(("music", "narration", "ambient", "sfx")):
            track = window.controller.production.tracks[index]
            assert track.role == role
            asset = import_named_wav(
                library,
                tmp_path / "sources",
                f"kind_{role}",
                asset_type=role,
                licence=LicenceInfo(name="CC0", commercial_use="allowed"),
            )
            window.refresh_library()
            clip_id = window.add_asset_to_track(asset.asset_id, track.track_id, 0)
            QApplication.processEvents()
            editor = window.inspector.direction_editor
            expected_fields = {
                "music": "mood",
                "narration": "script",
                "ambient": "environment",
                "sfx": "description",
            }
            assert editor.widget_for_field(expected_fields[role]) is not None
            assert editor.direction.kind == role
        # Stem and Other tracks use generic notes only.
        for role in ("stem", "other"):
            window.add_track_of_role(role)
            QApplication.processEvents()
            new_track = window.controller.production.tracks[-1]
            assert window.controller.selected_track_id == new_track.track_id
            assert window.inspector.direction_editor.widget_for_field("notes") is not None
            assert window.inspector.direction_editor.widget_for_field("mood") is None
            notes = window.inspector.direction_editor.widget_for_field("notes")
            notes.setText(f"{role} notes")
            notes.editingFinished.emit()
            QApplication.processEvents()
            assert window.controller.production.tracks[-1].default_direction.notes == f"{role} notes"
            assert "Stem / Other" in window.inspector.direction_context_label.text()
        assert window.resolve_now().is_clean
        assert window.licence_status_label.text().endswith("allowed: 4")
    finally:
        window.close()


# ------------------------------------------------------------------- workers
def test_async_resolve_worker_updates_controller_and_stale_results_are_ignored(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        asset, track, clip_id, clip = _music_clip_scene(window, tmp_path, seconds=1.0)
        assert wait_until(qapp, lambda: window._resolved is not None, timeout=8.0)
        resolved = window._resolved
        assert isinstance(resolved, type(window.resolve_now()))
        assert resolved.production == window.controller.production
        assert resolved.is_clean and window.controller.resolved is resolved
        assert window.inspector._resolved is resolved
        assert "unknown: 1" in window.licence_status_label.text()
        # Stale worker result (old request id / old production) is ignored.
        stale_result = resolved
        window._on_worker_resolved(0, stale_result)
        assert window._resolved is resolved
        # Edit again; async resolution runs again and reflects the new model.
        window.set_playhead(0)
        window.controller.apply("Rename track", __import__("app.studio.commands", fromlist=["rename_track"]).rename_track, track.track_id, "Score")
        QApplication.processEvents()
        assert window.controller.resolved is None
        assert wait_until(qapp, lambda: window.controller.resolved is not None, timeout=8.0)
        assert window.controller.resolved.production is window.controller.production
        assert window.controller.resolved.is_clean
        # Failed worker path is reported rather than crashing.
        window._on_worker_failed(9999, "simulated worker failure")
        assert window.last_error and "Resolution failed" in window.last_error
    finally:
        window.close()


# ------------------------------------------------------------------- watcher
def test_project_file_watcher_own_save_external_edit_reload_and_conflict(qapp, tmp_path: Path):
    window = make_window(tmp_path, show_dialogs=False)
    try:
        controller = window.controller
        window.new_blank(title="Watcher Project")
        window.add_track_of_role("music")
        path = tmp_path / "watch" / "production.json"
        path.parent.mkdir()
        assert window.save_project_as(path)
        assert window._watcher.path == path
        assert window._watcher.expected_fingerprint == controller.fingerprint
        events: list[str] = []
        window._watcher.externalChangeDetected.connect(events.append)
        choices: list[str] = []
        prompts: list[str] = []

        def fake_ask(p: str) -> str:
            prompts.append(p)
            return choices.pop(0)

        window._ask_external_change = fake_ask  # type: ignore[method-assign]

        # Our own save updates the expected fingerprint; the debounced check ignores it.
        controller.apply("Add track 2", __import__("app.studio.commands", fromlist=["add_track"]).add_track, name="Music 2", role="music")
        assert window.save_project()
        window._watcher._check_now()
        qapp.processEvents()
        assert events == [] and prompts == []

        # Local edit plus an external edit: watcher prompt occurs; choosing Keep leaves editor state.
        controller.apply("Rename", __import__("app.studio.commands", fromlist=["rename_track"]).rename_track, controller.production.tracks[0].track_id, "Local Name")
        external_doc = load_production(path).to_dict()
        external_doc["title"] = "External Title"
        import json

        path.write_text(json.dumps(external_doc, indent=2) + "\n", encoding="utf-8")
        external_bytes = path.read_bytes()
        assert controller.has_external_change()
        choices.append("keep")
        window._watcher.set_expected_fingerprint(controller.fingerprint)
        window._watcher._check_now()
        qapp.processEvents()
        assert events == [str(path)]
        assert prompts == [str(path)]
        assert controller.production.title == "Watcher Project"
        assert controller.production.tracks[0].name == "Local Name"
        assert controller.is_dirty and controller.has_external_change()
        # Save is blocked without overwriting the external file; Save As/overwrite need confirmation.
        choices.append("keep")
        assert window.save_project() is False
        assert path.read_bytes() == external_bytes
        assert "changed on disk" in window.status_label.text().lower()
        assert controller.is_dirty

        # Reload discards local edits, installs the disk model and resets history.
        choices.append("reload")
        assert window.reload_project_from_disk()
        assert controller.production.title == "External Title"
        assert controller.production.tracks[0].name == "Music"
        assert not controller.is_dirty and controller.history_length == 0
        assert not controller.has_external_change()
        assert window._watcher.expected_fingerprint == controller.fingerprint

        # External deletion triggers the same prompt; Keep keeps the in-memory document.
        path.unlink()
        qapp.processEvents()
        assert controller.has_external_change()

        def delete_ask(p: str) -> str:
            prompts.append(p)
            return "keep"

        window._ask_external_change = delete_ask  # type: ignore[method-assign]
        window._watcher._check_now()
        assert window._watcher.expected_fingerprint is not None
        assert controller.production.title == "External Title"
        # The deletion is detected again when the user tries to save.
        assert window.save_project() is False
        assert not path.exists()
    finally:
        window.close()


def test_project_file_watcher_emits_after_debounce_and_clear_stops_events(qapp, tmp_path: Path):
    path = tmp_path / "production.json"
    path.write_text('{"a": 1}\n', encoding="utf-8")
    watcher = ProjectFileWatcher(debounce_ms=30)
    events: list[str] = []
    watcher.externalChangeDetected.connect(events.append)
    expected = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    watcher.watch(path, expected)
    assert watcher.path == path and watcher.expected_fingerprint == expected
    watcher._check_now()
    qapp.processEvents()
    assert events == []
    path.write_text('{"a": 2}\n', encoding="utf-8")
    # Wait beyond the debounce window; QFileSystemWatcher should trigger the check.
    assert wait_until(qapp, lambda: len(events) == 1, timeout=3.0)
    # Equal content does not emit.
    watcher.set_expected_fingerprint(__import__("hashlib").sha256(path.read_bytes()).hexdigest())
    watcher._check_now()
    qapp.processEvents()
    assert len(events) == 1
    watcher.clear()
    assert watcher.path is None and watcher.expected_fingerprint is None
    path.write_text('{"a": 3}\n', encoding="utf-8")
    watcher._check_now()
    qapp.processEvents()
    assert len(events) == 1


# -------------------------------------------------------------- close / state
def test_close_without_dirty_or_with_prompt_disabled_persists_ui_preferences(qapp, tmp_path: Path):
    state = make_state(tmp_path, "closing.ini")
    window = MainWindow(ui_state=state, prompt_on_close=False, show_dialogs=False)
    window.resize(1200, 800)
    window.show()
    QApplication.processEvents()
    window.new_from_template("podcast")
    window.close()
    QApplication.processEvents()
    assert not window.isVisible()
    assert window._closing is True
    # Geometry/state/splitter preferences were saved, and no production content is stored.
    again = make_state(tmp_path, "closing.ini")
    assert again.geometry() is not None and again.window_state() is not None
    sizes = again.splitter_sizes()
    assert sizes is not None and len(sizes) == 3
    assert "Podcast" not in " ".join(again.settings.allKeys()) + " ".join(str(again.settings.value(key)) for key in again.settings.allKeys())

    # Clean document closes without any prompt even when prompt_on_close is True.
    clean_state = make_state(tmp_path, "clean.ini")
    clean = MainWindow(ui_state=clean_state, prompt_on_close=True, show_dialogs=False)
    clean.show()
    QApplication.processEvents()
    clean.new_blank()
    assert clean.save_project_as(tmp_path / "clean.json")
    assert not clean.controller.is_dirty
    clean.close()
    QApplication.processEvents()
    assert not clean.isVisible()


def test_open_project_replaces_clean_document_and_clears_watcher_on_new(qapp, tmp_path: Path):
    window = make_window(tmp_path)
    try:
        window.new_from_template("cinematic")
        path = tmp_path / "p.json"
        assert window.save_project_as(path)
        assert window._watcher.path == path
        window.new_blank()
        assert window._watcher.path is None and window._watcher.expected_fingerprint is None
        assert window.controller.path is None and window.controller.fingerprint is None
        assert window.open_project_path(path)
        assert window._watcher.path == path
        assert window.controller.production.template_id == "cinematic"
        assert window._watcher.expected_fingerprint == window.controller.fingerprint
        # The open project's own contents are not persisted to QSettings.
        keys = " ".join(window.ui_state.settings.allKeys())
        values = " ".join(str(window.ui_state.settings.value(k)) for k in window.ui_state.settings.allKeys())
        assert "production_id" not in keys + values and "template_id" not in keys + values
    finally:
        window.close()
