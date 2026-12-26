"""Exception hierarchy shared by the V4 foundation modules."""

from __future__ import annotations


class AssError(Exception):
    """Base class for all expected Abundance Sound Studio V4 errors."""


class ValidationError(AssError, ValueError):
    """A structured document or request failed validation."""


class ManifestError(ValidationError):
    """An asset manifest or asset record is invalid."""


class JobPackError(ValidationError):
    """A job specification or job-pack archive is invalid."""


class AudioImportError(AssError):
    """An audio asset could not be probed, verified or imported."""


class UnsupportedAudioError(AudioImportError):
    """The file is missing, not an accepted audio format, or has an unsupported layout."""


class AssetVerificationError(AudioImportError):
    """A file's decoded metadata disagrees with its manifest record."""


class ChecksumMismatchError(AudioImportError):
    """A file's SHA-256 digest disagrees with its manifest record."""


class ImportArchiveError(AudioImportError):
    """A result archive is malformed, unsafe or has unexpected contents."""


class DuplicateAssetError(AudioImportError):
    """An asset ID or identical audio content already exists in the library."""

    def __init__(self, message: str, *, existing_asset_id: str | None = None) -> None:
        super().__init__(message)
        self.existing_asset_id = existing_asset_id
