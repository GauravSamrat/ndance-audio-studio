"""Shared helpers for M2A tests (production, studio and UI)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from app.importer.manual import import_audio_file
from app.library.library import AssetLibrary
from app.production import (
    AmbientDirection,
    Clip,
    GenericDirection,
    MusicDirection,
    NarrationDirection,
    Production,
    ProjectSettings,
    RenderSettings,
    SFXDirection,
    Track,
)
from app.project.manifest import AudioAsset, LicenceInfo
from app.core.utils import new_id
from support import write_wav

NOW = "2026-12-26T10:00:00Z"
SHA_A = "a" * 64
SHA_B = "b" * 64

DIRECTIONS = {
    "music": MusicDirection,
    "narration": NarrationDirection,
    "ambient": AmbientDirection,
    "sfx": SFXDirection,
    "stem": GenericDirection,
    "other": GenericDirection,
}


def direction_for(role: str):
    return DIRECTIONS[role]()


def base_production(
    *,
    duration_frames: int = 441_000,
    tracks: Iterable[Track] = (),
    title: str = "Test Production",
    template_id: str | None = None,
) -> Production:
    return Production(
        production_version=1,
        production_id=new_id("prod"),
        title=title,
        template_id=template_id,
        created_at=NOW,
        updated_at=NOW,
        settings=ProjectSettings(
            duration_frames=duration_frames,
            sample_rate=44_100,
            channels=2,
            master_gain_db=0.0,
            render=RenderSettings(),
        ),
        tracks=tuple(tracks),
    )


def make_track(role: str = "music", *, name: str | None = None, clips: Iterable[Clip] = (), **kwargs) -> Track:
    values: dict[str, Any] = dict(
        track_id=kwargs.pop("track_id", None) or new_id("trk"),
        name=name or role.capitalize(),
        role=role,
        gain_db=0.0,
        pan=0.0,
        mute=False,
        solo=False,
        default_direction=direction_for(role) if role in DIRECTIONS else GenericDirection(),
        clips=tuple(clips),
    )
    values.update(kwargs)
    return Track(**values)


def make_clip(
    *,
    asset_id: str | None = None,
    asset_sha256: str = SHA_A,
    start: int = 0,
    source_in: int = 0,
    source_out: int = 44_100,
    role: str = "music",
    direction: Any = None,
    clip_id: str | None = None,
    **kwargs: Any,
) -> Clip:
    values: dict[str, Any] = dict(
        clip_id=clip_id or new_id("clip"),
        asset_id=asset_id or new_id("ast"),
        asset_sha256=asset_sha256,
        timeline_start_frame=start,
        source_in_frame=source_in,
        source_out_frame=source_out,
        gain_db=0.0,
        pan=0.0,
        fade_in_frames=0,
        fade_out_frames=0,
        direction=direction_for(role) if direction is None else direction,
    )
    values.update(kwargs)
    return Clip(**values)


def make_library(tmp_path: Path) -> AssetLibrary:
    return AssetLibrary(tmp_path / "library")


def import_wav(
    library: AssetLibrary,
    path: Path | str,
    *,
    asset_type: str = "music",
    duration: float = 1.0,
    sample_rate: int = 44_100,
    channels: int = 1,
    licence: LicenceInfo | None = None,
    frequency: float = 440.0,
) -> AudioAsset:
    wav = write_wav(
        Path(path), duration=duration, sample_rate=sample_rate, channels=channels, frequency=frequency
    )
    return import_audio_file(library, wav, asset_type=asset_type, licence=licence)


def import_named_wav(
    library: AssetLibrary,
    path: Path | str,
    name: str,
    *,
    asset_type: str = "music",
    duration: float = 1.0,
    sample_rate: int = 44_100,
    channels: int = 1,
    licence: LicenceInfo | None = None,
    frequency: float = 440.0,
) -> AudioAsset:
    """Import a WAV with a distinct source filename (avoids content duplicates)."""
    wav = write_wav(
        Path(path) / f"{name}.wav",
        duration=duration,
        sample_rate=sample_rate,
        channels=channels,
        frequency=frequency,
    )
    return import_audio_file(library, wav, asset_type=asset_type, licence=licence)


def read_manifest(library: AssetLibrary) -> dict[str, Any]:
    return json.loads((library.root / "manifest.json").read_text(encoding="utf-8"))


def write_manifest(library: AssetLibrary, data: dict[str, Any]) -> None:
    (library.root / "manifest.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def manifest_asset_entry(library: AssetLibrary, asset_id: str) -> dict[str, Any]:
    data = read_manifest(library)
    for entry in data["assets"]:
        if entry["asset_id"] == asset_id:
            return entry
    raise AssertionError(f"asset {asset_id} not in manifest")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree_fingerprint(root: Path) -> dict[str, str]:
    """Map relative path -> sha256 for every file under ``root``."""
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = sha256_bytes(path.read_bytes())
    return result
