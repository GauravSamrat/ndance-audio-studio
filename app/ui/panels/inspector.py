"""Inspector panel: project, track, clip, licence facts and Creative Direction."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...production import (
    MAX_DURATION_FRAMES,
    Production,
    format_timecode,
    frames_to_seconds,
)
from ...studio import StudioController
from ...studio.commands import (
    CommandError,
    delete_clip,
    set_clip_direction,
    set_clip_fades,
    set_clip_gain_db,
    set_clip_pan,
    set_master_gain_db,
    set_project_duration,
    set_title,
    set_track_default_direction,
    set_track_gain_db,
    set_track_mute,
    set_track_pan,
    set_track_solo,
    rename_track,
)
from ..binding import format_seconds_text, parse_seconds_text
from ..widgets.direction_editor import DirectionEditor

DIRECTION_HELPER_TEXT = (
    "Saved creative notes for this project. They do not generate audio or change preview/export."
)

_ROLE_KIND_LABEL = {
    "music": "Music",
    "narration": "Narration",
    "ambient": "Ambience",
    "sfx": "SFX",
    "stem": "Stem / Other",
    "other": "Stem / Other",
}


class InspectorPanel(QWidget):
    errorRaised = Signal(str)

    def __init__(self, controller: StudioController | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        self._controller = controller
        self._updating = False
        self._production: Production | None = None
        self._resolved: Any = None
        self._track_id: str | None = None
        self._clip_id: str | None = None
        self._direction_context: tuple | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("InspectorContent")
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(10)
        scroll.setWidget(content)

        self._build_project_group()
        self._build_track_group()
        self._build_clip_group()
        self._build_direction_group()
        self._layout.addStretch(1)

        self.refresh(None)

    # ------------------------------------------------------------------ build
    def _build_project_group(self) -> None:
        self.project_group = QGroupBox("Project")
        form = QFormLayout(self.project_group)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Project title")
        self.title_edit.editingFinished.connect(self._commit_title)
        form.addRow("Title", self.title_edit)

        self.duration_edit = QLineEdit()
        self.duration_edit.setToolTip(
            "Project duration shown in seconds. Stored canonically as integer 44,100 Hz frames."
        )
        self.duration_edit.editingFinished.connect(self._commit_duration)
        form.addRow("Duration (s)", self.duration_edit)

        self.duration_frames_label = QLabel("—")
        self.duration_frames_label.setObjectName("Muted")
        form.addRow("Frames", self.duration_frames_label)

        self.master_gain_spin = self._gain_spin()
        self.master_gain_spin.valueChanged.connect(self._commit_master_gain)
        form.addRow("Master gain", self.master_gain_spin)
        self._layout.addWidget(self.project_group)

    def _build_track_group(self) -> None:
        self.track_group = QGroupBox("Track")
        form = QFormLayout(self.track_group)
        self.no_track_label = QLabel("Select a track to edit its defaults.")
        self.no_track_label.setObjectName("Muted")
        self.no_track_label.setWordWrap(True)
        form.addRow(self.no_track_label)

        self.track_name_edit = QLineEdit()
        self.track_name_edit.editingFinished.connect(self._commit_track_name)
        form.addRow("Name", self.track_name_edit)

        self.track_meta_label = QLabel("—")
        self.track_meta_label.setObjectName("Muted")
        form.addRow("Role", self.track_meta_label)

        self.track_gain_spin = self._gain_spin()
        self.track_gain_spin.valueChanged.connect(self._commit_track_gain)
        form.addRow("Gain", self.track_gain_spin)

        self.track_pan_spin = self._pan_spin()
        self.track_pan_spin.valueChanged.connect(self._commit_track_pan)
        form.addRow("Pan", self.track_pan_spin)

        checks = QHBoxLayout()
        self.track_mute_check = QCheckBox("Mute")
        self.track_mute_check.toggled.connect(self._commit_track_mute)
        self.track_solo_check = QCheckBox("Solo")
        self.track_solo_check.toggled.connect(self._commit_track_solo)
        checks.addWidget(self.track_mute_check)
        checks.addWidget(self.track_solo_check)
        checks.addStretch(1)
        form.addRow("Mix", checks)
        self._layout.addWidget(self.track_group)

        self._track_edit_widgets = (
            self.track_name_edit,
            self.track_gain_spin,
            self.track_pan_spin,
            self.track_mute_check,
            self.track_solo_check,
        )

    def _build_clip_group(self) -> None:
        self.clip_group = QGroupBox("Clip")
        form = QFormLayout(self.clip_group)
        self.no_clip_label = QLabel("Select a clip on the timeline to inspect it.")
        self.no_clip_label.setObjectName("Muted")
        self.no_clip_label.setWordWrap(True)
        form.addRow(self.no_clip_label)

        self.asset_id_label = QLabel("—")
        self.asset_id_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Asset ID", self.asset_id_label)

        self.filename_label = QLabel("—")
        self.filename_label.setWordWrap(True)
        form.addRow("Filename", self.filename_label)

        self.provider_label = QLabel("—")
        self.provider_label.setWordWrap(True)
        form.addRow("Provider", self.provider_label)

        self.model_label = QLabel("—")
        self.model_label.setWordWrap(True)
        form.addRow("Model", self.model_label)

        self.facts_label = QLabel("—")
        self.facts_label.setWordWrap(True)
        form.addRow("Audio facts", self.facts_label)

        self.checksum_label = QLabel("—")
        self.checksum_label.setObjectName("Muted")
        self.checksum_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Checksum", self.checksum_label)

        self.status_label = QLabel("—")
        self.status_label.setWordWrap(True)
        form.addRow("Status", self.status_label)

        self.licence_badge_label = QLabel("—")
        self.licence_badge_label.setWordWrap(True)
        form.addRow("Licence", self.licence_badge_label)

        self.licence_notes_label = QLabel("—")
        self.licence_notes_label.setObjectName("Muted")
        self.licence_notes_label.setWordWrap(True)
        form.addRow("Licence notes", self.licence_notes_label)

        self.attribution_label = QLabel("—")
        self.attribution_label.setObjectName("Muted")
        self.attribution_label.setWordWrap(True)
        form.addRow("Attribution", self.attribution_label)

        self.timing_label = QLabel("—")
        self.timing_label.setWordWrap(True)
        form.addRow("Timing", self.timing_label)

        self.source_label = QLabel("—")
        self.source_label.setWordWrap(True)
        form.addRow("Source range", self.source_label)

        self.clip_gain_spin = self._gain_spin()
        self.clip_gain_spin.valueChanged.connect(self._commit_clip_gain)
        form.addRow("Clip gain", self.clip_gain_spin)

        self.clip_pan_spin = self._pan_spin()
        self.clip_pan_spin.valueChanged.connect(self._commit_clip_pan)
        form.addRow("Clip pan", self.clip_pan_spin)

        self.fade_in_edit = QLineEdit()
        self.fade_in_edit.setToolTip("Fade-in length in seconds; stored as integer frames.")
        self.fade_in_edit.editingFinished.connect(self._commit_fades)
        form.addRow("Fade in (s)", self.fade_in_edit)

        self.fade_out_edit = QLineEdit()
        self.fade_out_edit.setToolTip("Fade-out length in seconds; stored as integer frames.")
        self.fade_out_edit.editingFinished.connect(self._commit_fades)
        form.addRow("Fade out (s)", self.fade_out_edit)

        self.delete_clip_button = QPushButton("Delete Clip")
        self.delete_clip_button.clicked.connect(self._delete_clip)
        form.addRow(self.delete_clip_button)
        self._layout.addWidget(self.clip_group)

        self._clip_edit_widgets = (
            self.clip_gain_spin,
            self.clip_pan_spin,
            self.fade_in_edit,
            self.fade_out_edit,
            self.delete_clip_button,
        )

    def _build_direction_group(self) -> None:
        self.direction_group = QGroupBox("Creative Direction")
        layout = QVBoxLayout(self.direction_group)
        layout.setContentsMargins(10, 14, 10, 10)
        layout.setSpacing(6)

        self.direction_heading = QLabel("Creative Direction")
        self.direction_heading.setObjectName("SectionHeading")
        layout.addWidget(self.direction_heading)

        self.direction_helper_label = QLabel(DIRECTION_HELPER_TEXT)
        self.direction_helper_label.setObjectName("HelperText")
        self.direction_helper_label.setWordWrap(True)
        layout.addWidget(self.direction_helper_label)

        self.direction_context_label = QLabel("Select a track or clip.")
        self.direction_context_label.setObjectName("Muted")
        self.direction_context_label.setWordWrap(True)
        layout.addWidget(self.direction_context_label)

        self.direction_editor = DirectionEditor()
        self.direction_editor.directionChanged.connect(self._direction_edited)
        self.direction_editor.validationFailed.connect(self._direction_invalid)
        layout.addWidget(self.direction_editor)
        self._layout.addWidget(self.direction_group)

    def _gain_spin(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(-60.0, 12.0)
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setSuffix(" dB")
        spin.setKeyboardTracking(False)
        return spin

    def _pan_spin(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(-1.0, 1.0)
        spin.setDecimals(2)
        spin.setSingleStep(0.05)
        spin.setKeyboardTracking(False)
        return spin

    # --------------------------------------------------------------- controller
    def set_controller(self, controller: StudioController | None) -> None:
        self._controller = controller

    def refresh(
        self,
        production: Production | None,
        *,
        resolved: Any = None,
        selected_track_id: str | None = None,
        selected_clip_id: str | None = None,
    ) -> None:
        self._updating = True
        try:
            self._production = production
            self._resolved = resolved
            self._track_id = selected_track_id
            self._clip_id = selected_clip_id
            self.project_group.setEnabled(production is not None)
            if production is None:
                self.title_edit.clear()
                self.duration_edit.clear()
                self.duration_frames_label.setText("—")
                self.master_gain_spin.setValue(0.0)
                self._refresh_track(None)
                self._refresh_clip(None)
                self._refresh_direction(None, None, None)
                return
            self.title_edit.setText(production.title)
            self.duration_edit.setText(format_seconds_text(production.duration_frames, decimals=3))
            self.duration_frames_label.setText(
                f"{production.duration_frames:,} frames ({format_timecode(production.duration_frames)})"
            )
            self.master_gain_spin.setValue(production.settings.master_gain_db)
            track = production.find_track(selected_track_id) if selected_track_id else None
            found = production.find_clip(selected_clip_id) if selected_clip_id else None
            if found is not None:
                track, clip = found
            else:
                clip = None
            self._refresh_track(track)
            self._refresh_clip(found)
            self._refresh_direction(production, track, clip)
        finally:
            self._updating = False

    def _set_label_style(self, label: QLabel, object_name: str) -> None:
        label.setObjectName(object_name)
        style = label.style()
        if style is not None:
            style.unpolish(label)
            style.polish(label)

    def _refresh_track(self, track) -> None:
        has_track = track is not None
        self.no_track_label.setVisible(not has_track)
        for widget in self._track_edit_widgets:
            widget.setVisible(has_track)
            widget.setEnabled(has_track)
        if not has_track:
            self.track_name_edit.clear()
            self.track_meta_label.setText("—")
            self.track_mute_check.setChecked(False)
            self.track_solo_check.setChecked(False)
            return
        self.track_name_edit.setText(track.name)
        self.track_meta_label.setText(f"{track.role} · {_ROLE_KIND_LABEL.get(track.role, track.role)}")
        self.track_gain_spin.setValue(track.gain_db)
        self.track_pan_spin.setValue(track.pan)
        self.track_mute_check.setChecked(track.mute)
        self.track_solo_check.setChecked(track.solo)

    def _refresh_clip(self, found: tuple | None) -> None:
        has_clip = found is not None
        self.no_clip_label.setVisible(not has_clip)
        for widget in self._clip_edit_widgets:
            widget.setVisible(has_clip)
            widget.setEnabled(has_clip)
        for label in (
            self.asset_id_label,
            self.filename_label,
            self.provider_label,
            self.model_label,
            self.facts_label,
            self.checksum_label,
            self.status_label,
            self.licence_badge_label,
            self.licence_notes_label,
            self.attribution_label,
            self.timing_label,
            self.source_label,
        ):
            label.setVisible(has_clip)
        if not has_clip:
            return
        track, clip = found
        self.asset_id_label.setText(clip.asset_id)
        self.checksum_label.setText(f"sha256 {clip.asset_sha256[:16]}…")

        resolved_clip = None
        if self._resolved is not None:
            resolved_clip = self._resolved.clip(clip.clip_id)
        asset = None if resolved_clip is None else resolved_clip.asset
        if asset is not None:
            self.filename_label.setText(asset.filename or "—")
            self.provider_label.setText(f"{asset.provider} ({asset.source_kind})")
            self.model_label.setText(
                " — ".join(part for part in (asset.model_name, asset.model_version) if part) or "Not applicable (manual import)"
            )
        else:
            self.filename_label.setText("Unavailable — asset is unresolved in the current library.")
            self.provider_label.setText("—")
            self.model_label.setText("—")

        if resolved_clip is not None and resolved_clip.audio_info is not None:
            info = resolved_clip.audio_info
            self.facts_label.setText(
                f"{info.sample_rate:,} Hz · {info.channels} ch · {info.frames:,} native frames "
                f"({info.duration_seconds:.3f} s) · {info.format}\n"
                f"Canonical length: {resolved_clip.canonical_source_frames:,} frames @ 44,100 Hz"
            )
        else:
            self.facts_label.setText("Not probed (clip unresolved).")

        if resolved_clip is None:
            self.status_label.setText("Not resolved yet.")
            self._set_label_style(self.status_label, "Muted")
        elif resolved_clip.ok:
            self.status_label.setText("Resolved — verification passed.")
            self._set_label_style(self.status_label, "AccentBadge")
        else:
            reasons = "\n".join(f"[{problem.code}] {problem.message}" for problem in resolved_clip.problems)
            self.status_label.setText("Unresolved — blocks preview and export:\n" + reasons)
            self._set_label_style(self.status_label, "DangerBadge")

        entry = None
        if self._resolved is not None and self._resolved.licence is not None:
            for candidate in self._resolved.licence.entries:
                if candidate.asset_id == clip.asset_id:
                    entry = candidate
                    break
        if entry is None:
            self.licence_badge_label.setText("Licence not cleared (asset unresolved)")
            self._set_label_style(self.licence_badge_label, "DangerBadge")
            self.licence_notes_label.setText("—")
            self.attribution_label.setText("—")
        else:
            badge = entry.badge_text
            if entry.licence is not None and entry.licence.name and entry.licence.name != "unknown":
                badge = f"{badge} · {entry.licence.name}"
            self.licence_badge_label.setText(badge)
            style = {
                "allowed": "AccentBadge",
                "conditional": "AccentBadge",
                "unknown": "AccentBadge",
                "not_allowed": "DangerBadge",
                "unresolved": "DangerBadge",
            }[entry.commercial_use]
            self._set_label_style(self.licence_badge_label, style)
            notes = entry.licence.commercial_use_notes if entry.licence is not None else None
            self.licence_notes_label.setText(notes or "—")
            attribution = entry.attribution_text if entry.attribution_required else None
            self.attribution_label.setText(attribution or "Not required / not recorded")

        self.timing_label.setText(
            f"Start {format_timecode(clip.timeline_start_frame)} ({clip.timeline_start_frame:,} frames)\n"
            f"End {format_timecode(clip.timeline_end_frame)} ({clip.timeline_end_frame:,} frames)\n"
            f"Length {clip.clip_frames / 44_100:.3f} s ({clip.clip_frames:,} frames)"
        )
        self.source_label.setText(
            f"In {clip.source_in_frame:,} · Out {clip.source_out_frame:,} frames\n"
            f"Asset type must match track role '{track.role}'"
        )
        self.clip_gain_spin.setValue(clip.gain_db)
        self.clip_pan_spin.setValue(clip.pan)
        self.fade_in_edit.setText(format_seconds_text(clip.fade_in_frames, decimals=3))
        self.fade_out_edit.setText(format_seconds_text(clip.fade_out_frames, decimals=3))

    def _refresh_direction(self, production, track, clip) -> None:
        if production is None or (track is None and clip is None):
            self._direction_context = None
            self.direction_context_label.setText("Select a track or clip.")
            self.direction_editor.set_direction(None)
            self.direction_editor.setEnabled(False)
            return
        if clip is not None and track is not None:
            context = ("clip", clip.clip_id)
            direction = clip.direction
            role = track.role
            scope_text = f"Editing clip direction · {_ROLE_KIND_LABEL.get(role, role)}"
        else:
            context = ("track", track.track_id)
            direction = track.default_direction
            role = track.role
            scope_text = f"Editing track default direction · {_ROLE_KIND_LABEL.get(role, role)}"
        self.direction_editor.setEnabled(True)
        self.direction_context_label.setText(
            scope_text + (" — new clips copy the track default." if context[0] == "track" else "")
        )
        if self._direction_context != context or self.direction_editor.direction != direction:
            self.direction_editor.set_direction(direction)
        self._direction_context = context

    # ------------------------------------------------------------------ commits
    def _apply(self, label: str, command, *args, **kwargs) -> bool:
        controller = self._controller
        if controller is None or controller.production is None:
            return False
        try:
            controller.apply(label, command, *args, **kwargs)
            return True
        except (CommandError, Exception) as exc:  # ValueError/ProductionError etc.
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            self.errorRaised.emit(str(exc))
            self._refresh_from_controller()
            return False

    def _refresh_from_controller(self) -> None:
        controller = self._controller
        if controller is None:
            return
        kwargs: dict[str, Any] = {}
        if hasattr(controller, "resolved"):
            kwargs["resolved"] = controller.resolved
        self.refresh(
            controller.production,
            selected_track_id=controller.selected_track_id,
            selected_clip_id=controller.selected_clip_id,
            **kwargs,
        )

    def _commit_title(self) -> None:
        if self._updating or self._production is None:
            return
        text = self.title_edit.text()
        if text == self._production.title:
            return
        self._apply("Rename project", set_title, text)

    def _commit_duration(self) -> None:
        if self._updating or self._production is None:
            return
        try:
            frames = parse_seconds_text(
                self.duration_edit.text(), allow_zero=False, maximum_frames=MAX_DURATION_FRAMES
            )
        except Exception as exc:
            self.errorRaised.emit(str(exc))
            self._refresh_from_controller()
            return
        if frames == self._production.duration_frames:
            self._refresh_from_controller()
            return
        self._apply("Set project duration", set_project_duration, frames)

    def _commit_master_gain(self, value: float) -> None:
        if self._updating or self._production is None:
            return
        if abs(self._production.settings.master_gain_db - value) < 1e-9:
            return
        self._apply("Set master gain", set_master_gain_db, float(value))

    def _commit_track_name(self) -> None:
        if self._updating or self._production is None or self._track_id is None:
            return
        track = self._production.find_track(self._track_id)
        text = self.track_name_edit.text()
        if track is None or text == track.name:
            return
        self._apply("Rename track", rename_track, self._track_id, text)

    def _commit_track_gain(self, value: float) -> None:
        if self._updating or self._production is None or self._track_id is None:
            return
        track = self._production.find_track(self._track_id)
        if track is None or abs(track.gain_db - value) < 1e-9:
            return
        self._apply("Set track gain", set_track_gain_db, self._track_id, float(value))

    def _commit_track_pan(self, value: float) -> None:
        if self._updating or self._production is None or self._track_id is None:
            return
        track = self._production.find_track(self._track_id)
        if track is None or abs(track.pan - value) < 1e-9:
            return
        self._apply("Set track pan", set_track_pan, self._track_id, float(value))

    def _commit_track_mute(self, checked: bool) -> None:
        if self._updating or self._production is None or self._track_id is None:
            return
        track = self._production.find_track(self._track_id)
        if track is None or track.mute == checked:
            return
        self._apply("Mute track" if checked else "Unmute track", set_track_mute, self._track_id, bool(checked))

    def _commit_track_solo(self, checked: bool) -> None:
        if self._updating or self._production is None or self._track_id is None:
            return
        track = self._production.find_track(self._track_id)
        if track is None or track.solo == checked:
            return
        self._apply("Solo track" if checked else "Unsolo track", set_track_solo, self._track_id, bool(checked))

    def _commit_clip_gain(self, value: float) -> None:
        if self._updating or self._production is None or self._clip_id is None:
            return
        found = self._production.find_clip(self._clip_id)
        if found is None or abs(found[1].gain_db - value) < 1e-9:
            return
        self._apply("Set clip gain", set_clip_gain_db, self._clip_id, float(value))

    def _commit_clip_pan(self, value: float) -> None:
        if self._updating or self._production is None or self._clip_id is None:
            return
        found = self._production.find_clip(self._clip_id)
        if found is None or abs(found[1].pan - value) < 1e-9:
            return
        self._apply("Set clip pan", set_clip_pan, self._clip_id, float(value))

    def _commit_fades(self) -> None:
        if self._updating or self._production is None or self._clip_id is None:
            return
        found = self._production.find_clip(self._clip_id)
        if found is None:
            return
        clip = found[1]
        try:
            fade_in = parse_seconds_text(self.fade_in_edit.text(), allow_zero=True)
            fade_out = parse_seconds_text(self.fade_out_edit.text(), allow_zero=True)
        except Exception as exc:
            self.errorRaised.emit(str(exc))
            self._refresh_from_controller()
            return
        if fade_in == clip.fade_in_frames and fade_out == clip.fade_out_frames:
            return
        self._apply(
            "Set clip fades",
            set_clip_fades,
            self._clip_id,
            fade_in_frames=fade_in,
            fade_out_frames=fade_out,
        )

    def _delete_clip(self) -> None:
        if self._updating or self._clip_id is None:
            return
        self._apply("Delete clip", delete_clip, self._clip_id)

    def _direction_edited(self, direction) -> None:
        if self._updating or self._controller is None:
            return
        context = self._direction_context
        if context is None:
            return
        scope, target_id = context
        if scope == "clip":
            self._apply("Edit clip direction", set_clip_direction, target_id, direction)
        else:
            self._apply("Edit track default direction", set_track_default_direction, target_id, direction)

    def _direction_invalid(self, message: str) -> None:
        self.errorRaised.emit(message)


__all__ = ["InspectorPanel", "DIRECTION_HELPER_TEXT"]
