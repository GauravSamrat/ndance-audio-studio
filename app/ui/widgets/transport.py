"""Transport bar. Playback controls stay disabled until M2B."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

from ...production.timing import format_timecode
from ..theme import COLORS, make_icon


class TransportBar(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TransportBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        self.play_button = QToolButton()
        self.play_button.setText("Play")
        self.play_button.setIcon(make_icon("play", COLORS["success"]))
        self.play_button.setToolTip("Audio preview playback arrives in M2B.")
        self.play_button.setEnabled(False)
        layout.addWidget(self.play_button)

        self.stop_button = QToolButton()
        self.stop_button.setText("Stop")
        self.stop_button.setIcon(make_icon("stop", COLORS["danger"]))
        self.stop_button.setToolTip("Audio preview playback arrives in M2B.")
        self.stop_button.setEnabled(False)
        layout.addWidget(self.stop_button)

        layout.addSpacing(12)
        self.time_label = QLabel("00:00.000")
        self.time_label.setObjectName("AccentBadge")
        self.time_label.setMinimumWidth(90)
        layout.addWidget(self.time_label)
        self.duration_label = QLabel("/ 00:00.000")
        self.duration_label.setObjectName("Muted")
        layout.addWidget(self.duration_label)

        layout.addStretch(1)
        self.mode_label = QLabel("Editor foundation — preview and rendering arrive in M2B")
        self.mode_label.setObjectName("Muted")
        self.mode_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.mode_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.mode_label)

    def set_position(self, frames: int, duration_frames: int) -> None:
        self.time_label.setText(format_timecode(frames))
        self.duration_label.setText("/ " + format_timecode(duration_frames))


__all__ = ["TransportBar"]
