"""Shared factories for V4 Milestone 1 tests (no third-party audio libraries)."""

from __future__ import annotations

import math
import struct
import warnings
import wave
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from app.audio.probe import probe_audio
from app.core.utils import sha256_file, utc_now_iso
from app.jobs.jobpack import (
    AssetRequest,
    JobSpec,
    ModelPreference,
    create_job_pack,
    new_asset_request,
)
from app.jobs.result_pack import ResultMeta, write_result_pack
from app.project.manifest import AssetManifest, AudioAsset, Checksum, LicenceInfo

MIT_LICENCE = LicenceInfo(
    name="MIT",
    url="https://opensource.org/license/mit",
    commercial_use="allowed",
    attribution_required=True,
    attribution_text="ACE-Step 1.5 contributors, MIT License",
)

MUSIC_PREFERENCE = ModelPreference(
    asset_type="music",
    provider="ACE-Step",
    model_name="ACE-Step 1.5",
    model_version="acestep-v15-turbo",
)
NARRATION_PREFERENCE = ModelPreference(
    asset_type="narration",
    provider="Resemble AI",
    model_name="Chatterbox Multilingual V3",
    model_version="v3",
)


def write_wav(
    path: Path | str,
    *,
    duration: float = 1.0,
    sample_rate: int = 24_000,
    channels: int = 1,
    frequency: float = 440.0,
    volume: float = 0.3,
) -> Path:
    """Write a deterministic 16-bit PCM sine WAV using only the stdlib."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = int(round(duration * sample_rate))
    pcm = bytearray()
    for index in range(frames):
        value = int(32767 * volume * math.sin(2 * math.pi * frequency * index / sample_rate))
        sample = struct.pack("<h", value)
        for _ in range(channels):
            pcm.extend(sample)
    with wave.open(str(output), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(bytes(pcm))
    return output


def make_zip(
    path: Path | str,
    entries: Mapping[str, bytes | str] | Iterable[tuple[str, bytes | str]],
) -> Path:
    """Write an arbitrary ZIP for negative tests (can include unsafe names)."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    items = list(entries.items()) if isinstance(entries, Mapping) else list(entries)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # deliberate duplicate names in tests
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, data in items:
                zf.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return output


def read_zip_entries(path: Path | str) -> dict[str, bytes]:
    with zipfile.ZipFile(Path(path), "r") as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def make_job(
    tmp_path: Path,
    *,
    music_takes: int = 2,
    narration_takes: int = 1,
    job_name: str = "job.zip",
    job_id: str = "job_demo_001",
    include_narration: bool = True,
) -> tuple[JobSpec, Path]:
    requests = [
        new_asset_request(
            asset_id="ast_req_music_001",
            asset_type="music",
            title="Dawn theme",
            prompt="Warm, hopeful dawn over the Himalayas; bansuri, soft strings, gentle tabla.",
            requested_duration_seconds=30.0,
            take_count=music_takes,
            seed=1234,
        )
    ]
    preferences = [MUSIC_PREFERENCE]
    if include_narration:
        requests.append(
            new_asset_request(
                asset_id="ast_req_narration_001",
                asset_type="narration",
                title="Morning narration",
                prompt="Good morning. Begin this day with one slow breath.",
                requested_duration_seconds=8.0,
                take_count=narration_takes,
                seed=None,
            )
        )
        preferences.append(NARRATION_PREFERENCE)
    archive = tmp_path / job_name
    spec = create_job_pack(
        archive,
        job_id=job_id,
        title="Morning in the Himalayas",
        notes="Milestone 1 synthetic test job.",
        assets=requests,
        model_preferences=preferences,
        created_at="2026-12-26T06:00:00+05:30",
    )
    return spec, archive


