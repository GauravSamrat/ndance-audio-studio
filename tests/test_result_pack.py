"""Result pack schema, checksum/metadata verification, job binding and import."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.audio.verify import verify_audio_asset
from app.core.errors import (
    AssetVerificationError,
    ChecksumMismatchError,
    DuplicateAssetError,
    ImportArchiveError,
    JobPackError,
    ManifestError,
    UnsupportedAudioError,
)
from app.core.utils import sha256_file
from app.importer import import_audio_file, import_result_pack
from app.jobs.jobpack import build_job_spec
from app.jobs.result_pack import (
    ResultMeta,
    extract_result_pack,
    read_result_pack,
    validate_result_pack,
    verify_result_pack,
    write_result_pack,
)
from app.library import AssetLibrary
from app.project.manifest import AssetManifest, Checksum
from support import (
    MUSIC_PREFERENCE,
    make_job,
    make_result,
    make_zip,
    read_zip_entries,
    write_wav,
)


def test_valid_result_pack_verify_extract_and_import(tmp_path: Path):
    fx = make_result(tmp_path, name="happy")
    entries = read_zip_entries(fx.result_zip)
    assert set(entries) == {"result.json", "manifest.json"} | set(fx.audio_map)
    assert len(fx.assets) == 3
    assert [a.asset_id for a in fx.assets] == [
        "res_001_music",
        "res_002_music",
        "res_003_narration",
    ]
    result_json = json.loads(entries["result.json"])
    manifest_json = json.loads(entries["manifest.json"])
    assert result_json["result_version"] == 1
    assert result_json["job_id"] == fx.job_spec.job_id
    assert result_json["job_pack_checksum"]["value"] == sha256_file(fx.job_zip)
    assert manifest_json["manifest_version"] == 1
    assert [a["asset_id"] for a in manifest_json["assets"]] == [a.asset_id for a in fx.assets]

    # Metadata-level validation works with no job pack, a job-pack path, or a spec.
    pack = validate_result_pack(fx.result_zip)
    assert pack.meta == ResultMeta.from_dict(json.loads(fx.result_json.read_text(encoding="utf-8")))
    assert pack.manifest == fx.manifest
    assert pack.audio_files == tuple(sorted(fx.audio_map))
    assert read_result_pack(fx.result_zip) == pack
    assert validate_result_pack(fx.result_zip, job_pack=fx.job_zip) == pack
    assert validate_result_pack(fx.result_zip, job_pack=fx.job_spec) == pack

    # Full verification checks SHA-256 and probed audio metadata for every file.
    assert verify_result_pack(fx.result_zip, job_pack=fx.job_zip).manifest == fx.manifest

    extracted = extract_result_pack(fx.result_zip, tmp_path / "extracted", job_pack=fx.job_zip)
    assert extracted.directory == (tmp_path / "extracted").resolve()
    assert sorted(p.name for p in extracted.directory.iterdir()) == sorted(
        {"result.json", "manifest.json"} | set(fx.audio_map)
    )
    assert not any(p.name.startswith(".result_staging_") for p in extracted.directory.iterdir())
    for asset_id, path in extracted.audio_files:
        assert path.parent == extracted.directory and path.is_file()
        asset = fx.manifest.by_id[asset_id]
        assert path.read_bytes() == fx.audio_map[asset.filename].read_bytes()

    # Import into a fresh library.
    library = AssetLibrary(tmp_path / "library")
    report = import_result_pack(library, fx.result_zip, job_pack=fx.job_zip)
    assert report.job_id == fx.job_spec.job_id
    assert report.inactive == ()
    assert report.imported_ids == tuple(a.asset_id for a in fx.assets)
    assert len(report.imported) == 3

    loaded = library.load()
    assert [a.asset_id for a in loaded.assets] == list(report.imported_ids)
    for imported, original in zip(report.imported, fx.assets):
        assert imported.job_id == original.job_id == fx.job_spec.job_id
        assert imported.request_asset_id == original.request_asset_id
        assert imported.asset_type == original.asset_type
        assert imported.prompt_or_text == original.prompt_or_text
        assert imported.seed == original.seed
        assert imported.licence == original.licence
        assert imported.checksum == original.checksum
        assert imported.source_kind == "generated"
        assert imported.generation_status == "completed"
        assert imported.filename == f"{imported.asset_id}__{original.filename}"
        stored = library.audio_dir / imported.filename
        assert stored.is_file()
        assert stored.read_bytes() == fx.audio_map[original.filename].read_bytes()
        assert library.verify_asset(imported.asset_id) == verify_audio_asset(imported, stored)
    assert len(list(library.audio_dir.iterdir())) == 3

    # Re-importing the same result is rejected as a duplicate and changes nothing.
    manifest_before = library.manifest_path.read_bytes()
    names_before = sorted(p.name for p in library.audio_dir.iterdir())
    with pytest.raises(DuplicateAssetError) as excinfo:
        import_result_pack(library, fx.result_zip, job_pack=fx.job_zip)
    assert excinfo.value.existing_asset_id == report.imported_ids[0]
    assert library.manifest_path.read_bytes() == manifest_before
    assert sorted(p.name for p in library.audio_dir.iterdir()) == names_before


def test_result_pack_with_inactive_take_is_valid_but_only_audio_is_imported(tmp_path: Path):
    fx = make_result(tmp_path, name="with_failed", include_failed=True)
    # music take 1 completed, music take 2 failed, narration completed
    assert [a.generation_status for a in fx.assets] == ["completed", "failed", "completed"]
    failed = fx.assets[1]
    assert failed.filename is None and failed.checksum is None
    entries = read_zip_entries(fx.result_zip)
    assert set(entries) == {"result.json", "manifest.json"} | set(fx.audio_map)
    assert len(fx.audio_map) == 2
    with pytest.raises(ManifestError, match="no audio file"):
        verify_audio_asset(failed, tmp_path / "not_used.wav")

    pack = verify_result_pack(fx.result_zip, job_pack=fx.job_zip)
    assert len(pack.manifest.assets) == 3
    assert pack.audio_files == tuple(sorted(fx.audio_map))

    library = AssetLibrary(tmp_path / "library")
    report = import_result_pack(library, fx.result_zip, job_pack=fx.job_zip)
    assert report.imported_ids == ("res_001_music", "res_003_narration")
    assert [a.asset_id for a in report.inactive] == ["res_002_music"]
    assert report.inactive[0].generation_status == "failed"
    assert [a.asset_id for a in library.load().assets] == ["res_001_music", "res_003_narration"]
    assert len(list(library.audio_dir.iterdir())) == 2
    assert not (library.audio_dir / "res_002_music__anything.wav").exists()


def test_write_result_pack_validates_checksums_metadata_and_mappings(tmp_path: Path):
    fx = make_result(tmp_path, name="single", include_narration=False, music_takes=1)
    asset = fx.assets[0]
    assert asset.filename is not None
    target = tmp_path / "written" / "result.zip"

    with pytest.raises(ChecksumMismatchError, match="Checksum mismatch"):
        bad = replace(asset, checksum=Checksum("0" * 64))
        write_result_pack(target, AssetManifest((bad,)), fx.meta, fx.audio_map)

    with pytest.raises(AssetVerificationError, match="Sample rate mismatch"):
        bad = replace(asset, sample_rate=48_000)
        write_result_pack(target, AssetManifest((bad,)), fx.meta, fx.audio_map)

    with pytest.raises(AssetVerificationError, match="Channel count mismatch"):
        bad = replace(asset, channels=1)  # fixture music WAV is stereo
        write_result_pack(target, AssetManifest((bad,)), fx.meta, fx.audio_map)

    with pytest.raises(AssetVerificationError, match="Duration mismatch"):
        bad = replace(asset, duration_seconds=9.0)
        write_result_pack(target, AssetManifest((bad,)), fx.meta, fx.audio_map)

    with pytest.raises(ImportArchiveError, match="missing"):
        write_result_pack(target, fx.manifest, fx.meta, {})
    with pytest.raises(ImportArchiveError, match="unexpected"):
        write_result_pack(
            target, fx.manifest, fx.meta, {**fx.audio_map, "extra.wav": fx.audio_map[asset.filename]}
        )

    manual_like = replace(
        asset,
        source_kind="manual_import",
        provider="manual",
        job_id=None,
        request_asset_id=None,
        model_name=None,
        model_version=None,
        seed=None,
        generation_status="imported",
    )
    with pytest.raises(ImportArchiveError, match="source_kind 'generated'"):
        write_result_pack(target, AssetManifest((manual_like,)), fx.meta, fx.audio_map)

    other_job = replace(asset, job_id="job_other_001")
    with pytest.raises(ImportArchiveError, match="belongs to job"):
        write_result_pack(target, AssetManifest((other_job,)), fx.meta, fx.audio_map)

    duplicate = replace(asset, asset_id="res_999_music", filename="duplicate.wav")
    duplicate_map = {
        asset.filename: fx.audio_map[asset.filename],
        "duplicate.wav": fx.audio_map[asset.filename],
    }
    with pytest.raises(DuplicateAssetError, match="identical audio content"):
        write_result_pack(target, AssetManifest((asset, duplicate)), fx.meta, duplicate_map)

    failed_only = replace(
        asset,
        asset_id="res_998_music",
        generation_status="failed",
        filename=None,
        checksum=None,
        sample_rate=None,
        channels=None,
        duration_seconds=None,
    )
    with pytest.raises(ImportArchiveError, match="no completed audio"):
        write_result_pack(target, AssetManifest((failed_only,)), fx.meta, {})
    assert not target.exists()

    with pytest.raises(ImportArchiveError):
        write_result_pack(target, "not a manifest", fx.meta, fx.audio_map)  # type: ignore[arg-type]
    with pytest.raises(ImportArchiveError):
        write_result_pack(target, fx.manifest, {"job_id": fx.job_spec.job_id}, fx.audio_map)  # type: ignore[arg-type]


def test_modified_archive_audio_and_manifest_fail_verification_or_import(tmp_path: Path):
    fx = make_result(tmp_path, name="tamper")
    entries = read_zip_entries(fx.result_zip)
    first = fx.assets[0]
    assert first.filename is not None

    # 1. Audio bytes changed under the same file name: metadata validates, checksum fails.
    changed_audio = write_wav(
        tmp_path / "changed.wav", duration=0.25, sample_rate=24_000, channels=2, frequency=999.0
    )
    tampered_audio_entries = dict(entries)
    tampered_audio_entries[first.filename] = changed_audio.read_bytes()
    tampered_audio = make_zip(tmp_path / "tampered_audio.zip", tampered_audio_entries)
    assert validate_result_pack(tampered_audio).meta.job_id == fx.job_spec.job_id
    with pytest.raises(ChecksumMismatchError, match="Checksum mismatch"):
        verify_result_pack(tampered_audio, job_pack=fx.job_zip)
    library = AssetLibrary(tmp_path / "library_tampered_audio")
    with pytest.raises(ChecksumMismatchError):
        import_result_pack(library, tampered_audio, job_pack=fx.job_zip)
    assert not library.root.exists()
    destination = tmp_path / "extract_tampered_audio"
    with pytest.raises(ChecksumMismatchError):
        extract_result_pack(tampered_audio, destination)
    assert not destination.exists() or not any(destination.iterdir())

    # 2. Manifest checksum altered: verification fails against the real audio.
    manifest_data = json.loads(entries["manifest.json"])
    manifest_data["assets"][0]["checksum"]["value"] = "0" * 64
    bad_checksum_entries = dict(entries)
    bad_checksum_entries["manifest.json"] = json.dumps(manifest_data).encode("utf-8")
    bad_checksum = make_zip(tmp_path / "bad_checksum.zip", bad_checksum_entries)
    assert validate_result_pack(bad_checksum).manifest.assets[0].checksum.value == "0" * 64
    with pytest.raises(ChecksumMismatchError):
        verify_result_pack(bad_checksum)

    # 3. Manifest metadata altered while checksum still matches: metadata check fails.
    manifest_data = json.loads(entries["manifest.json"])
    manifest_data["assets"][0]["sample_rate"] = 48_000
    bad_meta_entries = dict(entries)
    bad_meta_entries["manifest.json"] = json.dumps(manifest_data).encode("utf-8")
    bad_meta = make_zip(tmp_path / "bad_meta.zip", bad_meta_entries)
    with pytest.raises(AssetVerificationError, match="Sample rate mismatch"):
        verify_result_pack(bad_meta)

    # 4. Missing audio member.
    missing_audio_entries = dict(entries)
    missing_audio_entries.pop(first.filename)
    with pytest.raises(ImportArchiveError, match="missing audio"):
        validate_result_pack(make_zip(tmp_path / "missing_audio.zip", missing_audio_entries))

    # 5. Extra archive member (even a harmless-looking one).
    with pytest.raises(ImportArchiveError, match="Unexpected file"):
        validate_result_pack(make_zip(tmp_path / "extra.zip", {**entries, "extra.txt": "hello"}))

    # 6. Traversal member name: rejected before any extraction.
    destination = tmp_path / "extract_evil" / "nested"
    with pytest.raises(ImportArchiveError):
        extract_result_pack(
            make_zip(tmp_path / "evil.zip", list(entries.items()) + [("../evil.txt", "payload")]),
            destination,
        )
    assert not (tmp_path / "extract_evil" / "evil.txt").exists()
    assert not destination.exists()

    # 7. Completed asset with an unsupported extension is rejected.
    manifest_data = json.loads(entries["manifest.json"])
    manifest_data["assets"][0]["filename"] = "take.aiff"
    bad_ext_entries = dict(entries)
    bad_ext_entries["manifest.json"] = json.dumps(manifest_data).encode("utf-8")
    bad_ext_entries["take.aiff"] = entries[first.filename]
    with pytest.raises(UnsupportedAudioError):
        validate_result_pack(make_zip(tmp_path / "bad_ext.zip", bad_ext_entries))

    # 8. Malformed / missing metadata members.
    with pytest.raises(ImportArchiveError, match="missing 'result.json'"):
        validate_result_pack(make_zip(tmp_path / "no_result.zip", {k: v for k, v in entries.items() if k != "result.json"}))
    with pytest.raises(ImportArchiveError, match="missing 'manifest.json'"):
        validate_result_pack(make_zip(tmp_path / "no_manifest.zip", {k: v for k, v in entries.items() if k != "manifest.json"}))
    with pytest.raises(ImportArchiveError, match="Invalid JSON"):
        validate_result_pack(make_zip(tmp_path / "bad_result_json.zip", {**entries, "result.json": "{nope"}))
    corrupt_manifest = json.loads(entries["manifest.json"])
    corrupt_manifest["assets"][0].pop("licence")
    with pytest.raises(ImportArchiveError, match="Invalid manifest.json"):
        validate_result_pack(
            make_zip(tmp_path / "bad_manifest.zip", {**entries, "manifest.json": json.dumps(corrupt_manifest)})
        )
    with pytest.raises(ImportArchiveError, match="empty|ZIP|readable"):
        validate_result_pack(make_zip(tmp_path / "empty.zip", []))
    not_zip = tmp_path / "not_zip.zip"
    not_zip.write_bytes(b"not a zip")
    with pytest.raises(ImportArchiveError):
        validate_result_pack(not_zip)
    with pytest.raises(ImportArchiveError):
        validate_result_pack(tmp_path / "missing.zip")


def test_identical_audio_in_two_result_assets_is_detected_as_duplicate(tmp_path: Path):
    fx = make_result(tmp_path, name="dupe_content", include_narration=False, music_takes=2)
    first, second = fx.assets
    assert first.filename is not None and second.filename is not None
    entries = read_zip_entries(fx.result_zip)
    # Make take 2's bytes identical to take 1 and point its manifest checksum at take 1.
    entries[second.filename] = entries[first.filename]
    manifest_data = json.loads(entries["manifest.json"])
    manifest_data["assets"][1]["checksum"] = manifest_data["assets"][0]["checksum"]
    entries["manifest.json"] = json.dumps(manifest_data).encode("utf-8")
    archive = make_zip(tmp_path / "dupe_content.zip", entries)

    # Metadata-level validation cannot know the bytes are identical...
    pack = validate_result_pack(archive, job_pack=fx.job_zip)
    assert pack.manifest.assets[0].checksum == pack.manifest.assets[1].checksum
    # ...but full verification does, and the library is never touched.
    with pytest.raises(DuplicateAssetError, match="identical audio content"):
        verify_result_pack(archive, job_pack=fx.job_zip)
    library = AssetLibrary(tmp_path / "library_dupe")
    with pytest.raises(DuplicateAssetError):
        import_result_pack(library, archive, job_pack=fx.job_zip)
    assert not library.root.exists()


def test_result_job_binding_rejects_model_prompt_seed_take_and_mapping_mismatches(tmp_path: Path):
    fx = make_result(tmp_path, name="binding")
    base = list(fx.assets)
    variants_dir = tmp_path / "variants"
    variants_dir.mkdir()

    def write_variant(name: str, assets: list) -> Path:
        manifest = AssetManifest(tuple(assets))
        active_names = {a.filename for a in manifest.assets if a.filename is not None}
        audio_map = {k: v for k, v in fx.audio_map.items() if k in active_names}
        path = variants_dir / f"{name}.zip"
        write_result_pack(path, manifest, fx.meta, audio_map)
        # Without a job pack these are structurally valid result packs.
        validate_result_pack(path)
        return path

    cases = [
        ("wrong_model_version", [replace(base[0], model_version="acestep-v15-other"), *base[1:]], "job preference"),
        ("wrong_provider", [replace(base[0], provider="OtherProvider"), *base[1:]], "job preference"),
        ("wrong_prompt", [replace(base[0], prompt_or_text="A completely different prompt."), *base[1:]], "prompt/text does not match"),
        ("wrong_asset_type", [replace(base[0], asset_type="ambient"), *base[1:]], "asset_type"),
        ("wrong_seed", [replace(base[0], seed=999), *base[1:]], "seed"),
        ("unknown_request_id", [replace(base[0], request_asset_id="ast_req_unknown_001"), *base[1:]], "does not map"),
        ("missing_request_id", [replace(base[0], request_asset_id=None), *base[1:]], "does not map"),
        ("missing_narration_take", base[:2], "asked for 1 take"),
    ]
    for name, assets, message in cases:
        variant = write_variant(name, assets)
        with pytest.raises(ImportArchiveError, match=message):
            validate_result_pack(variant, job_pack=fx.job_zip)
        with pytest.raises(ImportArchiveError, match=message):
            verify_result_pack(variant, job_pack=fx.job_zip)

    # More records for a request than the requested take count.
    extra_asset = replace(
        base[0],
        asset_id="res_900_music",
        filename="extra_take.wav",
    )
    manifest_audio = dict(fx.audio_map)
    manifest_audio["extra_take.wav"] = write_wav(
        variants_dir / "extra_take.wav", duration=0.25, channels=2, frequency=555.0
    )
    extra_asset = replace(
        extra_asset,
        checksum=Checksum(sha256_file(manifest_audio["extra_take.wav"])),
    )
    manifest = AssetManifest((base[0], extra_asset, base[1], base[2]))
    extra_path = variants_dir / "too_many_takes.zip"
    write_result_pack(extra_path, manifest, fx.meta, manifest_audio)
    validate_result_pack(extra_path)
    with pytest.raises(ImportArchiveError, match="asked for 2 take"):
        validate_result_pack(extra_path, job_pack=fx.job_zip)

    # A wrong job-pack checksum binds the result to a different job archive.
    wrong_checksum_meta = replace(fx.meta, job_pack_checksum=Checksum("0" * 64))
    wrong_checksum_path = variants_dir / "wrong_job_checksum.zip"
    write_result_pack(wrong_checksum_path, fx.manifest, wrong_checksum_meta, fx.audio_map)
    validate_result_pack(wrong_checksum_path)  # valid without a job pack
    with pytest.raises(ChecksumMismatchError, match="job_pack_checksum"):
        validate_result_pack(wrong_checksum_path, job_pack=fx.job_zip)
    # Supplying a JobSpec directly cannot check archive bytes, so binding checks still pass.
    assert validate_result_pack(fx.result_zip, job_pack=fx.job_spec).meta.job_pack_checksum is not None

    # Omitting the optional job-pack checksum still allows full job binding.
    no_checksum_meta = replace(fx.meta, job_pack_checksum=None)
    no_checksum_path = variants_dir / "no_job_checksum.zip"
    write_result_pack(no_checksum_path, fx.manifest, no_checksum_meta, fx.audio_map)
    assert validate_result_pack(no_checksum_path, job_pack=fx.job_zip).meta.job_pack_checksum is None


def test_import_result_conflicting_with_existing_library_is_atomic(tmp_path: Path):
    fx = make_result(tmp_path, name="conflict")
    first = fx.assets[0]
    assert first.filename is not None
    library = AssetLibrary(tmp_path / "library")
    # Pre-existing manual asset has the same audio bytes as the result's first file.
    existing = import_audio_file(library, fx.audio_map[first.filename], asset_id="ast_existing_001")
    assert existing.checksum == first.checksum
    manifest_before = library.manifest_path.read_bytes()
    files_before = sorted(p.name for p in library.audio_dir.iterdir())

    with pytest.raises(DuplicateAssetError) as excinfo:
        import_result_pack(library, fx.result_zip, job_pack=fx.job_zip)
    assert excinfo.value.existing_asset_id == "ast_existing_001"
    assert library.manifest_path.read_bytes() == manifest_before
    assert sorted(p.name for p in library.audio_dir.iterdir()) == files_before
    assert [a.asset_id for a in library.load().assets] == ["ast_existing_001"]


def test_result_meta_validation_and_defaults():
    meta = ResultMeta(job_id="job_demo_001", completed_at="2026-12-26T11:00:00+05:30")
    assert meta.completed_at == "2026-12-26T05:30:00Z"
    assert meta.result_version == 1
    assert meta.generator is None and meta.notes is None and meta.job_pack_checksum is None
    assert ResultMeta.from_dict(meta.to_dict()) == meta

    for overrides in (
        {"job_id": "bad id"},
        {"result_version": 2},
        {"result_version": True},
        {"completed_at": "2026-12-26T11:00:00"},
        {"generator": "   "},
        {"notes": "  "},
        {"job_pack_checksum": "not a checksum"},
    ):
        with pytest.raises(ImportArchiveError):
            ResultMeta(**{"job_id": "job_demo_001", **overrides})

    data = meta.to_dict()
    data["unexpected"] = 1
    with pytest.raises(ImportArchiveError, match="unknown field"):
        ResultMeta.from_dict(data)
    data = meta.to_dict()
    data.pop("generator")
    with pytest.raises(ImportArchiveError, match="missing required field"):
        ResultMeta.from_dict(data)
    data = meta.to_dict()
    data["job_pack_checksum"] = {"algorithm": "md5", "value": "a" * 32}
    with pytest.raises(ImportArchiveError, match="job_pack_checksum"):
        ResultMeta.from_dict(data)


def test_job_pack_spec_without_archive_cannot_verify_job_pack_checksum(tmp_path: Path):
    # Documents why a path is preferred for checksum binding, and that a wrong
    # job spec is still rejected by job-level field checks.
    fx = make_result(tmp_path, name="spec_binding")
    other_spec = build_job_spec(
        job_id="job_other_001",
        title="Another job",
        assets=(
            replace(fx.job_spec.assets[0], asset_id="ast_req_other_001"),
        ),
        model_preferences=(MUSIC_PREFERENCE,),
        created_at="2026-12-26T00:00:00Z",
    )
    with pytest.raises(ImportArchiveError):
        validate_result_pack(fx.result_zip, job_pack=other_spec)
    with pytest.raises(JobPackError):
        validate_result_pack(fx.result_zip, job_pack=123)  # type: ignore[arg-type]
