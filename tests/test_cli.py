"""End-to-end tests for the Milestone 1 ``python -m app`` command line interface."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from support import make_result, make_zip, read_zip_entries, write_wav

V4_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PACK = (
    V4_ROOT
    / "examples"
    / "morning_in_the_himalayas"
    / "morning_in_the_himalayas_job_pack.zip"
)


def run_cli(*args: str | Path, cwd: Path = V4_ROOT) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, "-B", "-m", "app", *(str(arg) for arg in args)],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def run_json(*args: str | Path, cwd: Path = V4_ROOT) -> dict:
    result = run_cli(*args, cwd=cwd)
    assert result.returncode == 0, f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    return json.loads(result.stdout)


def test_help_lists_commands_and_missing_command_exits_2():
    result = run_cli("--help")
    assert result.returncode == 0
    for command in (
        "validate-manifest",
        "validate-job-pack",
        "extract-job-pack",
        "validate-result-pack",
        "verify-result-pack",
        "extract-result-pack",
        "import-audio",
        "import-result-pack",
        "verify-library",
    ):
        assert command in result.stdout

    missing = run_cli()
    assert missing.returncode == 2
    assert "usage:" in missing.stderr


def test_validate_manifest_cli(tmp_path: Path):
    source = write_wav(tmp_path / "song.wav", duration=0.2)
    library = tmp_path / "library"
    imported = run_json(
        "import-audio",
        source,
        "--library",
        library,
        "--asset-type",
        "music",
        "--prompt",
        "Manual reference recording.",
    )
    assert imported["imported"] is True
    asset = imported["asset"]
    assert asset["asset_type"] == "music"
    assert asset["provider"] == "manual"
    assert asset["generation_status"] == "imported"
    assert asset["licence"] == {
        "name": "unknown",
        "url": None,
        "commercial_use": "unknown",
        "commercial_use_notes": None,
        "attribution_required": None,
        "attribution_text": None,
    }
    assert asset["prompt_or_text"] == "Manual reference recording."
    assert asset["model_name"] is None and asset["seed"] is None

    manifest_path = library / "manifest.json"
    validated = run_json("validate-manifest", manifest_path)
    assert validated == {
        "manifest_version": 1,
        "valid": True,
        "asset_count": 1,
        "asset_ids": [asset["asset_id"]],
    }

    bad = json.loads(manifest_path.read_text(encoding="utf-8"))
    bad["assets"][0]["licence"]["commercial_use"] = "allowed"
    bad_path = tmp_path / "bad_manifest.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    result = run_cli("validate-manifest", bad_path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error: ")
    assert "unknown licence" in result.stderr

    missing = run_cli("validate-manifest", tmp_path / "missing.json")
    assert missing.returncode == 1 and missing.stderr.startswith("error: ")


def test_job_pack_cli_validate_and_extract(tmp_path: Path):
    summary = run_json("validate-job-pack", EXAMPLE_PACK)
    assert summary["valid"] is True
    assert summary["job_id"] == "job_morning_himalayas_001"
    assert summary["job_version"] == 1
    assert summary["asset_count"] == 3
    assert summary["total_takes"] == 4
    assert summary["asset_ids"] == [
        "ast_morning_music_001",
        "ast_morning_narration_001",
        "ast_morning_sfx_001",
    ]

    destination = tmp_path / "extracted" / "job"
    extracted = run_json("extract-job-pack", EXAMPLE_PACK, destination)
    assert extracted["extracted"] is True
    assert extracted["job_id"] == "job_morning_himalayas_001"
    assert Path(extracted["directory"]) == destination.resolve()
    assert (destination / "job.json").is_file()
    assert (destination / "README.txt").is_file()
    assert sorted(p.name for p in (destination / "prompts").iterdir()) == [
        "ast_morning_music_001.txt",
        "ast_morning_narration_001.txt",
        "ast_morning_sfx_001.txt",
    ]

    bad_zip = make_zip(
        tmp_path / "bad_job.zip",
        [("job.json", "{}"), ("../evil.txt", "payload")],
    )
    bad = run_cli("validate-job-pack", bad_zip)
    assert bad.returncode == 1
    assert bad.stdout == ""
    assert bad.stderr.startswith("error: ")

    bad_extract_dir = tmp_path / "should_not_exist"
    failed_extract = run_cli("extract-job-pack", bad_zip, bad_extract_dir)
    assert failed_extract.returncode == 1
    assert not bad_extract_dir.exists()
    assert not (tmp_path / "evil.txt").exists()


def test_import_audio_cli_explicit_licence_and_rejections(tmp_path: Path):
    library = tmp_path / "library"
    first = write_wav(tmp_path / "first.wav", duration=0.2, frequency=330.0)
    second = write_wav(tmp_path / "second.wav", duration=0.2, frequency=550.0)

    imported = run_json(
        "import-audio",
        first,
        "--library",
        library,
        "--asset-id",
        "ast_manual_001",
        "--asset-type",
        "narration",
        "--licence-name",
        "MIT",
        "--licence-url",
        "https://opensource.org/license/mit",
        "--commercial-use",
        "allowed",
        "--attribution-required",
        "true",
        "--attribution-text",
        "Example attribution, MIT",
    )
    assert imported["asset"]["asset_id"] == "ast_manual_001"
    assert imported["asset"]["licence"]["name"] == "MIT"
    assert imported["asset"]["licence"]["commercial_use"] == "allowed"
    assert imported["asset"]["licence"]["attribution_required"] is True
    assert imported["asset"]["licence"]["attribution_text"] == "Example attribution, MIT"
    assert (library / "audio" / "ast_manual_001__first.wav").is_file()

    conditional = run_json(
        "import-audio",
        second,
        "--library",
        library,
        "--asset-id",
        "ast_manual_002",
        "--licence-name",
        "Stability AI Community License",
        "--licence-url",
        "https://stability.ai/community-license",
        "--commercial-use",
        "conditional",
        "--commercial-notes",
        "Under USD 1M annual revenue; registration and terms apply.",
        "--attribution-required",
        "false",
    )
    assert conditional["asset"]["licence"]["commercial_use"] == "conditional"

    before = (library / "manifest.json").read_bytes()
    third = write_wav(tmp_path / "third.wav", duration=0.2, frequency=770.0)
    bad_cases = [
        (["--commercial-use", "allowed"], "licence-name is required"),
        (["--licence-name", "unknown", "--commercial-use", "allowed"], "unknown licence"),
        (["--licence-name", "MIT", "--attribution-required", "true"], "attribution_text"),
        (["--licence-name", "MIT", "--commercial-use", "conditional"], "commercial_use_notes"),
        (["--licence-name", "unknown", "--licence-url", "https://example.org"], "unknown licence"),
        (["--attribution-text", "orphan"], "licence-name is required"),
    ]
    for extra, message in bad_cases:
        result = run_cli("import-audio", third, "--library", library, *extra)
        assert result.returncode == 1, extra
        assert result.stdout == ""
        assert result.stderr.startswith("error: ")
        assert message in result.stderr
        assert (library / "manifest.json").read_bytes() == before

    bad_bool = run_cli(
        "import-audio", third, "--library", library, "--licence-name", "MIT",
        "--attribution-required", "yes",
    )
    assert bad_bool.returncode == 2
    assert "expected 'true' or 'false'" in bad_bool.stderr

    unsupported = tmp_path / "notes.txt"
    unsupported.write_text("not audio", encoding="utf-8")
    new_library = tmp_path / "untouched"
    result = run_cli("import-audio", unsupported, "--library", new_library)
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert not new_library.exists()

    duplicate = run_cli("import-audio", first, "--library", library)
    assert duplicate.returncode == 1
    assert "already exists" in duplicate.stderr
    assert (library / "manifest.json").read_bytes() == before


def test_result_pack_cli_verify_extract_import_and_library_verification(tmp_path: Path):
    fx = make_result(tmp_path, name="cli_result", include_failed=True)

    # validate-result-pack is metadata-level only.
    validated = run_json("validate-result-pack", fx.result_zip)
    assert validated["valid"] is True
    assert validated["job_id"] == fx.job_spec.job_id
    assert validated["asset_ids"] == [asset.asset_id for asset in fx.assets]
    assert validated["audio_files"] == sorted(fx.audio_map)
    assert "metadata" in validated["note"].lower()

    # Full verification checks checksums, audio facts and job binding.
    verified = run_json(
        "verify-result-pack", fx.result_zip, "--job-pack", fx.job_zip
    )
    assert verified["verified"] is True
    assert verified["asset_ids"] == [asset.asset_id for asset in fx.assets]
    assert verified["audio_files"] == sorted(fx.audio_map)

    extract_dir = tmp_path / "extracted_result"
    extracted = run_json(
        "extract-result-pack",
        fx.result_zip,
        extract_dir,
        "--job-pack",
        fx.job_zip,
    )
    assert extracted["verified"] is True
    assert Path(extracted["directory"]) == extract_dir.resolve()
    assert sorted(p.name for p in extract_dir.iterdir()) == sorted(
        {"result.json", "manifest.json"} | set(fx.audio_map)
    )
    assert sorted(Path(path).name for path in extracted["audio_files"]) == sorted(
        fx.audio_map
    )

    library = tmp_path / "library"
    imported = run_json(
        "import-result-pack",
        fx.result_zip,
        "--library",
        library,
        "--job-pack",
        fx.job_zip,
    )
    assert imported["imported"] is True
    assert imported["job_id"] == fx.job_spec.job_id
    assert imported["imported_asset_ids"] == ["res_001_music", "res_003_narration"]
    assert imported["inactive_asset_ids"] == ["res_002_music"]
    assert Path(imported["library_manifest"]) == library / "manifest.json"
    assert sorted(p.name for p in (library / "audio").iterdir()) == [
        "res_001_music__ast_req_music_001_take1.wav",
        "res_003_narration__ast_req_narration_001_take1.wav",
    ]

    verification = run_json("verify-library", "--library", library)
    assert verification == {
        "valid": True,
        "verified_asset_ids": ["res_001_music", "res_003_narration"],
        "failures": [],
    }

    # A second import is a duplicate and exits 1 without changing the library.
    manifest_before = (library / "manifest.json").read_bytes()
    duplicate = run_cli(
        "import-result-pack",
        fx.result_zip,
        "--library",
        library,
        "--job-pack",
        fx.job_zip,
    )
    assert duplicate.returncode == 1
    assert "already exists" in duplicate.stderr
    assert (library / "manifest.json").read_bytes() == manifest_before

    # Tamper with stored audio: verify-library reports the exact failure, exit 1.
    stored = library / "audio" / "res_001_music__ast_req_music_001_take1.wav"
    with stored.open("ab") as handle:
        handle.write(b"tamper")
    broken = run_cli("verify-library", "--library", library)
    assert broken.returncode == 1
    report = json.loads(broken.stdout)
    assert report["valid"] is False
    assert report["verified_asset_ids"] == ["res_003_narration"]
    assert len(report["failures"]) == 1
    assert report["failures"][0]["asset_id"] == "res_001_music"
    assert "Checksum mismatch" in report["failures"][0]["error"]

    empty = run_cli("verify-library", "--library", tmp_path / "no_library")
    assert empty.returncode == 1
    assert empty.stderr.startswith("error: ")


def test_result_pack_cli_metadata_validation_is_not_audio_verification(tmp_path: Path):
    fx = make_result(tmp_path, name="cli_tamper")
    entries = read_zip_entries(fx.result_zip)
    first = fx.assets[0]
    assert first.filename is not None
    replacement = write_wav(
        tmp_path / "replacement.wav", duration=0.25, channels=2, frequency=987.0
    )
    entries[first.filename] = replacement.read_bytes()
    tampered = make_zip(tmp_path / "tampered.zip", entries)

    # Same layout, valid JSON and matching audio metadata: metadata validation passes.
    metadata_only = run_cli("validate-result-pack", tampered, "--job-pack", fx.job_zip)
    assert metadata_only.returncode == 0, metadata_only.stderr
    assert json.loads(metadata_only.stdout)["valid"] is True

    # Full verification catches the changed bytes.
    verified = run_cli("verify-result-pack", tampered, "--job-pack", fx.job_zip)
    assert verified.returncode == 1
    assert verified.stdout == ""
    assert "Checksum mismatch" in verified.stderr

    destination = tmp_path / "never_extracted"
    extract_attempt = run_cli(
        "extract-result-pack", tampered, destination, "--job-pack", fx.job_zip
    )
    assert extract_attempt.returncode == 1
    assert "Checksum mismatch" in extract_attempt.stderr
    assert not destination.exists() or not any(destination.iterdir())

    library = tmp_path / "library"
    import_attempt = run_cli(
        "import-result-pack", tampered, "--library", library, "--job-pack", fx.job_zip
    )
    assert import_attempt.returncode == 1
    assert "Checksum mismatch" in import_attempt.stderr
    assert not (library / "manifest.json").exists()
    assert not (library / "audio").exists()

    binding_failure = run_cli("validate-result-pack", fx.result_zip, "--job-pack", tmp_path / "missing_job.zip")
    assert binding_failure.returncode == 1
    assert binding_failure.stderr.startswith("error: ")
