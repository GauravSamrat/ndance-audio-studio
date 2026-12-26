"""Audio probing, manual import, checksum verification and duplicate detection."""

from __future__ import annotations

import array
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from app.audio.probe import probe_audio
from app.audio.verify import verify_audio_asset
from app.core.errors import (
    AssetVerificationError,
    AudioImportError,
    ChecksumMismatchError,
    DuplicateAssetError,
    ManifestError,
    UnsupportedAudioError,
)
from app.core.utils import sha256_file
from app.importer import import_audio_file
from app.library import AssetLibrary
from app.library.library import stored_filename
from app.project.manifest import Checksum, LicenceInfo
from support import MIT_LICENCE, write_wav


def test_probe_reads_wav_metadata_without_third_party_packages(tmp_path: Path):
    wav = write_wav(tmp_path / "stereo.WAV", duration=0.5, sample_rate=48_000, channels=2)
    info = probe_audio(wav)
    assert info.sample_rate == 48_000
    assert info.channels == 2
    assert info.frames == 24_000
    assert info.duration_seconds == pytest.approx(0.5)
    assert info.format == "WAV"

    mono = write_wav(tmp_path / "mono.wav", duration=0.25, sample_rate=24_000, channels=1)
    mono_info = probe_audio(str(mono))
    assert (mono_info.sample_rate, mono_info.channels, mono_info.frames) == (24_000, 1, 6_000)


def test_unsupported_files_are_rejected(tmp_path: Path):
    text = tmp_path / "notes.txt"
    text.write_text("not audio", encoding="utf-8")
    fake_wav = tmp_path / "fake.wav"
    fake_wav.write_text("not a wave file", encoding="utf-8")
    empty = write_wav(tmp_path / "empty.wav", duration=0.0)
    three_channel = write_wav(tmp_path / "three.wav", duration=0.1, channels=3)
    no_extension = tmp_path / "audio"
    no_extension.write_bytes(b"RIFF")
    directory_named_wav = tmp_path / "folder.wav"
    directory_named_wav.mkdir()
    aiff = tmp_path / "song.aiff"
    aiff.write_bytes(b"FORM....AIFF")

    for path in (
        text,
        fake_wav,
        empty,
        three_channel,
        no_extension,
        directory_named_wav,
        aiff,
        tmp_path / "missing.wav",
        tmp_path / "fake.mp3",
        tmp_path / "fake.flac",
        tmp_path / "fake.ogg",
    ):
        with pytest.raises(UnsupportedAudioError):
            probe_audio(path)
        with pytest.raises(AudioImportError):
            probe_audio(path)


def test_optional_soundfile_enables_flac_and_enforces_extension(tmp_path: Path):
    sf = pytest.importorskip("soundfile")
    samples = array.array("f", [0.0, 0.1, 0.2, -0.1] * 6_000)  # 24,000 frames, mono
    flac = tmp_path / "tone.flac"
    sf.write(str(flac), samples, 24_000, format="FLAC")

    info = probe_audio(flac)
    assert info.format == "FLAC"
    assert info.sample_rate == 24_000
    assert info.channels == 1
    assert info.frames == 24_000
    assert info.duration_seconds == pytest.approx(1.0)

    mislabelled = tmp_path / "tone.wav"  # actually FLAC inside
    shutil.copyfile(flac, mislabelled)
    with pytest.raises(UnsupportedAudioError):
        probe_audio(mislabelled)


def test_manual_import_records_unknown_licence_and_unavailable_model_info(tmp_path: Path):
    source = write_wav(tmp_path / "Dawn Song.wav", duration=0.4, sample_rate=24_000, channels=2)
    lib = AssetLibrary(tmp_path / "library")

    asset = import_audio_file(lib, source, asset_type="music")

    assert asset.asset_id.startswith("ast_")
    assert asset.filename == f"{asset.asset_id}__Dawn_Song.wav"
    assert asset.asset_type == "music"
    assert asset.source_kind == "manual_import"
    assert asset.provider == "manual"
    assert asset.job_id is None
    assert asset.request_asset_id is None
    assert asset.model_name is None
    assert asset.model_version is None
    assert asset.prompt_or_text is None
    assert asset.seed is None
    assert asset.generation_status == "imported"
    assert asset.sample_rate == 24_000
    assert asset.channels == 2
    assert asset.duration_seconds == pytest.approx(0.4)
    assert asset.checksum == Checksum(sha256_file(source))
    # The unknown licence is explicit and is never converted into permission.
    assert asset.licence.name == "unknown"
    assert asset.licence.url is None
    assert asset.licence.commercial_use == "unknown"
    assert asset.licence.attribution_required is None
    assert asset.licence.attribution_text is None

    stored = lib.audio_dir / asset.filename
    assert stored.read_bytes() == source.read_bytes()
    assert lib.load().assets == (asset,)
    assert lib.verify_asset(asset.asset_id) == probe_audio(source)
    assert (lib.audio_dir / stored_filename(asset.asset_id, "Dawn Song.wav")).exists()


def test_manual_import_can_record_explicit_known_licence(tmp_path: Path):
    source = write_wav(tmp_path / "narr.wav")
    lib = AssetLibrary(tmp_path / "library")
    asset = import_audio_file(
        lib,
        source,
        asset_type="narration",
        prompt_or_text="Archival recording supplied by the studio.",
        licence=MIT_LICENCE,
        asset_id="ast_narr_001",
    )
    assert asset.asset_id == "ast_narr_001"
    assert asset.filename == "ast_narr_001__narr.wav"
    assert asset.prompt_or_text == "Archival recording supplied by the studio."
    assert asset.licence == MIT_LICENCE
    assert lib.load().by_id["ast_narr_001"] == asset

    conditional = LicenceInfo(
        name="Stability AI Community License",
        url="https://stability.ai/community-license",
        commercial_use="conditional",
        commercial_use_notes="Conditions apply; check current licence terms.",
        attribution_required=False,
    )
    second_source = write_wav(tmp_path / "narr2.wav", frequency=660.0)
    second = import_audio_file(lib, second_source, licence=conditional, asset_id="ast_cond_001")
    assert second.licence.commercial_use == "conditional"
    assert second.licence.commercial_use_notes.startswith("Conditions apply")
    with pytest.raises(DuplicateAssetError):
        import_audio_file(lib, source, asset_id="ast_dup_001")


