"""The checked-in Morning in the Himalayas example job pack is valid and reproducible."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from app.core.errors import JobPackError
from app.core.utils import sha256_file
from app.jobs.jobpack import (
    extract_job_pack,
    validate_job_pack,
    write_job_pack,
)
from support import read_zip_entries

V4_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = V4_ROOT / "examples" / "morning_in_the_himalayas"
EXAMPLE_ZIP = EXAMPLE_DIR / "morning_in_the_himalayas_job_pack.zip"
EXAMPLE_EXTRACTED = EXAMPLE_DIR / "job_pack"


def test_example_job_pack_is_valid_and_matches_contract():
    spec = validate_job_pack(EXAMPLE_ZIP)
    assert spec.job_version == 1
    assert spec.job_id == "job_morning_himalayas_001"
    assert spec.title == "Morning in the Himalayas"
    assert spec.created_at == "2026-12-26T00:30:00Z"
    assert spec.total_takes == 4
    assert [(a.asset_id, a.asset_type, a.take_count, a.seed) for a in spec.assets] == [
        ("ast_morning_music_001", "music", 2, None),
        ("ast_morning_narration_001", "narration", 1, None),
        ("ast_morning_sfx_001", "sfx", 1, 42),
    ]
    assert spec.assets[0].requested_duration_seconds == 30.0
    assert spec.assets[1].requested_duration_seconds == 12.0
    assert spec.assets[2].requested_duration_seconds == 8.0
    assert [p.asset_type for p in spec.model_preferences] == ["music", "narration", "sfx"]
    assert [(p.provider, p.model_name, p.model_version) for p in spec.model_preferences] == [
        ("ACE-Step", "ACE-Step 1.5", "acestep-v15-turbo"),
        ("Resemble AI", "Chatterbox Multilingual V3", "v3"),
        ("Stability AI", "Stable Audio 3", "stable-audio-3-small-sfx"),
    ]

    with zipfile.ZipFile(EXAMPLE_ZIP) as zf:
        infos = zf.infolist()
    names = [info.filename for info in infos]
    assert names == [
        "job.json",
        "README.txt",
        "prompts/ast_morning_music_001.txt",
        "prompts/ast_morning_narration_001.txt",
        "prompts/ast_morning_sfx_001.txt",
    ]
    assert all(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for info in infos)
    assert all(not name.lower().endswith((".wav", ".mp3", ".flac", ".ogg")) for name in names)

    entries = read_zip_entries(EXAMPLE_ZIP)
    job_text = entries["job.json"].decode("utf-8")
    job = json.loads(job_text)
    for asset, request in zip(job["assets"], spec.assets):
        assert "prompt" not in asset and "prompt_or_text" not in asset
        assert request.prompt not in job_text
        prompt_name = f"prompts/{asset['asset_id']}.txt"
        assert prompt_name in entries
        assert entries[prompt_name].decode("utf-8") == request.prompt
        assert asset["prompt_file"] == prompt_name
    readme = entries["README.txt"].decode("utf-8")
    assert "job_morning_himalayas_001" in readme
    assert "instructions only" in readme.lower()
    assert "Stability AI Community License" in readme or "licence" in readme.lower()
    assert "no audio" in readme.lower() or "no audio is generated" in readme.lower()

    # The archive has no unexpected executable or media members.
    assert all(not name.endswith((".py", ".exe", ".dll", ".sh", ".ps1")) for name in names)


def test_checked_in_extracted_folder_matches_archive_and_is_safe_to_rebuild(tmp_path: Path):
    entries = read_zip_entries(EXAMPLE_ZIP)
    for name, expected in entries.items():
        assert (EXAMPLE_EXTRACTED / name).read_bytes() == expected, name
    extracted_names = {
        p.relative_to(EXAMPLE_EXTRACTED).as_posix()
        for p in EXAMPLE_EXTRACTED.rglob("*")
        if p.is_file()
    }
    assert extracted_names == set(entries)

    spec = validate_job_pack(EXAMPLE_ZIP)
    rebuilt = write_job_pack(tmp_path / "rebuilt.zip", spec)
    assert rebuilt.read_bytes() == EXAMPLE_ZIP.read_bytes()
    assert sha256_file(rebuilt) == sha256_file(EXAMPLE_ZIP)

    # Extraction is repeatable and deterministic.
    destination_a = tmp_path / "a"
    destination_b = tmp_path / "b"
    extract_job_pack(EXAMPLE_ZIP, destination_a)
    extract_job_pack(rebuilt, destination_b)
    for name in entries:
        assert (destination_a / name).read_bytes() == (destination_b / name).read_bytes() == entries[name]


def test_example_builder_script_reproduces_checked_in_archive_without_model_calls():
    script = EXAMPLE_DIR / "build_example.py"
    source = script.read_text(encoding="utf-8")
    for forbidden in (
        "from_pretrained",
        "generate_music",
        ".generate(",
        "import torch",
        "import requests",
        "subprocess",
        "pip install",
        "huggingface_hub",
    ):
        assert forbidden not in source
    # Only standard library plus app imports; path setup is local to the example.
    assert "from app.jobs.jobpack import" in source
    assert "ARCHIVE_PATH = HERE / \"morning_in_the_himalayas_job_pack.zip\"" in source


def test_corrupting_example_job_pack_is_detected(tmp_path: Path):
    payload = read_zip_entries(EXAMPLE_ZIP)
    job = json.loads(payload["job.json"].decode("utf-8"))
    job["assets"][0]["take_count"] = 9
    payload["job.json"] = json.dumps(job).encode("utf-8")
    from support import make_zip

    bad = make_zip(tmp_path / "bad_example.zip", payload)
    with pytest.raises(JobPackError, match="take_count"):
        validate_job_pack(bad)
