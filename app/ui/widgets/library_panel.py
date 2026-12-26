"""Asset library panel: manifest-only rows, filtering, explicit import and drag MIME."""

from __future__ import annotations

import json
from typing import Callable, Sequence

from PySide6.QtCore import QByteArray, QMimeData, Qt, Signal
from PySide6.QtGui import QColor, QDrag
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.constants import ASSET_TYPES
from ...project.manifest import AudioAsset
from ...studio.licence import BADGE_TEXT
from ..theme import LICENCE_COLORS, ROLE_COLORS, make_icon

ASSET_MIME_TYPE = "application/x-abundance-sound-studio-asset"


class AssetListWidget(QListWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.payload_provider: Callable[[str], dict | None] | None = None
        self.setDragEnabled(True)
        self.setDragDropMode(QListWidget.DragDropMode.DragOnly)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)

    def startDrag(self, supportedActions) -> None:  # noqa: N802 - Qt API
        item = self.currentItem()
        if item is None or self.payload_provider is None:
            return
        asset_id = item.data(Qt.ItemDataRole.UserRole)
        payload = self.payload_provider(str(asset_id))
        if not payload:
            return
        mime = QMimeData()
        mime.setData(
            ASSET_MIME_TYPE,
            QByteArray(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
        )
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class LibraryPanel(QWidget):
    addRequested = Signal(str)
    importRequested = Signal()
    refreshRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        self._assets: tuple[AudioAsset, ...] = ()
        self._by_id: dict[str, AudioAsset] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header = QHBoxLayout()
        heading = QLabel("Asset Library")
        heading.setObjectName("SectionHeading")
        header.addWidget(heading)
        header.addStretch(1)
        self.count_label = QLabel("0 assets")
        self.count_label.setObjectName("Muted")
        header.addWidget(self.count_label)
        layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search library…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild)
        layout.addWidget(self.search_edit)

        self.role_combo = QComboBox()
        self.role_combo.addItem("All roles", "")
        for role in ASSET_TYPES:
            self.role_combo.addItem(role.capitalize(), role)
        self.role_combo.currentIndexChanged.connect(self._rebuild)
        layout.addWidget(self.role_combo)

        self.asset_list = AssetListWidget()
        self.asset_list.payload_provider = self._drag_payload
        self.asset_list.itemSelectionChanged.connect(self._update_buttons)
        self.asset_list.itemDoubleClicked.connect(self._on_double_clicked)
        layout.addWidget(self.asset_list, 1)

        self.status_label = QLabel("No library selected.")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        buttons = QHBoxLayout()
        self.import_button = QPushButton("Import Audio…")
        self.import_button.setIcon(make_icon("import"))
        self.import_button.clicked.connect(self.importRequested.emit)
        buttons.addWidget(self.import_button)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refreshRequested.emit)
        buttons.addWidget(self.refresh_button)
        layout.addLayout(buttons)

        self.add_button = QPushButton("Add to Selected Track")
        self.add_button.setIcon(make_icon("add", "#16191e"))
        self.add_button.clicked.connect(self._emit_add)
        self.add_button.setEnabled(False)
        layout.addWidget(self.add_button)

    def _drag_payload(self, asset_id: str) -> dict | None:
        asset = self._by_id.get(asset_id)
        if asset is None or not asset.has_audio_file or asset.checksum is None:
            return None
        return {
            "asset_id": asset.asset_id,
            "asset_sha256": asset.checksum.value,
            "asset_type": asset.asset_type,
        }

    def set_assets(
        self,
        assets: Sequence[AudioAsset],
        *,
        library_available: bool,
        status: str = "",
    ) -> None:
        self._assets = tuple(assets)
        self._by_id = {asset.asset_id: asset for asset in self._assets}
        self.status_label.setText(
            status
            if status
            else ("Library ready (manifest read-only)." if library_available else "No library selected.")
        )
        self.import_button.setEnabled(library_available)
        self.refresh_button.setEnabled(library_available)
        self._rebuild()

    @property
    def assets(self) -> tuple[AudioAsset, ...]:
        return self._assets

    def _matches(self, asset: AudioAsset, query: str, role: str) -> bool:
        if role and asset.asset_type != role:
            return False
        if not query:
            return True
        haystack = " ".join(
            part
            for part in (
                asset.asset_id,
                asset.filename or "",
                asset.asset_type,
                asset.provider,
                asset.model_name or "",
                asset.licence.name,
            )
            if part
        ).lower()
        return all(token in haystack for token in query.lower().split())

    def _rebuild(self) -> None:
        selected = self.selected_asset_id()
        query = self.search_edit.text().strip()
        role = str(self.role_combo.currentData() or "")
        self.asset_list.clear()
        shown = 0
        for asset in self._assets:
            if not self._matches(asset, query, role):
                continue
            shown += 1
            audio_note = "" if asset.has_audio_file else " · no audio file"
            status = asset.licence.commercial_use
            text = (
                f"{asset.filename or asset.asset_id} ({asset.asset_type}{audio_note})\n"
                f"{BADGE_TEXT.get(status, status)} · {asset.asset_id}"
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, asset.asset_id)
            item.setForeground(QColor(ROLE_COLORS.get(asset.asset_type, "#ece7df")))
            item.setToolTip(
                f"Asset: {asset.asset_id}\nLicence: {asset.licence.name}\n"
                f"{BADGE_TEXT.get(status, status)}\n"
                f"Notes: {asset.licence.commercial_use_notes or '—'}\n"
                f"Attribution: {asset.licence.attribution_text or '—'}"
            )
            if not asset.has_audio_file or asset.checksum is None:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            self.asset_list.addItem(item)
            if asset.asset_id == selected:
                self.asset_list.setCurrentItem(item)
        self.count_label.setText(f"{shown} of {len(self._assets)} assets" if shown != len(self._assets) else f"{len(self._assets)} assets")
        self._update_buttons()

    def selected_asset_id(self) -> str | None:
        item = self.asset_list.currentItem()
        if item is None:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole))

    def select_asset(self, asset_id: str) -> bool:
        for row in range(self.asset_list.count()):
            item = self.asset_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                self.asset_list.setCurrentItem(item)
                return True
        return False

    def _update_buttons(self) -> None:
        asset_id = self.selected_asset_id()
        asset = self._by_id.get(asset_id) if asset_id else None
        self.add_button.setEnabled(asset is not None and asset.has_audio_file and asset.checksum is not None)

    def _emit_add(self) -> None:
        asset_id = self.selected_asset_id()
        if asset_id:
            self.addRequested.emit(asset_id)

    def _on_double_clicked(self, item: QListWidgetItem) -> None:
        asset_id = str(item.data(Qt.ItemDataRole.UserRole))
        if asset_id:
            self.addRequested.emit(asset_id)


__all__ = ["AssetListWidget", "LibraryPanel", "ASSET_MIME_TYPE", "LICENCE_COLORS"]