def test_manual_import_rejects_unsupported_or_invalid_input_without_writing(tmp_path: Path):
    lib = AssetLibrary(tmp_path / "library")
    text = tmp_path / "notes.txt"
    text.write_text("not audio", encoding="utf-8")
    with pytest.raises(UnsupportedAudioError):
        import_audio_file(lib, text)
    assert not lib.root.exists()

    wav = write_wav(tmp_path / "song.wav")
    with pytest.raises(AudioImportError):
        import_audio_file(lib, wav, asset_type="podcast")
    with pytest.raises(ManifestError):
        import_audio_file(lib, wav, prompt_or_text="   ")
    with pytest.raises(ManifestError, match="LicenceInfo"):
        import_audio_file(lib, wav, licence={"name": "unknown"})  # type: ignore[arg-type]
    with pytest.raises(AudioImportError):
        import_audio_file(lib, wav, asset_id="../bad")
    assert not lib.root.exists()


def test_duplicate_asset_id_and_duplicate_content_are_both_rejected(tmp_path: Path):
    lib = AssetLibrary(tmp_path / "library")
    first_source = write_wav(tmp_path / "song.wav", duration=0.2, frequency=440)
    first = import_audio_file(lib, first_source, asset_id="ast_first_001")
    before = lib.manifest_path.read_bytes()
    before_files = sorted(p.name for p in lib.audio_dir.iterdir())

    # Same bytes under a different name and ID -> content duplicate.
    copy_source = write_wav(tmp_path / "copy_of_song.wav", duration=0.2, frequency=440)
    assert sha256_file(copy_source) == first.checksum.value
    with pytest.raises(DuplicateAssetError) as excinfo:
        import_audio_file(lib, copy_source, asset_id="ast_second_001")
    assert excinfo.value.existing_asset_id == "ast_first_001"
    assert lib.manifest_path.read_bytes() == before
    assert sorted(p.name for p in lib.audio_dir.iterdir()) == before_files

    # Different audio with an already-used ID -> ID duplicate.
    different_source = write_wav(tmp_path / "different.wav", duration=0.2, frequency=880)
    with pytest.raises(DuplicateAssetError) as excinfo:
        import_audio_file(lib, different_source, asset_id="ast_first_001")
    assert excinfo.value.existing_asset_id == "ast_first_001"
    assert lib.manifest_path.read_bytes() == before
    assert sorted(p.name for p in lib.audio_dir.iterdir()) == before_files
    assert lib.load().assets == (first,)


def test_verify_detects_checksum_metadata_and_missing_file_problems(tmp_path: Path):
    source = write_wav(tmp_path / "song.wav", duration=0.5, sample_rate=24_000, channels=1)
    lib = AssetLibrary(tmp_path / "library")
    asset = import_audio_file(lib, source)
    stored = lib.audio_dir / asset.filename

    assert verify_audio_asset(asset, stored).sample_rate == 24_000

    with pytest.raises(AssetVerificationError, match="Sample rate mismatch"):
        verify_audio_asset(replace(asset, sample_rate=48_000), stored)
    with pytest.raises(AssetVerificationError, match="Channel count mismatch"):
        verify_audio_asset(replace(asset, channels=2), stored)
    with pytest.raises(AssetVerificationError, match="Duration mismatch"):
        verify_audio_asset(replace(asset, duration_seconds=2.0), stored)
    with pytest.raises(ChecksumMismatchError, match="Checksum mismatch"):
        verify_audio_asset(replace(asset, checksum=Checksum("0" * 64)), stored)

    # Tamper with the stored audio: checksum must fail.
    write_wav(stored, duration=0.5, sample_rate=24_000, channels=1, frequency=880)
    with pytest.raises(ChecksumMismatchError):
        lib.verify_asset(asset.asset_id)

    # A missing file is an import/verification error, not a silent skip.
    stored.unlink()
    with pytest.raises(UnsupportedAudioError):
        lib.verify_asset(asset.asset_id)


def test_stored_filenames_are_portable_and_collision_free():
    assert stored_filename("ast_x_001", "Dawn Song.WAV") == "ast_x_001__Dawn_Song.wav"
    assert stored_filename("ast_x_001", "../../evil name?.wav") == "ast_x_001__evil_name.wav"
    assert stored_filename("ast_x_001", "CON.wav") == "ast_x_001__CON.wav"
    assert stored_filename("ast_x_001", "सुबह.wav") == "ast_x_001__audio.wav"
    long_name = "a" * 500 + ".wav"
    result = stored_filename("ast_x_001", long_name)
    assert len(result) <= 180 and result.endswith(".wav")
    assert "/" not in result and "\\" not in result and ":" not in result
    with pytest.raises(AudioImportError):
        stored_filename("../bad", "song.wav")


def test_library_verify_requires_manifest_for_path_lookup(tmp_path: Path):
    lib = AssetLibrary(tmp_path / "empty")
    with pytest.raises(AudioImportError, match="not in the library"):
        lib.verify_asset("ast_missing_001")
    with pytest.raises(AudioImportError, match="not in the library"):
        lib.path_for("ast_missing_001")
    with pytest.raises(AudioImportError):
        lib.store_verified_assets([])
