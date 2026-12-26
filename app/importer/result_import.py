"""Import a verified result pack into the local asset library."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from ..core.errors import ImportArchiveError
from ..jobs.jobpack import JobSpec
from ..jobs.result_pack import (
    ResultPack,
    extract_result_pack,
    validate_result_pack,
)
from ..library.library import AssetLibrary, stored_filename
from ..project.manifest import AudioAsset
from ._common import as_library


@dataclass(frozen=True)
class ImportReport:
    """Outcome of importing one result pack.

    ``inactive`` lists failed/cancelled manifest records, which are metadata
    only and are not stored as library audio. Duplicate content is an error,
    never a silent skip, so there is no skipped-duplicate field.
    """

    job_id: str
    imported: tuple[AudioAsset, ...]
    inactive: tuple[AudioAsset, ...]
    result: ResultPack

    @property
    def imported_ids(self) -> tuple[str, ...]:
        return tuple(asset.asset_id for asset in self.imported)


def import_result_pack(
    library: AssetLibrary | Path | str,
    pack_path: Path | str,
    *,
    job_pack: Path | str | JobSpec | None = None,
) -> ImportReport:
    """Verify a result pack and add its completed assets to ``library``.

    Checks performed before the library is touched: safe archive layout,
    result/manifest schema, optional job-pack binding (including job pack
    checksum, model preferences, prompts and take counts), every audio file's
    SHA-256 and probed metadata, duplicate content inside the pack, duplicate
    asset IDs/content against the library, and collisions with stray files.
    A failure leaves the existing library manifest unchanged and removes any
    files copied by this call.
    """
    lib = as_library(library)
    # Fail fast on structure before creating even a temporary directory.
    pack = validate_result_pack(pack_path, job_pack=job_pack)
    with tempfile.TemporaryDirectory(prefix="ass_v4_import_") as temp_dir:
        extracted = extract_result_pack(pack_path, temp_dir, job_pack=job_pack)
        paths_by_id = dict(extracted.audio_files)
        items: list[tuple[AudioAsset, Path]] = []
        inactive: list[AudioAsset] = []
        for asset in pack.manifest.assets:
            if not asset.has_audio_file:
                inactive.append(asset)
                continue
            extracted_path = paths_by_id.get(asset.asset_id)
            if extracted_path is None:
                raise ImportArchiveError(
                    f"Verified extraction is missing audio for asset '{asset.asset_id}'."
                )
            library_asset = replace(
                asset, filename=stored_filename(asset.asset_id, asset.filename)
            )
            items.append((library_asset, extracted_path))
        imported = lib.store_verified_assets(items)
    return ImportReport(
        job_id=pack.meta.job_id,
        imported=imported,
        inactive=tuple(inactive),
        result=pack,
    )