def generated_asset(
    *,
    asset_id: str,
    job_id: str,
    request: AssetRequest,
    preference: ModelPreference,
    filename: str | None = None,
    audio_path: Path | None = None,
    seed: int | None = None,
    generation_status: str = "completed",
    licence: LicenceInfo | None = None,
    prompt_or_text: str | None = None,
    provider: str | None = None,
    model_name: str | None = None,
    model_version: str | None = None,
    request_asset_id: str | None = "auto",
    sample_rate: int | None = None,
    channels: int | None = None,
    duration_seconds: float | None = None,
) -> AudioAsset:
    """Build a generated AudioAsset from real probed audio or as inactive."""
    chosen_licence = licence if licence is not None else MIT_LICENCE
    resolved_request_id = request.asset_id if request_asset_id == "auto" else request_asset_id
    if generation_status in {"completed", "imported"}:
        assert audio_path is not None, "completed assets need audio_path"
        info = probe_audio(audio_path)
        checksum = Checksum(sha256_file(audio_path))
        resolved_filename = filename or f"{asset_id}.wav"
        sr = info.sample_rate if sample_rate is None else sample_rate
        ch = info.channels if channels is None else channels
        dur = info.duration_seconds if duration_seconds is None else duration_seconds
    else:
        checksum = None
        resolved_filename = None
        sr = ch = dur = None
    return AudioAsset(
        asset_id=asset_id,
        job_id=job_id,
        request_asset_id=resolved_request_id,
        filename=resolved_filename,
        asset_type=request.asset_type,
        source_kind="generated",
        provider=provider if provider is not None else preference.provider,
        model_name=model_name if model_name is not None else preference.model_name,
        model_version=model_version if model_version is not None else preference.model_version,
        prompt_or_text=request.prompt if prompt_or_text is None else prompt_or_text,
        seed=(request.seed if request.seed is not None else seed),
        licence=chosen_licence,
        created_at=utc_now_iso(),
        sample_rate=sr,
        channels=ch,
        duration_seconds=dur,
        checksum=checksum,
        generation_status=generation_status,
    )


@dataclass(frozen=True)
class ResultFixture:
    manifest: AssetManifest
    meta: ResultMeta
    assets: tuple[AudioAsset, ...]
    audio_map: dict[str, Path]
    result_json: Path
    result_zip: Path
    job_spec: JobSpec
    job_zip: Path


def make_result(
    tmp_path: Path,
    *,
    name: str = "result",
    music_takes: int = 2,
    narration_takes: int = 1,
    include_narration: bool = True,
    include_failed: bool = False,
    job_name: str | None = None,
) -> ResultFixture:
    """Create a job pack and a matching valid result pack with real WAV files."""
    job_spec, job_zip = make_job(
        tmp_path,
        music_takes=music_takes,
        narration_takes=narration_takes,
        job_name=job_name or f"{name}_job.zip",
        include_narration=include_narration,
    )
    preferences = job_spec.preferences_by_type
    work_dir = tmp_path / f"{name}_audio"
    work_dir.mkdir(parents=True, exist_ok=True)
    assets: list[AudioAsset] = []
    audio_map: dict[str, Path] = {}
    counter = 0
    for request in job_spec.assets:
        for take in range(1, request.take_count + 1):
            counter += 1
            asset_id = f"res_{counter:03d}_{request.asset_type}"
            failed = include_failed and take == request.take_count and request.take_count >= 2
            if failed:
                assets.append(
                    generated_asset(
                        asset_id=asset_id,
                        job_id=job_spec.job_id,
                        request=request,
                        preference=preferences[request.asset_type],
                        seed=counter * 17,
                        generation_status="failed",
                    )
                )
                continue
            filename = f"{request.asset_id}_take{take}.wav"
            wav_path = write_wav(
                work_dir / filename,
                duration=0.25,
                sample_rate=24_000,
                channels=1 if request.asset_type == "narration" else 2,
                frequency=180.0 + 37.0 * counter,
            )
            asset = generated_asset(
                asset_id=asset_id,
                job_id=job_spec.job_id,
                request=request,
                preference=preferences[request.asset_type],
                filename=filename,
                audio_path=wav_path,
                seed=counter * 17,
            )
            assets.append(asset)
            audio_map[filename] = wav_path
    manifest = AssetManifest(assets=tuple(assets))
    result_zip = tmp_path / f"{name}.zip"
    result_json = tmp_path / f"{name}.json"
    meta = ResultMeta(
        job_id=job_spec.job_id,
        completed_at="2026-12-26T01:00:00Z",
        generator="synthetic-test/1.0",
        notes="Synthetic result pack for Milestone 1 tests.",
        job_pack_checksum=Checksum(sha256_file(job_zip)),
    )
    import json

    result_json.write_text(json.dumps(meta.to_dict(), indent=2) + "\n", encoding="utf-8")
    write_result_pack(result_zip, manifest, meta, audio_map)
    return ResultFixture(
        manifest=manifest,
        meta=meta,
        assets=tuple(assets),
        audio_map=audio_map,
        result_json=result_json,
        result_zip=result_zip,
        job_spec=job_spec,
        job_zip=job_zip,
    )
