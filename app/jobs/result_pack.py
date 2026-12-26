"""Result pack (``result_version`` 1): audio + manifest + result metadata.

A result pack is a ZIP archive with root-level files only::

    result.json          result metadata, including the job ID
    manifest.json        versioned asset manifest for the produced audio
    <asset files>        one file for every completed manifest asset

This module writes, inspects, verifies and safely extracts such archives. It
does not generate audio and never imports a pack into the library by itself;
see :mod:`app.importer.result_import` for that.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..audio.probe import allowed_audio_extension
from ..audio.verify import verify_audio_asset
from ..core.archives import validate_root_member_name
from ..core.constants import (
    MAX_MANIFEST_JSON_BYTES,
    MAX_RESULT_JSON_BYTES,
    RESULT_PACK_MAX_AUDIO_MEMBER_BYTES,
    RESULT_PACK_MAX_ENTRIES,
    RESULT_PACK_MAX_UNCOMPRESSED_BYTES,
    RESULT_VERSION,
)
from ..core.errors import (
    ChecksumMismatchError,
    DuplicateAssetError,
    ImportArchiveError,
    JobPackError,
    ManifestError,
)
from ..core.utils import (
    decode_utf8_text,
    json_loads_strict,
    json_text,
    normalize_timestamp,
    sha256_file,
    utc_now_iso,
)
from ..core.validation import (
    optional_nonempty_str,
    require_id,
    require_nonempty_str,
)
from ..core.ziputil import (
    ZipMember,
    copy_zip_member_to_file,
    inspect_zip_archive,
    read_zip_member,
    write_zip_atomic,
)
from ..project.manifest import AssetManifest, AudioAsset, Checksum
from .jobpack import JobSpec, read_job_pack

__all__ = [
    "ResultMeta",
    "ResultPack",
    "ExtractedResultPack",
    "validate_result_pack",
    "read_result_pack",
    "verify_result_pack",
    "extract_result_pack",
    "write_result_pack",
]

_RESULT_META_KEYS = (
    "result_version",
    "job_id",
    "completed_at",
    "generator",
    "notes",
    "job_pack_checksum",
)
_METADATA_NAMES = ("manifest.json", "result.json")


def _require_mapping_keys(data: Any, keys: tuple[str, ...], label: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ImportArchiveError(f"{label} must be a JSON object.")
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise ImportArchiveError(f"{label} has unknown field(s): {', '.join(unknown)}.")
    missing = [key for key in keys if key not in data]
    if missing:
        raise ImportArchiveError(
            f"{label} is missing required field(s): {', '.join(missing)}."
        )
    return data


@dataclass(frozen=True)
class ResultMeta:
    """Metadata from ``result.json``."""

    job_id: str
    completed_at: str = field(default_factory=utc_now_iso)
    generator: str | None = None
    notes: str | None = None
    job_pack_checksum: Checksum | None = None
    result_version: int = RESULT_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "completed_at",
            normalize_timestamp(self.completed_at, "completed_at", error=ImportArchiveError),
        )
        self.validate()

    def validate(self) -> None:
        if isinstance(self.result_version, bool) or self.result_version != RESULT_VERSION:
            raise ImportArchiveError(
                f"Unsupported result_version {self.result_version!r}; expected {RESULT_VERSION}."
            )
        require_id(self.job_id, "job_id", error=ImportArchiveError)
        normalize_timestamp(self.completed_at, "completed_at", error=ImportArchiveError)
        optional_nonempty_str(self.generator, "generator", error=ImportArchiveError)
        optional_nonempty_str(self.notes, "notes", error=ImportArchiveError)
        if self.job_pack_checksum is not None and not isinstance(
            self.job_pack_checksum, Checksum
        ):
            raise ImportArchiveError("job_pack_checksum must be a Checksum or null.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "result_version": self.result_version,
            "job_id": self.job_id,
            "completed_at": self.completed_at,
            "generator": self.generator,
            "notes": self.notes,
            "job_pack_checksum": (
                None
                if self.job_pack_checksum is None
                else self.job_pack_checksum.to_dict()
            ),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ResultMeta":
        checked = _require_mapping_keys(data, _RESULT_META_KEYS, "result.json")
        checksum: Checksum | None = None
        if checked["job_pack_checksum"] is not None:
            try:
                checksum = Checksum.from_dict(checked["job_pack_checksum"])
            except ManifestError as exc:
                raise ImportArchiveError(f"result.json job_pack_checksum: {exc}") from exc
        return cls(
            result_version=checked["result_version"],
            job_id=checked["job_id"],
            completed_at=checked["completed_at"],
            generator=checked["generator"],
            notes=checked["notes"],
            job_pack_checksum=checksum,
        )


@dataclass(frozen=True)
class ResultPack:
    """Metadata-level validation result for a result archive."""

    path: Path
    meta: ResultMeta
    manifest: AssetManifest
    audio_files: tuple[str, ...]


@dataclass(frozen=True)
class ExtractedResultPack:
    pack: ResultPack
    directory: Path
    audio_files: tuple[tuple[str, Path], ...]


def _active_assets(manifest: AssetManifest) -> tuple[AudioAsset, ...]:
    return tuple(asset for asset in manifest.assets if asset.has_audio_file)


def _validate_manifest_identity(manifest: AssetManifest, meta: ResultMeta) -> set[str]:
    """Check relationships that involve both result metadata and manifest."""
    if not manifest.assets:
        raise ImportArchiveError("manifest.json contains no asset records.")
    for asset in manifest.assets:
        if asset.source_kind != "generated":
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' must have source_kind 'generated'."
            )
        if asset.job_id != meta.job_id:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' belongs to job '{asset.job_id}', "
                f"but result.json names job '{meta.job_id}'."
            )
    active = _active_assets(manifest)
    if not active:
        raise ImportArchiveError(
            "Result pack contains no completed audio assets to verify or import."
        )
    audio_names: set[str] = set()
    for asset in active:
        # Raises UnsupportedAudioError (an AudioImportError) for bad extensions.
        allowed_audio_extension(asset.filename)
        if asset.filename in audio_names:
            raise ImportArchiveError(
                f"Manifest uses audio filename '{asset.filename}' for more than one asset."
            )
        audio_names.add(asset.filename)
    return audio_names


def _coerce_job(job_pack: Path | str | JobSpec | None) -> tuple[JobSpec | None, Path | None]:
    if job_pack is None:
        return None, None
    if isinstance(job_pack, JobSpec):
        job_pack.validate()
        return job_pack, None
    if isinstance(job_pack, (str, Path)):
        path = Path(job_pack)
        return read_job_pack(path), path
    raise JobPackError("job_pack must be a path, a JobSpec or None.")


def _check_job_match(
    manifest: AssetManifest,
    job_spec: JobSpec,
    job_path: Path | None,
    meta: ResultMeta,
) -> None:
    if job_path is not None and meta.job_pack_checksum is not None:
        actual = sha256_file(job_path)
        if actual != meta.job_pack_checksum.value:
            raise ChecksumMismatchError(
                "result.json job_pack_checksum does not match the supplied job pack: "
                f"expected {meta.job_pack_checksum.value}, got {actual}."
            )

    preferences = job_spec.preferences_by_type
    requests = {request.asset_id: request for request in job_spec.assets}
    counts = {request.asset_id: 0 for request in job_spec.assets}
    for asset in manifest.assets:
        request_id = asset.request_asset_id
        if request_id is None or request_id not in requests:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' does not map to a request in job "
                f"'{job_spec.job_id}' (request_asset_id={request_id!r})."
            )
        request = requests[request_id]
        preference = preferences[request.asset_type]
        counts[request_id] += 1
        if asset.asset_type != request.asset_type:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' has asset_type '{asset.asset_type}', "
                f"but request '{request_id}' asked for '{request.asset_type}'."
            )
        expected_model = (
            preference.provider,
            preference.model_name,
            preference.model_version,
        )
        actual_model = (asset.provider, asset.model_name, asset.model_version)
        if actual_model != expected_model:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' was produced with {actual_model}, "
                f"but job preference for '{request.asset_type}' is {expected_model}."
            )
        if asset.prompt_or_text != request.prompt:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' prompt/text does not match "
                f"job request '{request_id}'."
            )
        if request.seed is not None and asset.seed != request.seed:
            raise ImportArchiveError(
                f"Result asset '{asset.asset_id}' seed {asset.seed!r} does not match "
                f"requested seed {request.seed} for '{request_id}'."
            )
    for request in job_spec.assets:
        if counts[request.asset_id] != request.take_count:
            raise ImportArchiveError(
                f"Job request '{request.asset_id}' asked for {request.take_count} take(s), "
                f"but the result manifest has {counts[request.asset_id]} record(s) for it."
            )


def _read_json_member(
    zf: zipfile.ZipFile, member: ZipMember, *, limit: int, label: str
) -> Any:
    raw = read_zip_member(zf, member, max_bytes=limit, error=ImportArchiveError)
    text = decode_utf8_text(raw, error=ImportArchiveError, label=label)
    return json_loads_strict(text, error=ImportArchiveError, label=label)


def _inspect_result_archive(
    path: Path | str, job_pack: Path | str | JobSpec | None
) -> tuple[ResultPack, dict[str, ZipMember]]:
    archive_path, members = inspect_zip_archive(
        path,
        error=ImportArchiveError,
        max_entries=RESULT_PACK_MAX_ENTRIES,
        max_uncompressed_bytes=RESULT_PACK_MAX_UNCOMPRESSED_BYTES,
        max_member_bytes=RESULT_PACK_MAX_AUDIO_MEMBER_BYTES,
    )
    by_name = {member.name: member for member in members}
    for name in by_name:
        validate_root_member_name(name)
    for required in _METADATA_NAMES:
        if required not in by_name:
            raise ImportArchiveError(f"Result pack is missing '{required}' at the archive root.")

    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            meta_data = _read_json_member(
                zf,
                by_name["result.json"],
                limit=MAX_RESULT_JSON_BYTES,
                label="result.json",
            )
            manifest_data = _read_json_member(
                zf,
                by_name["manifest.json"],
                limit=MAX_MANIFEST_JSON_BYTES,
                label="manifest.json",
            )
    except zipfile.BadZipFile as exc:  # pragma: no cover - inspect already opened it
        raise ImportArchiveError(f"Could not read result archive: {exc}") from exc

    meta = ResultMeta.from_dict(meta_data)
    try:
        manifest = AssetManifest.from_dict(manifest_data)
    except ManifestError as exc:
        raise ImportArchiveError(f"Invalid manifest.json: {exc}") from exc

    audio_names = _validate_manifest_identity(manifest, meta)
    expected = set(_METADATA_NAMES) | audio_names
    actual = set(by_name)
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extra:
        raise ImportArchiveError(
            "Unexpected file(s) in result pack: " + ", ".join(extra) + "."
        )
    if missing:
        raise ImportArchiveError(
            "Result pack is missing audio file(s): " + ", ".join(missing) + "."
        )

    job_spec, job_path = _coerce_job(job_pack)
    if job_spec is not None:
        _check_job_match(manifest, job_spec, job_path, meta)

    pack = ResultPack(
        path=archive_path,
        meta=meta,
        manifest=manifest,
        audio_files=tuple(sorted(audio_names)),
    )
    return pack, by_name


def validate_result_pack(
    path: Path | str, job_pack: Path | str | JobSpec | None = None
) -> ResultPack:
    """Validate archive layout and JSON metadata without decoding audio."""
    pack, _ = _inspect_result_archive(path, job_pack)
    return pack


def read_result_pack(
    path: Path | str, job_pack: Path | str | JobSpec | None = None
) -> ResultPack:
    """Alias for :func:`validate_result_pack`."""
    return validate_result_pack(path, job_pack)


def _extract_and_verify(pack: ResultPack, staging: Path) -> tuple[tuple[str, Path], ...]:
    """Extract all archive members into a fresh staging dir and verify audio."""
    _, by_name = _inspect_result_archive(pack.path, None)
    active = _active_assets(pack.manifest)
    names = list(_METADATA_NAMES) + [asset.filename for asset in active]
    try:
        with zipfile.ZipFile(pack.path, "r") as zf:
            for name in names:
                limit = (
                    MAX_MANIFEST_JSON_BYTES
                    if name == "manifest.json"
                    else MAX_RESULT_JSON_BYTES
                    if name == "result.json"
                    else RESULT_PACK_MAX_AUDIO_MEMBER_BYTES
                )
                copy_zip_member_to_file(
                    zf,
                    by_name[name],
                    staging / name,
                    max_bytes=limit,
                    error=ImportArchiveError,
                )
    except zipfile.BadZipFile as exc:  # pragma: no cover - inspect already opened it
        raise ImportArchiveError(f"Could not read result archive: {exc}") from exc

    verified: list[tuple[str, Path]] = []
    seen_digests: dict[str, str] = {}
    for asset in active:
        path = staging / asset.filename
        verify_audio_asset(asset, path)
        digest = asset.checksum.value  # type: ignore[union-attr]
        if digest in seen_digests:
            raise DuplicateAssetError(
                f"Result pack contains identical audio content in "
                f"'{seen_digests[digest]}' and '{asset.filename}'.",
                existing_asset_id=seen_digests[digest],
            )
        seen_digests[digest] = asset.asset_id
        verified.append((asset.asset_id, path))
    return tuple(verified)


def verify_result_pack(
    path: Path | str, job_pack: Path | str | JobSpec | None = None
) -> ResultPack:
    """Fully verify a result pack: layout, metadata, checksums and audio facts."""
    pack = validate_result_pack(path, job_pack=job_pack)
    with tempfile.TemporaryDirectory(prefix="ass_v4_verify_") as temp_dir:
        _extract_and_verify(pack, Path(temp_dir))
    return pack


def extract_result_pack(
    path: Path | str,
    destination: Path | str,
    job_pack: Path | str | JobSpec | None = None,
) -> ExtractedResultPack:
    """Verify a result pack, then place its files at the root of ``destination``.

    Extraction happens in a private staging folder inside ``destination``.
    Files are moved into place only after every checksum and metadata check
    passes; the staging folder is always removed.
    """
    pack = validate_result_pack(path, job_pack=job_pack)
    dest = Path(destination)
    if dest.exists() and not dest.is_dir():
        raise ImportArchiveError(f"Extraction destination is not a directory: '{dest}'.")
    try:
        dest.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".result_staging_", dir=str(dest)))
    except OSError as exc:
        raise ImportArchiveError(
            f"Cannot create extraction directory '{dest}': {exc}"
        ) from exc

    try:
        staged_audio = _extract_and_verify(pack, staging)
        final_audio = tuple(
            (asset_id, dest / staged_path.name) for asset_id, staged_path in staged_audio
        )
        try:
            for name in _METADATA_NAMES:
                os.replace(staging / name, dest / name)
            for _, staged_path in staged_audio:
                os.replace(staged_path, dest / staged_path.name)
        except OSError as exc:
            raise ImportArchiveError(f"Cannot move verified files into '{dest}': {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return ExtractedResultPack(
        pack=pack, directory=dest.resolve(), audio_files=final_audio
    )


def write_result_pack(
    archive_path: Path | str,
    manifest: AssetManifest,
    result: ResultMeta,
    audio_files: Mapping[str, Path | str],
) -> Path:
    """Verify inputs and write a deterministic result-pack ZIP atomically.

    ``audio_files`` maps each completed asset's manifest ``filename`` to the
    source file on disk. Inactive (failed/cancelled) records need no file.
    """
    if not isinstance(manifest, AssetManifest):
        raise ImportArchiveError("manifest must be an AssetManifest instance.")
    if not isinstance(result, ResultMeta):
        raise ImportArchiveError("result must be a ResultMeta instance.")
    manifest.validate()
    result.validate()
    if not isinstance(audio_files, Mapping):
        raise ImportArchiveError("audio_files must be a mapping of filename to path.")
    active_names = _validate_manifest_identity(manifest, result)
    supplied_names = set(audio_files)
    if supplied_names != active_names:
        extra = sorted(supplied_names - active_names)
        missing = sorted(active_names - supplied_names)
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if extra:
            details.append("unexpected: " + ", ".join(extra))
        raise ImportArchiveError(
            "audio_files must list exactly the completed manifest files ("
            + "; ".join(details)
            + ")."
        )

    active = _active_assets(manifest)
    seen_digests: dict[str, str] = {}
    for asset in active:
        digest = asset.checksum.value  # type: ignore[union-attr]
        if digest in seen_digests:
            raise DuplicateAssetError(
                f"Manifest lists identical audio content for asset IDs "
                f"'{seen_digests[digest]}' and '{asset.asset_id}'.",
                existing_asset_id=seen_digests[digest],
            )
        seen_digests[digest] = asset.asset_id
        source = Path(audio_files[asset.filename])
        verify_audio_asset(asset, source)

    result_bytes = json_text(result.to_dict()).encode("utf-8")
    manifest_bytes = json_text(manifest.to_dict()).encode("utf-8")
    if len(result_bytes) > MAX_RESULT_JSON_BYTES:
        raise ImportArchiveError("result.json exceeds the maximum allowed size.")
    if len(manifest_bytes) > MAX_MANIFEST_JSON_BYTES:
        raise ImportArchiveError("manifest.json exceeds the maximum allowed size.")

    entries: list[tuple[str, bytes | Path]] = [
        ("result.json", result_bytes),
        ("manifest.json", manifest_bytes),
    ]
    for asset in active:
        entries.append((asset.filename, Path(audio_files[asset.filename])))
    return write_zip_atomic(archive_path, entries)
