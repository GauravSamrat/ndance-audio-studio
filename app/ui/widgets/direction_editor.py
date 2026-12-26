"""Reusable editor for tagged Creative Direction blocks."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QLabel, QLineEdit, QWidget

from ...production import DIRECTION_FIELD_SPECS, DirectionFieldSpec, ProductionError
from ...production.direction import direction_kind_for_role

_LABELS = {
    "mood": "Mood",
    "energy": "Energy (0–100)",
    "tempo_bpm": "Tempo (BPM)",
    "instrumentation": "Instrumentation",
    "vocals": "Vocals",
    "notes": "Notes",
    "script": "Script",
    "tone": "Tone",
    "language": "Language",
    "voice_preference": "Voice preference",
    "pace": "Pace",
    "pronunciation_notes": "Pronunciation notes",
    "environment": "Environment",
    "time_of_day": "Time of day",
    "weather": "Weather",
    "intensity": "Intensity (0–100)",
    "elements": "Elements",
    "seamless": "Seamless",
    "description": "Description",
    "duration_hint_seconds": "Duration hint (s, creative note)",
}


class DirectionEditor(QWidget):
    """Edit one direction block. Emits a complete validated replacement block."""

    directionChanged = Signal(object)
    validationFailed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layout = QFormLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._direction: Any = None
        self._widgets: dict[str, QWidget] = {}
        self._updating = False

    @property
    def direction(self) -> Any:
        return self._direction

    def widget_for_field(self, name: str) -> QWidget | None:
        return self._widgets.get(name)

    def _clear(self) -> None:
        while self._layout.rowCount():
            row = self._layout.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                widget = None if item is None else item.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()
        self._widgets.clear()

    def set_direction(self, direction: Any) -> None:
        self._updating = True
        try:
            self._clear()
            self._direction = direction
            if direction is None:
                return
            kind = direction.kind
            specs = DIRECTION_FIELD_SPECS[kind]
            for spec in specs:
                widget = self._make_widget(spec)
                label = QLabel(_LABELS.get(spec.name, spec.name.replace("_", " ").title()))
                label.setObjectName("Muted")
                self._layout.addRow(label, widget)
                self._widgets[spec.name] = widget
                self._load_widget(spec, widget, getattr(direction, spec.name))
                self._connect(spec, widget)
        finally:
            self._updating = False

    def _make_widget(self, spec: DirectionFieldSpec) -> QWidget:
        if spec.value_type in ("text", "tags", "int", "number"):
            edit = QLineEdit()
            if spec.value_type == "tags":
                edit.setPlaceholderText("Comma-separated tags")
            elif spec.value_type in ("int", "number"):
                edit.setPlaceholderText("Unset")
            else:
                edit.setPlaceholderText("Unset")
            if spec.value_type == "text" and spec.max_length:
                edit.setMaxLength(spec.max_length)
            return edit
        combo = QComboBox()
        if spec.value_type == "choice":
            combo.addItem("Unset", None)
            for choice in spec.choices:
                combo.addItem(choice, choice)
        elif spec.value_type == "bool":
            combo.addItem("Unset", None)
            combo.addItem("Yes", True)
            combo.addItem("No", False)
        return combo

    def _load_widget(self, spec: DirectionFieldSpec, widget: QWidget, value: Any) -> None:
        if isinstance(widget, QLineEdit):
            if spec.value_type == "tags":
                text = ", ".join(value or ())
            elif value is None:
                text = ""
            else:
                text = str(value)
            widget.setText(text)
            widget.setCursorPosition(0)
        elif isinstance(widget, QComboBox):
            index = widget.findData(value)
            widget.setCurrentIndex(index if index >= 0 else 0)

    def _connect(self, spec: DirectionFieldSpec, widget: QWidget) -> None:
        if isinstance(widget, QLineEdit):
            widget.editingFinished.connect(lambda s=spec, w=widget: self._commit(s, w))
        elif isinstance(widget, QComboBox):
            widget.currentIndexChanged.connect(lambda _i, s=spec, w=widget: self._commit(s, w))

    def _parse(self, spec: DirectionFieldSpec, widget: QWidget) -> Any:
        if isinstance(widget, QComboBox):
            return widget.currentData()
        assert isinstance(widget, QLineEdit)
        text = widget.text()
        if spec.value_type == "tags":
            parts = [part.strip() for part in text.split(",")]
            return tuple(part for part in parts if part)
        if text.strip() == "":
            return None
        if spec.value_type == "int":
            try:
                return int(text.strip())
            except ValueError as exc:
                raise ValueError("Enter a whole number or leave unset.") from exc
        if spec.value_type == "number":
            try:
                return float(text.strip())
            except ValueError as exc:
                raise ValueError("Enter a number or leave unset.") from exc
        return text

    def _commit(self, spec: DirectionFieldSpec, widget: QWidget) -> None:
        if self._updating or self._direction is None:
            return
        try:
            value = self._parse(spec, widget)
            updated = replace(self._direction, **{spec.name: value})
        except (ValueError, ProductionError) as exc:
            self.validationFailed.emit(str(exc))
            self.set_direction(self._direction)
            return
        self._direction = updated
        self._updating = True
        try:
            self._load_widget(spec, widget, getattr(updated, spec.name))
        finally:
            self._updating = False
        self.directionChanged.emit(updated)


__all__ = ["DirectionEditor", "direction_kind_for_role"]
