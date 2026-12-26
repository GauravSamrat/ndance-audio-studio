"""Small dialogs for the M2A Studio shell."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core.constants import ASSET_TYPES


class ImportAudioDialog(QDialog):
    """Collect a local audio path and asset type; M1 importer does the work."""

    def __init__(self, parent=None, *, initial_dir: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import Audio")
        self.setModal(True)
        self._initial_dir = initial_dir or ""
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Import a WAV, FLAC, OGG or MP3 file into the selected library.\n"
            "The M1 importer verifies the audio and uses the conservative "
            "unknown licence default; licence facts are never guessed."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Path to an audio file")
        self.browse_button = QPushButton("Browse…")
        self.browse_button.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse_button)
        form.addRow("Audio file", path_row)

        self.asset_type_combo = QComboBox()
        self.asset_type_combo.addItems(list(ASSET_TYPES))
        self.asset_type_combo.setCurrentText("music")
        form.addRow("Asset type", self.asset_type_combo)
        layout.addLayout(form)

        self.note_label = QLabel(
            "Same validation, duplicate checks and transactional import as the M1 library."
        )
        self.note_label.setObjectName("Muted")
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Import")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.path_edit.textChanged.connect(self._update_ok)
        self._update_ok()

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Audio File",
            self._initial_dir,
            "Audio files (*.wav *.flac *.ogg *.mp3);;All files (*.*)",
        )
        if path:
            self.path_edit.setText(path)

    def _update_ok(self) -> None:
        text = self.path_edit.text().strip()
        self.ok_button.setEnabled(bool(text) and Path(text).is_file())

    def source_path(self) -> Path:
        return Path(self.path_edit.text().strip())

    def asset_type(self) -> str:
        return self.asset_type_combo.currentText()

    def set_source_path(self, path: str | Path) -> None:
        self.path_edit.setText(str(path))

    def accept(self) -> None:
        if not self.source_path().is_file():
            self.note_label.setText("Choose an existing audio file first.")
            return
        super().accept()


__all__ = ["ImportAudioDialog"]
_ = Qt
