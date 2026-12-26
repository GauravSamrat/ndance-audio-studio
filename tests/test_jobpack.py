"""Job pack creation, validation, extraction and unsafe-archive handling."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from app.core.errors import JobPackError
from app.core.utils import sha256_file
from app.jobs.jobpack import (
    AssetRequest,
    JobSpec,
    ModelPreference,
    build_job_spec,
    create_job_pack,
    extract_job_pack,
    job_pack_files,
    new_asset_request,
    read_job_pack,
    validate_job_pack,
    write_job_pack,
)
from support import MUSIC_PREFERENCE, make_zip, read_zip_entries


def request(**overrides) -> AssetRequest:
    fields = {
        "asset_id": "ast_req_001",
        "asset_type": "music",
        "title": "Dawn theme",
        "prompt": "Warm dawn raga with bansuri and soft strings.",
        "requested_duration_seconds": 30.0,
        "take_count": 2,
        "seed": 1234,
    }
    fields.update(overrides)
    return AssetRequest(**fields)


def spec(**overrides) -> JobSpec:
    fields = {
        "job_id": "job_demo_001",
        "title": "Morning in the Himalayas",
        "model_preferences": (MUSIC_PREFERENCE,),
        "assets": (request(),),
        "created_at": "2026-12-26T06:00:00+05:30",
        "notes": "A calm sunrise.",
    }
    fields.update(overrides)
    return JobSpec(**fields)


def base_job_files() -> dict[str, bytes]:
    return job_pack_files(spec())


def test_create_job_pack_layout_and_roundtrip(tmp_path: Path):
    archive = tmp_path / "job.zip"
    from support import NARRATION_PREFERENCE

    narration = request(
        asset_id="ast_req_narration_001",
        asset_type="narration",
        title="Greeting",
        prompt="Good morning. Breathe slowly.",
        requested_duration_seconds=8.5,
        take_count=1,
        seed=None,
    )
    created = create_job_pack(
        archive,
        job_id="job_demo_001",
        title="Morning in the Himalayas",
        notes="Two deliverables.",
        assets=[request(), narration],
        model_preferences=[MUSIC_PREFERENCE, NARRATION_PREFERENCE],
        created_at="2026-12-26T06:00:00+05:30",
    )

    assert created.job_id == "job_demo_001"
    assert created.created_at == "2026-12-26T00:30:00Z"
    assert created.total_takes == 3
    assert [a.asset_id for a in created.assets] == ["ast_req_001", "ast_req_narration_001"]

    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert names == [
        "job.json",
        "README.txt",
        "prompts/ast_req_001.txt",
        "prompts/ast_req_narration_001.txt",
    ]
    assert all(not name.endswith("/") for name in names)
    assert all(not name.lower().endswith((".wav", ".mp3", ".flac", ".ogg")) for name in names)

    entries = read_zip_entries(archive)
    job = json.loads(entries["job.json"].decode("utf-8"))
    assert job["job_version"] == 1
    assert job["job_id"] == "job_demo_001"
    assert job["notes"] == "Two deliverables."
    assert job["assets"][0] == {
        "asset_id": "ast_req_001",
        "asset_type": "music",
        "title": "Dawn theme",
        "prompt_file": "prompts/ast_req_001.txt",
        "requested_duration_seconds": 30.0,
        "take_count": 2,
        "seed": 1234,
    }
    assert job["model_preferences"] == [
        MUSIC_PREFERENCE.to_dict(),
        NARRATION_PREFERENCE.to_dict(),
    ]
    assert job["assets"][1]["seed"] is None
    assert entries["prompts/ast_req_001.txt"].decode("utf-8") == (
        "Warm dawn raga with bansuri and soft strings."
    )
    assert "Good morning. Breathe slowly." not in entries["README.txt"].decode("utf-8")
    assert "instructions only" in entries["README.txt"].decode("utf-8")
    assert "job_demo_001" in entries["README.txt"].decode("utf-8")
    assert validate_job_pack(archive) == created
    assert read_job_pack(archive) == created


def test_prompt_lives_only_in_prompt_file_with_unicode_and_newlines(tmp_path: Path):
    prompt = "  प्रातःकाल की शांत धुन\nwith bansuri, 20% softer  "
    archive = tmp_path / "job.zip"
    created = create_job_pack(
        archive,
        job_id="job_unicode_001",
        title="सुबह",
        assets=[request(asset_id="ast_req_hindi_001", prompt=prompt, seed=None)],
        model_preferences=[MUSIC_PREFERENCE],
        created_at="2026-12-26T00:30:00Z",
    )
    assert created.assets[0].prompt == prompt.strip()
    entries = read_zip_entries(archive)
    job_text = entries["job.json"].decode("utf-8")
    assert "bansuri, 20% softer" not in job_text
    assert entries["prompts/ast_req_hindi_001.txt"].decode("utf-8") == prompt.strip()
    assert read_job_pack(archive).assets[0].prompt == prompt.strip()


def test_ids_are_fresh_by_default_and_explicit_packs_are_deterministic(tmp_path: Path):
    first = build_job_spec(
        title="One",
        assets=[new_asset_request(asset_type="music", title="A", prompt="p", requested_duration_seconds=5)],
        model_preferences=[MUSIC_PREFERENCE],
        created_at="2026-12-26T00:00:00Z",
    )
    second = build_job_spec(
        title="One",
        assets=[new_asset_request(asset_type="music", title="A", prompt="p", requested_duration_seconds=5)],
        model_preferences=[MUSIC_PREFERENCE],
        created_at="2026-12-26T00:00:00Z",
    )
    assert first.job_id != second.job_id
    assert first.assets[0].asset_id != second.assets[0].asset_id
    assert first.job_id.startswith("job_") and first.assets[0].asset_id.startswith("ast_")

    stable = spec()
    zip_a = write_job_pack(tmp_path / "a.zip", stable)
    zip_b = write_job_pack(tmp_path / "b.zip", stable)
    assert zip_a.read_bytes() == zip_b.read_bytes()
    assert sha256_file(zip_a) == sha256_file(zip_b)


def test_duplicate_ids_preferences_and_missing_preferences_are_rejected(tmp_path: Path):
    with pytest.raises(JobPackError, match="duplicate asset_id"):
        spec(assets=(request(), request()))
    with pytest.raises(JobPackError, match="Duplicate model preference"):
        spec(model_preferences=(MUSIC_PREFERENCE, MUSIC_PREFERENCE))
    with pytest.raises(JobPackError, match="No model preference"):
        spec(assets=(request(), request(asset_id="ast_req_002", asset_type="narration")))
    with pytest.raises(JobPackError, match="at least one model preference"):
        spec(model_preferences=())
    with pytest.raises(JobPackError, match="at least one requested asset"):
        spec(assets=())
    with pytest.raises(JobPackError):
        spec(job_id="bad id")
    with pytest.raises(JobPackError):
        spec(title="   ")
    with pytest.raises(JobPackError, match="created_at"):
        spec(created_at="2026-12-26T06:00:00")
    with pytest.raises(JobPackError):
        spec(job_version=2)
    assert spec(notes=None).notes is None
    assert spec(job_id="job_ok").job_id == "job_ok"

    # The same request ID in two different job packs is allowed; IDs are unique per job.
    other = build_job_spec(
        title="Other",
        assets=[request()],
        model_preferences=[MUSIC_PREFERENCE],
    )
    assert other.assets[0].asset_id == "ast_req_001"
    assert other.job_id != spec().job_id


@pytest.mark.parametrize(
    "overrides",
    [
        {"take_count": 0},
        {"take_count": 9},
        {"take_count": True},
        {"requested_duration_seconds": 0},
        {"requested_duration_seconds": -2},
        {"requested_duration_seconds": 600.5},
        {"requested_duration_seconds": True},
        {"requested_duration_seconds": float("nan")},
        {"requested_duration_seconds": float("inf")},
        {"prompt": ""},
        {"prompt": "   \n\t "},
        {"prompt": "x" * 20_001},
        {"seed": -1},
        {"seed": True},
        {"seed": 2**63},
        {"title": " "},
        {"asset_type": "podcast"},
        {"asset_id": "a"},
        {"asset_id": "../evil"},
        {"asset_type": ["music"]},
    ],
)
def test_asset_request_validation_bounds(overrides: dict):
    with pytest.raises(JobPackError):
        request(**overrides)


@pytest.mark.parametrize("bad_provider", ["", "   ", "manual"])
def test_model_preference_validation(bad_provider: str):
    with pytest.raises(JobPackError):
        ModelPreference("music", bad_provider, "Model", "1.0")
    with pytest.raises(JobPackError):
        ModelPreference("podcast", "Provider", "Model", "1.0")
    with pytest.raises(JobPackError):
        ModelPreference("music", "Provider", " ", "1.0")
    with pytest.raises(JobPackError):
        ModelPreference.from_dict(
            {
                "asset_type": "music",
                "provider": "P",
                "model_name": "M",
                "model_version": "1",
                "extra": True,
            }
        )


@pytest.mark.parametrize(
    "field", ["job_version", "job_id", "title", "created_at", "notes", "model_preferences", "assets"]
)
def test_job_json_requires_every_field(field: str, tmp_path: Path):
    entries = base_job_files()
    data = json.loads(entries["job.json"])
    data.pop(field)
    entries["job.json"] = json.dumps(data).encode("utf-8")
    archive = make_zip(tmp_path / "missing_field.zip", entries)
    with pytest.raises(JobPackError, match="missing required field"):
        validate_job_pack(archive)


def test_job_json_rejects_unknown_fields_and_bad_types(tmp_path: Path):
    entries = base_job_files()
    data = json.loads(entries["job.json"])

    extra = dict(data, unexpected=True)
    archive = make_zip(tmp_path / "extra.zip", {**entries, "job.json": json.dumps(extra)})
    with pytest.raises(JobPackError, match="unknown field"):
        validate_job_pack(archive)

    extra_asset = json.loads(json.dumps(data))
    extra_asset["assets"][0]["bpm"] = 120
    archive = make_zip(tmp_path / "extra_asset.zip", {**entries, "job.json": json.dumps(extra_asset)})
    with pytest.raises(JobPackError, match="unknown field"):
        validate_job_pack(archive)

    for bad_value, message in [
        ([], "must be a JSON object"),
        ({**data, "assets": {}}, "must be a list"),
        ({**data, "model_preferences": "music"}, "must be a list"),
        ({**data, "assets": ["not-an-object"]}, "must be a JSON object"),
        ({**data, "assets": [{**data["assets"][0], "prompt_file": "prompts/other.txt"}]}, "Missing prompt file"),
    ]:
        archive = make_zip(tmp_path / f"bad_{abs(hash(str(bad_value))) % 100000}.zip", {**entries, "job.json": json.dumps(bad_value)})
        with pytest.raises(JobPackError, match=message):
            validate_job_pack(archive)


def test_prompt_file_naming_and_presence_rules(tmp_path: Path):
    # Direct dataclass construction always derives prompts/<asset_id>.txt.
    asset = request()
    assert asset.prompt_file == "prompts/ast_req_001.txt"
    raw = asset.to_dict()
    with pytest.raises(JobPackError, match="prompt_file"):
        AssetRequest.from_dict({**raw, "prompt_file": "prompts/ast_other.txt"}, "text")

    with pytest.raises(JobPackError, match="Missing prompt file"):
        JobSpec.from_job_dict(spec().to_job_dict(), {})
    with pytest.raises(JobPackError, match="not referenced"):
        JobSpec.from_job_dict(
            spec().to_job_dict(),
            {
                "prompts/ast_req_001.txt": "p",
                "prompts/ast_extra_001.txt": "unused",
            },
        )
    with pytest.raises(JobPackError):
        JobSpec.from_job_dict(spec().to_job_dict(), {"prompts/ast_req_001.txt": 123})


@pytest.mark.parametrize(
    "missing",
    ["job.json", "prompts/ast_req_001.txt"],
)
def test_job_pack_missing_required_members(missing: str, tmp_path: Path):
    entries = base_job_files()
    entries.pop(missing)
    archive = make_zip(tmp_path / "missing.zip", entries)
    with pytest.raises(JobPackError, match="[Mm]issing"):
        validate_job_pack(archive)


def test_job_pack_extra_and_unreferenced_files_are_rejected(tmp_path: Path):
    entries = base_job_files()

    archive = make_zip(tmp_path / "extra.zip", {**entries, "notes/extra.txt": "hidden"})
    with pytest.raises(JobPackError, match="Unexpected file"):
        validate_job_pack(archive)

    archive = make_zip(
        tmp_path / "extra_prompt.zip",
        {**entries, "prompts/ast_extra_001.txt": "unused prompt"},
    )
    with pytest.raises(JobPackError, match="not referenced"):
        validate_job_pack(archive)

    # A known prompt text stored under the wrong file name is unexpected too.
    wrong_name = {key: value for key, value in entries.items() if key != "prompts/ast_req_001.txt"}
    wrong_name["prompts/ast_wrong_001.txt"] = entries["prompts/ast_req_001.txt"]
    archive = make_zip(tmp_path / "wrong_name.zip", wrong_name)
    with pytest.raises(JobPackError, match="Missing prompt file|not referenced"):
        validate_job_pack(archive)


@pytest.mark.parametrize(
    "evil_name",
    [
        "../evil.txt",
        "prompts/../../evil.txt",
        "/absolute.txt",
        "C:/drive.txt",
        "prompts\\evil.txt",
        "./job.json",
        "prompts//evil.txt",
        "prompts/evil.txt/",
    ],
)
def test_unsafe_archive_member_names_are_rejected_before_extraction(evil_name: str, tmp_path: Path):
    entries = base_job_files()
    items = list(entries.items()) + [(evil_name, b"payload")]
    archive = make_zip(tmp_path / "evil.zip", items)
    with pytest.raises(JobPackError):
        validate_job_pack(archive)

    destination = tmp_path / "out" / "nested"
    with pytest.raises(JobPackError):
        extract_job_pack(archive, destination)
    assert not (tmp_path / "out" / "evil.txt").exists()
    assert not (tmp_path / "evil.txt").exists()
    assert not destination.exists()


def test_directory_and_duplicate_entries_are_rejected(tmp_path: Path):
    entries = base_job_files()
    archive = make_zip(tmp_path / "dir.zip", list(entries.items()) + [("prompts/", b"")])
    with pytest.raises(JobPackError, match="Directory entries"):
        validate_job_pack(archive)

    archive = make_zip(
        tmp_path / "dup.zip",
        list(entries.items()) + [("job.json", entries["job.json"])],
    )
    with pytest.raises(JobPackError, match="duplicate member"):
        validate_job_pack(archive)


def test_bad_json_encoding_and_prompt_contents(tmp_path: Path):
    entries = base_job_files()

    archive = make_zip(tmp_path / "bad_json.zip", {**entries, "job.json": "{broken"})
    with pytest.raises(JobPackError, match="Invalid JSON"):
        validate_job_pack(archive)

    job = json.loads(entries["job.json"])
    nan_text = json.dumps(job).replace('"take_count": 2', '"take_count": NaN', 1)
    archive = make_zip(tmp_path / "nan.zip", {**entries, "job.json": nan_text})
    with pytest.raises(JobPackError, match="non-standard JSON constant"):
        validate_job_pack(archive)

    bom = b"\xef\xbb\xbf" + entries["job.json"]
    archive = make_zip(tmp_path / "bom.zip", {**entries, "job.json": bom})
    with pytest.raises(JobPackError, match="byte-order mark"):
        validate_job_pack(archive)

    archive = make_zip(tmp_path / "bad_utf8.zip", {**entries, "prompts/ast_req_001.txt": b"\xff\xfe"})
    with pytest.raises(JobPackError, match="UTF-8"):
        validate_job_pack(archive)

    archive = make_zip(tmp_path / "blank_prompt.zip", {**entries, "prompts/ast_req_001.txt": " \n\t "})
    with pytest.raises(JobPackError, match="prompt must not be empty"):
        validate_job_pack(archive)

    archive = make_zip(tmp_path / "readme_utf8.zip", {**entries, "README.txt": b"\xff"})
    with pytest.raises(JobPackError, match="README.txt"):
        validate_job_pack(archive)


def test_non_zip_empty_zip_and_oversized_archive_are_rejected(tmp_path: Path):
    not_zip = tmp_path / "not.zip"
    not_zip.write_bytes(b"this is not a zip archive")
    with pytest.raises(JobPackError):
        validate_job_pack(not_zip)
    with pytest.raises(JobPackError, match="does not exist"):
        validate_job_pack(tmp_path / "missing.zip")

    empty = make_zip(tmp_path / "empty.zip", [])
    with pytest.raises(JobPackError, match="empty"):
        validate_job_pack(empty)

    # Many harmless-looking extra prompts still hit the entry/uncompressed limits.
    entries = base_job_files()
    oversized = dict(entries)
    for index in range(1001):
        oversized[f"prompts/ast_extra_{index:04d}.txt"] = "x"
    big = make_zip(tmp_path / "many.zip", oversized)
    with pytest.raises(JobPackError, match="limit|entries"):
        validate_job_pack(big)


def test_extract_job_pack_writes_known_files_and_is_repeatable(tmp_path: Path):
    stable = spec()
    archive = write_job_pack(tmp_path / "job.zip", stable)
    dest = tmp_path / "nested" / "extracted"
    first = extract_job_pack(archive, dest)
    assert first.spec == stable
    assert first.directory == dest.resolve()

    expected = job_pack_files(stable)
    for name, data in expected.items():
        assert (dest / name).read_bytes() == data
    assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()) == sorted(expected)

    # A second extraction replaces known files (including manual edits) atomically.
    (dest / "prompts" / "ast_req_001.txt").write_text("tampered", encoding="utf-8")
    second = extract_job_pack(archive, dest)
    assert second.spec == stable
    assert (dest / "prompts" / "ast_req_001.txt").read_text(encoding="utf-8") == request().prompt

    as_file = tmp_path / "a_file"
    as_file.write_text("not a directory", encoding="utf-8")
    with pytest.raises(JobPackError, match="not a directory"):
        extract_job_pack(archive, as_file)


def test_readme_is_optional_when_reading_an_existing_pack(tmp_path: Path):
    entries = base_job_files()
    entries.pop("README.txt")
    archive = make_zip(tmp_path / "no_readme.zip", entries)
    assert validate_job_pack(archive) == spec()
    destination = tmp_path / "out"
    extract_job_pack(archive, destination)
    assert not (destination / "README.txt").exists()
    assert (destination / "job.json").exists()
