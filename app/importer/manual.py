"""Manual audio import with explicit, conservative provenance defaults."""

from __future__ import annotations

from pathlib import Path

from ..audio.probe import probe_audio
from ..core.constants import ASSET_TYPES
from ..core.errors import AudioImportError
from ..core.utils import new_id, sha256_file, utc_now_iso
from ..library.library import AssetLibrary, stored_filename
from ..project.manifest import AudioAsset, Checksum, LicenceInfo
from ._common import as_library


def import_audio_file(
    library: AssetLibrary | Path | str,
    source: Path | str,
    *,
    asset_type: str = "other",
    prompt_or_text: str | None = None,
    licence: LicenceInfo | None = None,
    asset_id: str | None = None,
) -> AudioAsset:
    """Import a local audio file into the library.

    Model, job and seed metadata stay ``None`` because the file was not
    produced by a V4 job. If ``licence`` is omitted, the asset is recorded with
    ``name='unknown'`` and ``commercial_use='unknown'``; unknown is never
    interpreted as permission. The file type is checked by extension *and*
    by actually probing it. Duplicate asset IDs and identical audio content
    (SHA-256) are rejected without writing anything.
    """
    lib = as_library(library)
    if asset_type not in ASSET_TYPES:
        raise AudioImportError(
            "asset_type must be one of: " + ", ".join(ASSET_TYPES) + "."
        )
    source_path = Path(source)
    info = probe_audio(source_path)
    try:
        digest = sha256_file(source_path)
    except OSError as exc:
        raise AudioImportError(f"Cannot read audio file '{source_path}': {exc}") from exc

    chosen_id = asset_id if asset_id is not None else new_id("ast")
    filename = stored_filename(chosen_id, source_path.name)
    licence_info = licence if licence is not None else LicenceInfo.unknown()
    asset = AudioAsset(
        asset_id=chosen_id,
        job_id=None,
        request_asset_id=None,
        filename=filename,
        asset_type=asset_type,
        source_kind="manual_import",
        provider="manual",
        model_name=None,
        model_version=None,
        prompt_or_text=prompt_or_text,
        seed=None,
        licence=licence_info,
        created_at=utc_now_iso(),
        sample_rate=info.sample_rate,
        channels=info.channels,
        duration_seconds=info.duration_seconds,
        checksum=Checksum(value=digest),
        generation_status="imported",
    )
    return lib.store_verified_asset(asset, source_path)
