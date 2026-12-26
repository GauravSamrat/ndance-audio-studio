"""Manifest schema, required/optional metadata and conservative licence rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.errors import ManifestError
from app.project.manifest import (
    AssetManifest,
    AudioAsset,
    Checksum,
    LicenceInfo,
    load_manifest,
    save_manifest,
)

ASSET_FIELDS = (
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
)
LICENCE_FIELDS = (
    "name",
    "url",
    "commercial_use",
    "commercial_use_notes",
    "attribution_required",
    "attribution_text",
)
MIT = {
    "name": "MIT",
    "url": "https://opensource.org/license/mit",
    "commercial_use": "allowed",
    "commercial_use_notes": None,
    "attribution_required": True,
    "attribution_text": "ACE-Step 1.5 contributors, MIT License",
}


def manual_fields(**overrides):
    fields = {
        "asset_id": "ast_manual_001",
        "job_id": None,
        "request_asset_id": None,
        "filename": "ast_manual_001__song.wav",
        "asset_type": "music",
        "source_kind": "manual_import",
        "provider": "manual",
        "model_name": None,
        "model_version": None,
        "prompt_or_text": None,
        "seed": None,
        "licence": LicenceInfo.unknown(),
        "created_at": "2026-12-26T06:00:00+05:30",
        "sample_rate": 24_000,
        "channels": 1,
        "duration_seconds": 1.0,
        "checksum": Checksum("a" * 64),
        "generation_status": "imported",
    }
    fields.update(overrides)
    return fields


def manual_asset(**overrides) -> AudioAsset:
    return AudioAsset(**manual_fields(**overrides))


def generated_fields(**overrides):
    fields = {
        "asset_id": "ast_result_001",
        "job_id": "job_demo_001",
        "request_asset_id": "ast_req_music_001",
        "filename": "take_01.wav",
        "asset_type": "music",
        "source_kind": "generated",
        "provider": "ACE-Step",
        "model_name": "ACE-Step 1.5",
        "model_version": "acestep-v15-turbo",
        "prompt_or_text": "A warm dawn raga.",
        "seed": 1234,
        "licence": LicenceInfo(**MIT),
        "created_at": "2026-12-26T06:00:00+05:30",
        "sample_rate": 24_000,
        "channels": 2,
        "duration_seconds": 30.0,
        "checksum": Checksum("b" * 64),
        "generation_status": "completed",
    }
    fields.update(overrides)
    return fields


def generated_asset(**overrides) -> AudioAsset:
    return AudioAsset(**generated_fields(**overrides))


def manifest_with_asset(asset: AudioAsset) -> dict:
    return {"manifest_version": 1, "assets": [asset.to_dict()]}


def test_manual_asset_defaults_roundtrip_through_disk(tmp_path: Path):
    asset = manual_asset()
    manifest = AssetManifest(assets=(asset,))
    path = tmp_path / "manifest.json"
    save_manifest(manifest, path)
    loaded = load_manifest(path)

    assert loaded == manifest
    assert asset.created_at == "2026-12-26T00:30:00Z"  # normalized to UTC
    assert asset.source_kind == "manual_import"
    assert asset.model_name is None and asset.model_version is None
    assert asset.job_id is None and asset.seed is None
    assert asset.licence.name == "unknown"
    assert asset.licence.commercial_use == "unknown"
    assert asset.licence.attribution_required is None
    assert asset.licence.attribution_text is None
    assert asset.has_audio_file is True
    data = asset.to_dict()
    assert tuple(data) == ASSET_FIELDS
    assert tuple(data["licence"]) == LICENCE_FIELDS
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_optional_metadata_may_be_null_for_manual_imports():
    # prompt_or_text, model fields, job, seed and request are nullable optional facts.
    asset = manual_asset(prompt_or_text="Bought from a stock library in 2025.")
    assert asset.prompt_or_text == "Bought from a stock library in 2025."
    assert manual_asset(prompt_or_text=None).prompt_or_text is None
    data = AssetManifest.from_dict(manifest_with_asset(asset)).assets[0].to_dict()
    assert data["prompt_or_text"] == "Bought from a stock library in 2025."


@pytest.mark.parametrize("field", ASSET_FIELDS)
def test_every_asset_field_is_required(field: str):
    data = manual_fields()
    data.pop(field)
    with pytest.raises(ManifestError, match="missing required field"):
        AudioAsset.from_dict(data)


@pytest.mark.parametrize("field", LICENCE_FIELDS)
def test_every_licence_field_is_required(field: str):
    licence = manual_fields()["licence"].to_dict()
    licence.pop(field)
    data = manual_fields()
    data["licence"] = licence
    with pytest.raises(ManifestError, match="missing required field"):
        AudioAsset.from_dict(data)


@pytest.mark.parametrize("field", ["manifest_version", "assets"])
def test_manifest_top_level_fields_are_required(field: str):
    data = manifest_with_asset(manual_asset())
    data.pop(field)
    with pytest.raises(ManifestError, match="missing required field"):
        AssetManifest.from_dict(data)


def test_unknown_extra_fields_are_rejected_not_ignored():
    data = manifest_with_asset(manual_asset())
    data["unexpected"] = True
    with pytest.raises(ManifestError, match="unknown field"):
        AssetManifest.from_dict(data)

    data = manifest_with_asset(manual_asset())
    data["assets"][0]["bpm"] = 90
    with pytest.raises(ManifestError, match="unknown field"):
        AssetManifest.from_dict(data)

    data = manifest_with_asset(manual_asset())
    data["assets"][0]["licence"]["spdx"] = "MIT"
    with pytest.raises(ManifestError, match="unknown field"):
        AssetManifest.from_dict(data)


def test_unknown_licence_default_is_explicit_and_conservative():
    licence = LicenceInfo.unknown()
    assert licence.to_dict() == {
        "name": "unknown",
        "url": None,
        "commercial_use": "unknown",
        "commercial_use_notes": None,
        "attribution_required": None,
        "attribution_text": None,
    }
    assert LicenceInfo(name="UNKNOWN").name == "unknown"
    assert LicenceInfo(name="unknown", commercial_use="unknown").commercial_use == "unknown"


@pytest.mark.parametrize(
    "overrides",
    [
        {"commercial_use": "allowed"},
        {"commercial_use": "conditional", "commercial_use_notes": "Maybe free."},
        {"commercial_use": "not_allowed"},
        {"url": "https://example.com/licence"},
        {"attribution_required": False},
        {"attribution_required": True, "attribution_text": "Credit someone."},
        {"attribution_text": "Credit someone."},
    ],
)
def test_unknown_licence_can_never_assert_permission_or_attribution(overrides: dict):
    with pytest.raises(ManifestError):
        LicenceInfo(name="unknown", **overrides)


def test_known_licence_rules():
    mit = LicenceInfo(**MIT)
    assert mit.commercial_use == "allowed"
    assert mit.attribution_required is True

    with pytest.raises(ManifestError, match="attribution_text is required"):
        LicenceInfo(
            name="CC BY 4.0",
            url="https://creativecommons.org/licenses/by/4.0/",
            commercial_use="allowed",
            attribution_required=True,
        )
    with pytest.raises(ManifestError, match="must be null unless"):
        LicenceInfo(
            name="MIT",
            commercial_use="allowed",
            attribution_required=False,
            attribution_text="Do not use this text.",
        )
    with pytest.raises(ManifestError, match="must explain its conditions"):
        LicenceInfo(
            name="Stability AI Community License",
            url="https://stability.ai/community-license",
            commercial_use="conditional",
        )
    with pytest.raises(ManifestError, match="commercial_use must be one of"):
        LicenceInfo(name="MIT", commercial_use="probably_fine")
    with pytest.raises(ManifestError, match="must start with http"):
        LicenceInfo(name="MIT", url="ftp://example.com/licence")
    with pytest.raises(ManifestError, match="non-empty"):
        LicenceInfo(name="   ")

    conditional = LicenceInfo(
        name="Stability AI Community License",
        url="https://stability.ai/community-license",
        commercial_use="conditional",
        commercial_use_notes="Free below USD 1M annual revenue; registration/terms apply.",
        attribution_required=False,
    )
    assert conditional.commercial_use == "conditional"
    assert conditional.commercial_use_notes is not None


def test_checksum_validation_and_roundtrip():
    checksum = Checksum(value="AB" * 32)
    assert checksum.value == "ab" * 32
    assert checksum.to_dict() == {"algorithm": "sha256", "value": "ab" * 32}
    assert Checksum.from_dict(checksum.to_dict()) == checksum

    with pytest.raises(ManifestError, match="64-character"):
        Checksum(value="abc")
    with pytest.raises(ManifestError, match="64-character"):
        Checksum(value="g" * 64)
    with pytest.raises(ManifestError, match="sha256"):
        Checksum(value="a" * 64, algorithm="md5")


@pytest.mark.parametrize(
    "overrides",
    [
        {"model_name": "ACE-Step 1.5"},
        {"model_version": "acestep-v15-turbo"},
        {"seed": 7},
        {"job_id": "job_demo_001"},
        {"request_asset_id": "ast_req_music_001"},
        {"generation_status": "completed"},
        {"generation_status": "failed"},
        {"provider": "ACE-Step"},
        {"source_kind": "generated"},
    ],
)
def test_manual_import_cannot_claim_job_or_model_metadata(overrides: dict):
    with pytest.raises(ManifestError):
        manual_asset(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"job_id": None},
        {"model_name": None},
        {"model_version": None},
        {"prompt_or_text": None},
        {"provider": "manual"},
        {"generation_status": "imported"},
        {"seed": -1},
        {"seed": True},
        {"asset_type": "podcast"},
    ],
)
def test_generated_assets_require_job_model_and_prompt(overrides: dict):
    with pytest.raises(ManifestError):
        generated_asset(**overrides)


def test_generated_asset_may_omit_request_id_but_if_present_must_be_valid():
    asset = generated_asset(request_asset_id=None)
    assert asset.request_asset_id is None
    with pytest.raises(ManifestError):
        generated_asset(request_asset_id="../bad")


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_inactive_generated_assets_are_valid_without_audio_fields(status: str):
    asset = generated_asset(
        generation_status=status,
        filename=None,
        checksum=None,
        sample_rate=None,
        channels=None,
        duration_seconds=None,
    )
    assert asset.has_audio_file is False
    assert AssetManifest.from_dict(manifest_with_asset(asset)).assets[0] == asset

    with pytest.raises(ManifestError, match="must not include audio file fields"):
        generated_asset(generation_status=status, checksum=None, filename="stale.wav")
    with pytest.raises(ManifestError, match="must not include audio file fields"):
        generated_asset(generation_status=status, filename=None, sample_rate=24_000)
    with pytest.raises(ManifestError, match="job_id"):
        generated_asset(generation_status=status, job_id=None, filename=None)


@pytest.mark.parametrize(
    "overrides",
    [
        {"filename": None},
        {"checksum": None},
        {"sample_rate": None},
        {"channels": None},
        {"duration_seconds": None},
        {"filename": "../escape.wav"},
        {"filename": "folder/take.wav"},
        {"filename": "bad:name.wav"},
        {"filename": "CON.wav"},
        {"sample_rate": 0},
        {"channels": 0},
        {"duration_seconds": 0},
        {"duration_seconds": -1.0},
        {"duration_seconds": float("nan")},
        {"duration_seconds": float("inf")},
        {"provider": "   "},
        {"asset_id": "x"},
        {"generation_status": "done"},
        {"source_kind": "downloaded"},
    ],
)
def test_active_asset_field_validation(overrides: dict):
    with pytest.raises(ManifestError):
        generated_asset(**overrides)


def test_created_at_requires_timezone_and_normalizes_to_utc():
    asset = manual_asset(created_at="2026-12-26T11:00:00+05:30")
    assert asset.created_at == "2026-12-26T05:30:00Z"
    with pytest.raises(ManifestError, match="timezone"):
        manual_asset(created_at="2026-12-26T11:00:00")
    with pytest.raises(ManifestError, match="ISO-8601"):
        manual_asset(created_at="yesterday")


def test_manifest_rejects_duplicate_asset_ids():
    duplicate = manual_asset()
    with pytest.raises(ManifestError, match="duplicate asset_id"):
        AssetManifest(assets=(duplicate, duplicate))
    with pytest.raises(ManifestError, match="duplicate asset_id"):
        AssetManifest.from_dict(
            {"manifest_version": 1, "assets": [duplicate.to_dict(), duplicate.to_dict()]}
        )


@pytest.mark.parametrize("version", [0, 2, "1", True, None])
def test_manifest_version_is_strict(version):
    data = manifest_with_asset(manual_asset())
    data["manifest_version"] = version
    with pytest.raises(ManifestError, match="manifest_version"):
        AssetManifest.from_dict(data)


def test_manifest_rejects_wrong_container_types_and_empty_is_allowed():
    assert AssetManifest.from_dict({"manifest_version": 1, "assets": []}).assets == ()
    with pytest.raises(ManifestError):
        AssetManifest.from_dict({"manifest_version": 1, "assets": {}})
    with pytest.raises(ManifestError):
        AssetManifest.from_dict({"manifest_version": 1, "assets": ["not-an-object"]})
    with pytest.raises(ManifestError):
        AssetManifest.from_dict([])


def test_load_manifest_reports_io_json_encoding_and_nan_errors(tmp_path: Path):
    with pytest.raises(ManifestError, match="Cannot read"):
        load_manifest(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError, match="Invalid JSON"):
        load_manifest(bad_json)

    nan_json = tmp_path / "nan.json"
    nan_json.write_text('{"manifest_version": 1, "assets": NaN}', encoding="utf-8")
    with pytest.raises(ManifestError, match="non-standard JSON constant"):
        load_manifest(nan_json)

    bom_json = tmp_path / "bom.json"
    bom_json.write_bytes(b"\xef\xbb\xbf" + b'{"manifest_version": 1, "assets": []}')
    with pytest.raises(ManifestError):
        load_manifest(bom_json)

    bad_utf8 = tmp_path / "latin1.json"
    bad_utf8.write_bytes(b'{"manifest_version": 1, "assets": [], "x": "\xff"}')
    with pytest.raises(ManifestError, match="UTF-8"):
        load_manifest(bad_utf8)


def test_saved_json_is_deterministic(tmp_path: Path):
    manifest = AssetManifest(assets=(manual_asset(), generated_asset()))
    first = save_manifest(manifest, tmp_path / "one" / "manifest.json")
    second = save_manifest(manifest, tmp_path / "two" / "manifest.json")
    assert first.read_bytes() == second.read_bytes()
    assert json.loads(first.read_text(encoding="utf-8"))["manifest_version"] == 1
