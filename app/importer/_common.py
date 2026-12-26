"""Shared helpers for importer entry points."""

from __future__ import annotations

from pathlib import Path

from ..core.errors import AudioImportError
from ..library.library import AssetLibrary


def as_library(library: AssetLibrary | Path | str) -> AssetLibrary:
    if isinstance(library, AssetLibrary):
        return library
    if isinstance(library, (str, Path)):
        return AssetLibrary(library)
    raise AudioImportError("library must be an AssetLibrary or a library directory path.")
