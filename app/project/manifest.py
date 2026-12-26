"""Versioned audio asset manifest (manifest_version 1).

A manifest is a JSON document with a ``manifest_version`` and an ``assets``
list. Every imported or generated audio file has one ``AudioAsset`` record.
The model is frozen and strict: unknown keys, missing fields and inconsistent
provenance/licence combinations are rejected rather than silently repaired.

Unknown licence information is never treated as permission. An asset whose
licence is unknown must say ``commercial_use: "unknown"`` and leave attribution
requirements undecided (``null``).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.constants import (
    ACTIVE_GENERATION_STATUSES,
    ASSET_TYPES,
    CHECKSUM_ALGORITHM,
    COMMERCIAL_USE_VALUES,
    GENERATION_STATUSES,
    INACTIVE_GENERATION_STATUSES,
    MANIFEST_VERSION,
    SOURCE_KINDS,
)
from ..core.errors import ManifestError
from ..core.utils import json_loads_strict, normalize_timestamp, write_json_atomic
from ..core.validation import (
    optional_bool,
    optional_int,
    optional_nonempty_str,
    require_bool,
    require_id,
    require_int,
    require_nonempty_str,
    require_number,
    require_safe_filename,
)

__all__ = [
    "ManifestError",
    "LicenceInfo",
    "Checksum",
    "AudioAsset",
    "AssetManifest",
    "load_manifest",
    "save_manifest",
]

_HEX_64 = re.compile(r"^[0-9a-fA-F]{64}$")
_URL_PREFIXES = ("http://", "https://")

_LICENCE_KEYS = (
    "name",
    "url",
    "commercial_use",
    "commercial_use_notes",
    "attribution_required",
    "attribution_text",
)
_CHECKSUM_KEYS = ("algorithm", "value")
_ASSET_KEYS = {
    "asset_id",
    "job_id",
    "request_asset_id",
    "filename",
    "asset_type",
    "source_kind",
    "provider",
    "model_name",
    "model_version",
    "prompt_or_text",
    "seed",
    "licence",
    "created_at",
    "sample_rate",
    "channels",
    "duration_seconds",
    "checksum",
    "generation_status",
}
_MANIFEST_KEYS = {"manifest_version", "assets"}


def _reject_unknown_keys(data: dict[str, Any], allowed: set[str] | tuple[str, ...], label: str) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ManifestError(f"{label} has unknown field(s): {', '.join(unknown)}.")


def _require_keys(data: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if key not in data:
            raise ManifestError(f"{label} is missing required field '{key}'.")


@dataclass(frozen=True)
class LicenceInfo:
    """Licence facts recorded for one asset.

    ``name`` is ``"unknown"`` when the licence has not been established. The
    default constructor deliberately produces the conservative unknown state.
    """

    name: str = "unknown"
    url: str | None = None
    commercial_use: str = "unknown"
    commercial_use_notes: str | None = None
    attribution_required: bool | None = None
    attribution_text: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.name, str) and self.name.strip().lower() == "unknown":
            object.__setattr__(self, "name", "unknown")
        self.validate()

    def validate(self) -> None:
        name = require_nonempty_str(self.name, "licence.name", error=ManifestError)
        if self.commercial_use not in COMMERCIAL_USE_VALUES:
            raise ManifestError(
                "licence.commercial_use must be one of: "
                + ", ".join(COMMERCIAL_USE_VALUES)
                + "."
            )
        if self.url is not None:
            require_nonempty_str(self.url, "licence.url", error=ManifestError)
            if not self.url.startswith(_URL_PREFIXES):
                raise ManifestError("licence.url must start with http:// or https://.")
        optional_nonempty_str(
            self.commercial_use_notes, "licence.commercial_use_notes", error=ManifestError
        )
        optional_bool(self.attribution_required, "licence.attribution_required", error=ManifestError)
        optional_nonempty_str(self.attribution_text, "licence.attribution_text", error=ManifestError)

        if name.lower() == "unknown":
            if self.url is not None:
                raise ManifestError("An unknown licence cannot have a licence URL.")
            if self.commercial_use != "unknown":
                raise ManifestError(
                    "An unknown licence must use commercial_use='unknown'; it can never "
                    "assert that commercial use is allowed, conditional or not allowed."
                )
            if self.attribution_required is not None or self.attribution_text is not None:
                raise ManifestError(
                    "An unknown licence must leave attribution_required and "
                    "attribution_text as null (undetermined)."
                )
        else:
            if self.commercial_use == "conditional" and self.commercial_use_notes is None:
                raise ManifestError(
                    "A conditional licence must explain its conditions in "
                    "licence.commercial_use_notes."
                )
            if self.attribution_required is True and self.attribution_text is None:
                raise ManifestError(
                    "licence.attribution_text is required when attribution_required is true."
                )
            if self.attribution_required is not True and self.attribution_text is not None:
                raise ManifestError(
                    "licence.attribution_text must be null unless attribution_required is true."
                )

    @classmethod
    def unknown(cls) -> "LicenceInfo":
        """Explicit, conservative licence state for imports with no licence facts."""
        return cls()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "commercial_use": self.commercial_use,
            "commercial_use_notes": self.commercial_use_notes,
            "attribution_required": self.attribution_required,
            "attribution_text": self.attribution_text,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "LicenceInfo":
        if not isinstance(data, dict):
            raise ManifestError("licence must be an object.")
        _reject_unknown_keys(data, _LICENCE_KEYS, "licence")
        _require_keys(data, _LICENCE_KEYS, "licence")
        return cls(
            name=data["name"],
            url=data["url"],
            commercial_use=data["commercial_use"],
            commercial_use_notes=data["commercial_use_notes"],
            attribution_required=data["attribution_required"],
            attribution_text=data["attribution_text"],
        )


@dataclass(frozen=True)
class Checksum:
    """SHA-256 file digest. Uppercase hex is normalized to lowercase."""

    value: str
    algorithm: str = CHECKSUM_ALGORITHM

    def __post_init__(self) -> None:
        if self.algorithm != CHECKSUM_ALGORITHM:
            raise ManifestError(f"checksum.algorithm must be '{CHECKSUM_ALGORITHM}'.")
        if not isinstance(self.value, str) or not _HEX_64.fullmatch(self.value):
            raise ManifestError("checksum.value must be a 64-character SHA-256 hex digest.")
        object.__setattr__(self, "value", self.value.lower())

    def to_dict(self) -> dict[str, str]:
        return {"algorithm": self.algorithm, "value": self.value}

    @classmethod
    def from_dict(cls, data: Any) -> "Checksum":
        if not isinstance(data, dict):
            raise ManifestError("checksum must be an object.")
        _reject_unknown_keys(data, _CHECKSUM_KEYS, "checksum")
        _require_keys(data, _CHECKSUM_KEYS, "checksum")
        return cls(algorithm=data["algorithm"], value=data["value"])


@dataclass(frozen=True)
class AudioAsset:
    """Provenance and file facts for one imported or generated audio asset."""

    asset_id: str
    asset_type: str
    source_kind: str
    provider: str
    model_name: str | None
    model_version: str | None
    prompt_or_text: str | None
    seed: int | None
    licence: LicenceInfo
    created_at: str
    generation_status: str
    job_id: str | None = None
    request_asset_id: str | None = None
    filename: str | None = None
    checksum: Checksum | None = None
    sample_rate: int | None = None
    channels: int | None = None
    duration_seconds: float | None = None

    def __post_init__(self) -> None:
        normalized = normalize_timestamp(self.created_at, "created_at", error=ManifestError)
        object.__setattr__(self, "created_at", normalized)
        self.validate()

    def validate(self) -> None:
        require_id(self.asset_id, "asset_id", error=ManifestError)
        if self.asset_type not in ASSET_TYPES:
            raise ManifestError("asset_type must be one of: " + ", ".join(ASSET_TYPES) + ".")
        if self.source_kind not in SOURCE_KINDS:
            raise ManifestError("source_kind must be one of: " + ", ".join(SOURCE_KINDS) + ".")
        if self.generation_status not in GENERATION_STATUSES:
            raise ManifestError(
                "generation_status must be one of: " + ", ".join(GENERATION_STATUSES) + "."
            )
        require_nonempty_str(self.provider, "provider", error=ManifestError)
        optional_nonempty_str(self.model_name, "model_name", error=ManifestError)
        optional_nonempty_str(self.model_version, "model_version", error=ManifestError)
        optional_nonempty_str(self.prompt_or_text, "prompt_or_text", error=ManifestError)
        optional_int(self.seed, "seed", minimum=0, error=ManifestError)
        if not isinstance(self.licence, LicenceInfo):
            raise ManifestError("licence must be a LicenceInfo instance.")

        if self.source_kind == "manual_import":
            if self.provider != "manual":
                raise ManifestError("Manual imports must use provider 'manual'.")
            if self.job_id is not None:
                raise ManifestError("Manual imports must not claim a job_id.")
            if self.request_asset_id is not None:
                raise ManifestError("Manual imports must not claim a request_asset_id.")
            if self.model_name is not None or self.model_version is not None:
                raise ManifestError(
                    "Manual imports do not carry model metadata; use source_kind='generated' "
                    "only for assets produced from a V4 job."
                )
            if self.seed is not None:
                raise ManifestError("Manual imports must not claim a generation seed.")
            if self.generation_status != "imported":
                raise ManifestError("Manual imports must have generation_status 'imported'.")
        else:
            require_id(self.job_id, "job_id", error=ManifestError)
            if self.request_asset_id is not None:
                require_id(self.request_asset_id, "request_asset_id", error=ManifestError)
            if self.provider == "manual":
                raise ManifestError("Generated assets must name a model provider, not 'manual'.")
            require_nonempty_str(self.model_name, "model_name", error=ManifestError)
            require_nonempty_str(self.model_version, "model_version", error=ManifestError)
            require_nonempty_str(self.prompt_or_text, "prompt_or_text", error=ManifestError)
            if self.generation_status not in ("completed", "failed", "cancelled"):
                raise ManifestError(
                    "Generated assets must have generation_status 'completed', 'failed' "
                    "or 'cancelled'."
                )

        if self.generation_status in ACTIVE_GENERATION_STATUSES:
            if self.checksum is None or not isinstance(self.checksum, Checksum):
                raise ManifestError(
                    "Imported/completed assets require a checksum with a SHA-256 value."
                )
            require_safe_filename(self.filename, "filename", error=ManifestError)
            require_int(self.sample_rate, "sample_rate", minimum=1, error=ManifestError)
            require_int(self.channels, "channels", minimum=1, error=ManifestError)
            duration = require_number(
                self.duration_seconds,
                "duration_seconds",
                exclusive_min=0.0,
                error=ManifestError,
            )
            object.__setattr__(self, "duration_seconds", duration)
        elif self.generation_status in INACTIVE_GENERATION_STATUSES:
            if not isinstance(self.job_id, str):
                raise ManifestError("Failed/cancelled generated assets still require job_id.")
            leftover = {
                "filename": self.filename,
                "checksum": self.checksum,
                "sample_rate": self.sample_rate,
                "channels": self.channels,
                "duration_seconds": self.duration_seconds,
            }
            present = sorted(name for name, value in leftover.items() if value is not None)
            if present:
                raise ManifestError(
                    "Failed/cancelled assets must not include audio file fields: "
                    + ", ".join(present)
                    + "."
                )
        else:  # pragma: no cover - guarded by GENERATION_STATUSES membership above
            raise ManifestError(f"Unhandled generation_status {self.generation_status!r}.")

    @property
    def has_audio_file(self) -> bool:
        return self.generation_status in ACTIVE_GENERATION_STATUSES

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "job_id": self.job_id,
            "request_asset_id": self.request_asset_id,
            "filename": self.filename,
            "asset_type": self.asset_type,
            "source_kind": self.source_kind,
            "provider": self.provider,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "prompt_or_text": self.prompt_or_text,
            "seed": self.seed,
            "licence": self.licence.to_dict(),
            "created_at": self.created_at,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "duration_seconds": self.duration_seconds,
            "checksum": None if self.checksum is None else self.checksum.to_dict(),
            "generation_status": self.generation_status,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "AudioAsset":
        if not isinstance(data, dict):
            raise ManifestError("Each entry in 'assets' must be an object.")
        _reject_unknown_keys(data, _ASSET_KEYS, "Asset")
        _require_keys(data, tuple(_ASSET_KEYS), "Asset")
        return cls(
            asset_id=data["asset_id"],
            job_id=data["job_id"],
            request_asset_id=data["request_asset_id"],
            filename=data["filename"],
            asset_type=data["asset_type"],
            source_kind=data["source_kind"],
            provider=data["provider"],
            model_name=data["model_name"],
            model_version=data["model_version"],
            prompt_or_text=data["prompt_or_text"],
            seed=data["seed"],
            licence=LicenceInfo.from_dict(data["licence"]),
            created_at=data["created_at"],
            sample_rate=data["sample_rate"],
            channels=data["channels"],
            duration_seconds=data["duration_seconds"],
            checksum=None if data["checksum"] is None else Checksum.from_dict(data["checksum"]),
            generation_status=data["generation_status"],
        )


@dataclass(frozen=True)
class AssetManifest:
    """Versioned collection of audio asset records."""

    assets: tuple[AudioAsset, ...] = ()
    manifest_version: int = MANIFEST_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.assets, tuple):
            try:
                object.__setattr__(self, "assets", tuple(self.assets))
            except TypeError as exc:
                raise ManifestError("assets must be a sequence of AudioAsset records.") from exc
        self.validate()

    def validate(self) -> None:
        if isinstance(self.manifest_version, bool) or self.manifest_version != MANIFEST_VERSION:
            raise ManifestError(
                f"Unsupported manifest_version {self.manifest_version!r}; expected {MANIFEST_VERSION}."
            )
        seen: set[str] = set()
        for asset in self.assets:
            if not isinstance(asset, AudioAsset):
                raise ManifestError("assets must contain AudioAsset instances.")
            asset.validate()
            if asset.asset_id in seen:
                raise ManifestError(f"Manifest has duplicate asset_id '{asset.asset_id}'.")
            seen.add(asset.asset_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "assets": [asset.to_dict() for asset in self.assets],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "AssetManifest":
        if not isinstance(data, dict):
            raise ManifestError("Manifest JSON must be an object.")
        _reject_unknown_keys(data, _MANIFEST_KEYS, "Manifest")
        _require_keys(data, ("manifest_version", "assets"), "Manifest")
        raw_assets = data["assets"]
        if not isinstance(raw_assets, list):
            raise ManifestError("Manifest 'assets' must be a list.")
        return cls(
            manifest_version=data["manifest_version"],
            assets=tuple(AudioAsset.from_dict(item) for item in raw_assets),
        )

    @property
    def by_id(self) -> dict[str, AudioAsset]:
        return {asset.asset_id: asset for asset in self.assets}


def load_manifest(path: Path | str) -> AssetManifest:
    """Load and fully validate a manifest JSON file."""
    manifest_path = Path(path)
    try:
        raw = manifest_path.read_bytes()
    except OSError as exc:
        raise ManifestError(f"Cannot read manifest '{manifest_path}': {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ManifestError(f"Manifest '{manifest_path}' is not valid UTF-8: {exc}") from exc
    data = json_loads_strict(text, error=ManifestError, label=f"manifest '{manifest_path}'")
    return AssetManifest.from_dict(data)


def save_manifest(manifest: AssetManifest, path: Path | str) -> Path:
    """Validate and atomically write a manifest as deterministic UTF-8 JSON."""
    if not isinstance(manifest, AssetManifest):
        raise ManifestError("save_manifest expects an AssetManifest instance.")
    manifest.validate()
    try:
        return write_json_atomic(path, manifest.to_dict())
    except (OSError, TypeError, ValueError) as exc:
        if isinstance(exc, ManifestError):
            raise
        raise ManifestError(f"Cannot write manifest '{path}': {exc}") from exc
