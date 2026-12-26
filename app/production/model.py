"""Immutable production.json v1 model and strict validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Iterator

from ..core.constants import ASSET_TYPES
from ..core.errors import ValidationError
from ..core.utils import normalize_timestamp
from ..core.validation import (
    require_bool,
    require_id,
    require_int,
    require_nonempty_str,
    require_number,
)
from .direction import (
    DIRECTION_CLASSES,
    DirectionFieldSpec,
    direction_from_dict,
    direction_kind_for_role,
)
from .errors import ProductionError
from .timing import (
    CANONICAL_SAMPLE_RATE,
    MAX_DURATION_FRAMES,
    MIN_DURATION_FRAMES,
    clip_frames,
    require_frame,
    timeline_end_frame,
)

PRODUCTION_VERSION = 1
TEMPLATE_IDS = ("cinematic", "nature", "documentary", "meditation", "podcast")
MAX_TRACKS = 32
MAX_CLIPS = 1000
MAX_TITLE_CHARS = 200
MAX_TRACK_NAME_CHARS = 100
MIN_GAIN_DB = -60.0
MAX_GAIN_DB = 12.0
MIN_PAN = -1.0
MAX_PAN = 1.0
PEAK_CEILING = 0.98
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_PRODUCTION_KEYS = (
    "production_version",
    "production_id",
    "title",
    "template_id",
    "created_at",
    "updated_at",
    "settings",
    "tracks",
)
_SETTINGS_KEYS = (
    "duration_frames",
    "sample_rate",
    "channels",
    "master_gain_db",
    "render",
)
_RENDER_KEYS = ("format", "subtype", "peak_ceiling")
_TRACK_KEYS = (
    "track_id",
    "name",
    "role",
    "gain_db",
    "pan",
    "mute",
    "solo",
    "default_direction",
    "clips",
)
_CLIP_KEYS = (
    "clip_id",
    "asset_id",
    "asset_sha256",
    "timeline_start_frame",
    "source_in_frame",
    "source_out_frame",
    "gain_db",
    "pan",
    "fade_in_frames",
    "fade_out_frames",
    "direction",
)
_DIRECTION_CLASSES = tuple(DIRECTION_CLASSES.values())


def _require_keys(data: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    for key in keys:
        if key not in data:
            raise ProductionError(f"{label} is missing required field '{key}'.")


def _reject_unknown(data: dict[str, Any], allowed: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ProductionError(f"{label} has unknown field(s): {', '.join(unknown)}.")


def _require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProductionError(f"{label} must be an object.")
    return value


def _require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise ProductionError(f"{label} must be an array.")
    return value


def _gain(value: Any, label: str) -> float:
    return require_number(
        value, label, minimum=MIN_GAIN_DB, maximum=MAX_GAIN_DB, error=ProductionError
    )


def _pan(value: Any, label: str) -> float:
    return require_number(
        value, label, minimum=MIN_PAN, maximum=MAX_PAN, error=ProductionError
    )


def _sha256(value: Any, label: str = "asset_sha256") -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ProductionError(f"{label} must be a 64-character SHA-256 hex digest.")
    return value.lower()


def _direction(value: Any, label: str, expected_kind: str | None = None) -> Any:
    if not isinstance(value, _DIRECTION_CLASSES):
        raise ProductionError(f"{label} must be a Creative Direction block.")
    if expected_kind is not None and value.kind != expected_kind:
        raise ProductionError(
            f"{label}.kind must be '{expected_kind}' for this role, got '{value.kind}'."
        )
    value.to_dict()
    return value


@dataclass(frozen=True)
class RenderSettings:
    format: str = "wav"
    subtype: str = "PCM_16"
    peak_ceiling: float = PEAK_CEILING

    def __post_init__(self) -> None:
        if self.format != "wav":
            raise ProductionError("settings.render.format must be 'wav' for production v1.")
        if self.subtype != "PCM_16":
            raise ProductionError("settings.render.subtype must be 'PCM_16' for production v1.")
        if isinstance(self.peak_ceiling, bool) or not isinstance(
            self.peak_ceiling, (int, float)
        ) or float(self.peak_ceiling) != PEAK_CEILING:
            raise ProductionError("settings.render.peak_ceiling must be 0.98 for production v1.")
        object.__setattr__(self, "peak_ceiling", PEAK_CEILING)

    def to_dict(self) -> dict[str, Any]:
        return {"format": self.format, "subtype": self.subtype, "peak_ceiling": self.peak_ceiling}

    @classmethod
    def from_dict(cls, data: Any) -> "RenderSettings":
        obj = _require_object(data, "settings.render")
        _reject_unknown(obj, _RENDER_KEYS, "settings.render")
        _require_keys(obj, _RENDER_KEYS, "settings.render")
        return cls(
            format=obj["format"],
            subtype=obj["subtype"],
            peak_ceiling=obj["peak_ceiling"],
        )


@dataclass(frozen=True)
class ProjectSettings:
    duration_frames: int
    sample_rate: int = CANONICAL_SAMPLE_RATE
    channels: int = 2
    master_gain_db: float = 0.0
    render: RenderSettings = RenderSettings()

    def __post_init__(self) -> None:
        require_frame(
            self.duration_frames,
            "settings.duration_frames",
            minimum=MIN_DURATION_FRAMES,
            maximum=MAX_DURATION_FRAMES,
        )
        if isinstance(self.sample_rate, bool) or not isinstance(self.sample_rate, int):
            raise ProductionError("settings.sample_rate must be the integer 44100.")
        if self.sample_rate != CANONICAL_SAMPLE_RATE:
            raise ProductionError("settings.sample_rate must be 44100 for production v1.")
        if isinstance(self.channels, bool) or not isinstance(self.channels, int):
            raise ProductionError("settings.channels must be the integer 2.")
        if self.channels != 2:
            raise ProductionError("settings.channels must be 2 for production v1.")
        object.__setattr__(
            self, "master_gain_db", _gain(self.master_gain_db, "settings.master_gain_db")
        )
        if not isinstance(self.render, RenderSettings):
            raise ProductionError("settings.render must be a RenderSettings value.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "duration_frames": self.duration_frames,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "master_gain_db": self.master_gain_db,
            "render": self.render.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ProjectSettings":
        obj = _require_object(data, "settings")
        _reject_unknown(obj, _SETTINGS_KEYS, "settings")
        _require_keys(obj, _SETTINGS_KEYS, "settings")
        return cls(
            duration_frames=obj["duration_frames"],
            sample_rate=obj["sample_rate"],
            channels=obj["channels"],
            master_gain_db=obj["master_gain_db"],
            render=RenderSettings.from_dict(obj["render"]),
        )


@dataclass(frozen=True)
class Clip:
    clip_id: str
    asset_id: str
    asset_sha256: str
    timeline_start_frame: int
    source_in_frame: int
    source_out_frame: int
    gain_db: float = 0.0
    pan: float = 0.0
    fade_in_frames: int = 0
    fade_out_frames: int = 0
    direction: Any = None

    def __post_init__(self) -> None:
        require_id(self.clip_id, "clip_id", error=ProductionError)
        require_id(self.asset_id, "asset_id", error=ProductionError)
        object.__setattr__(
            self, "asset_sha256", _sha256(self.asset_sha256, "clip.asset_sha256")
        )
        require_frame(self.timeline_start_frame, "timeline_start_frame")
        require_frame(self.source_in_frame, "source_in_frame")
        require_frame(self.source_out_frame, "source_out_frame")
        length = clip_frames(self.source_in_frame, self.source_out_frame)
        require_frame(self.fade_in_frames, "fade_in_frames")
        require_frame(self.fade_out_frames, "fade_out_frames")
        if self.fade_in_frames + self.fade_out_frames > length:
            raise ProductionError(
                "fade_in_frames + fade_out_frames must not exceed the clip length."
            )
        object.__setattr__(self, "gain_db", _gain(self.gain_db, "clip.gain_db"))
        object.__setattr__(self, "pan", _pan(self.pan, "clip.pan"))
        _direction(self.direction, "clip.direction")

    @property
    def clip_frames(self) -> int:
        return self.source_out_frame - self.source_in_frame

    @property
    def timeline_end_frame(self) -> int:
        return self.timeline_start_frame + self.clip_frames

    def to_dict(self) -> dict[str, Any]:
        return {
            "clip_id": self.clip_id,
            "asset_id": self.asset_id,
            "asset_sha256": self.asset_sha256,
            "timeline_start_frame": self.timeline_start_frame,
            "source_in_frame": self.source_in_frame,
            "source_out_frame": self.source_out_frame,
            "gain_db": self.gain_db,
            "pan": self.pan,
            "fade_in_frames": self.fade_in_frames,
            "fade_out_frames": self.fade_out_frames,
            "direction": self.direction.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Clip":
        obj = _require_object(data, "clip")
        _reject_unknown(obj, _CLIP_KEYS, "clip")
        _require_keys(obj, _CLIP_KEYS, "clip")
        return cls(
            clip_id=obj["clip_id"],
            asset_id=obj["asset_id"],
            asset_sha256=obj["asset_sha256"],
            timeline_start_frame=obj["timeline_start_frame"],
            source_in_frame=obj["source_in_frame"],
            source_out_frame=obj["source_out_frame"],
            gain_db=obj["gain_db"],
            pan=obj["pan"],
            fade_in_frames=obj["fade_in_frames"],
            fade_out_frames=obj["fade_out_frames"],
            direction=direction_from_dict(obj["direction"]),
        )


@dataclass(frozen=True)
class Track:
    track_id: str
    name: str
    role: str
    gain_db: float
    pan: float
    mute: bool
    solo: bool
    default_direction: Any
    clips: tuple[Clip, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.track_id, "track_id", error=ProductionError)
        name = require_nonempty_str(self.name, "track.name", error=ProductionError)
        if len(name) > MAX_TRACK_NAME_CHARS:
            raise ProductionError(
                f"track.name must be at most {MAX_TRACK_NAME_CHARS} characters."
            )
        if self.role not in ASSET_TYPES:
            raise ProductionError("track.role must be one of: " + ", ".join(ASSET_TYPES) + ".")
        object.__setattr__(self, "gain_db", _gain(self.gain_db, "track.gain_db"))
        object.__setattr__(self, "pan", _pan(self.pan, "track.pan"))
        require_bool(self.mute, "track.mute", error=ProductionError)
        require_bool(self.solo, "track.solo", error=ProductionError)
        expected_kind = direction_kind_for_role(self.role)
        _direction(self.default_direction, "track.default_direction", expected_kind)
        if not isinstance(self.clips, tuple):
            object.__setattr__(self, "clips", tuple(self.clips))
        seen: set[str] = set()
        for clip in self.clips:
            if not isinstance(clip, Clip):
                raise ProductionError("track.clips must contain Clip values.")
            if clip.clip_id in seen:
                raise ProductionError(
                    f"track '{self.track_id}' contains duplicate clip_id '{clip.clip_id}'."
                )
            seen.add(clip.clip_id)
            _direction(clip.direction, "clip.direction", expected_kind)

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "name": self.name,
            "role": self.role,
            "gain_db": self.gain_db,
            "pan": self.pan,
            "mute": self.mute,
            "solo": self.solo,
            "default_direction": self.default_direction.to_dict(),
            "clips": [clip.to_dict() for clip in self.clips],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Track":
        obj = _require_object(data, "track")
        _reject_unknown(obj, _TRACK_KEYS, "track")
        _require_keys(obj, _TRACK_KEYS, "track")
        raw_clips = _require_list(obj["clips"], "track.clips")
        return cls(
            track_id=obj["track_id"],
            name=obj["name"],
            role=obj["role"],
            gain_db=obj["gain_db"],
            pan=obj["pan"],
            mute=obj["mute"],
            solo=obj["solo"],
            default_direction=direction_from_dict(obj["default_direction"]),
            clips=tuple(Clip.from_dict(item) for item in raw_clips),
        )


@dataclass(frozen=True)
class Production:
    production_version: int
    production_id: str
    title: str
    template_id: str | None
    created_at: str
    updated_at: str
    settings: ProjectSettings
    tracks: tuple[Track, ...]

    def __post_init__(self) -> None:
        if isinstance(self.production_version, bool) or self.production_version != PRODUCTION_VERSION:
            raise ProductionError(
                f"Unsupported production_version {self.production_version!r}; expected {PRODUCTION_VERSION}."
            )
        require_id(self.production_id, "production_id", error=ProductionError)
        title = require_nonempty_str(self.title, "title", error=ProductionError)
        if len(title) > MAX_TITLE_CHARS:
            raise ProductionError(f"title must be at most {MAX_TITLE_CHARS} characters.")
        if self.template_id is not None and self.template_id not in TEMPLATE_IDS:
            raise ProductionError(
                "template_id must be one of " + ", ".join(TEMPLATE_IDS) + ", or null."
            )
        created = normalize_timestamp(
            self.created_at, "created_at", error=ProductionError
        )
        updated = normalize_timestamp(
            self.updated_at, "updated_at", error=ProductionError
        )
        if updated < created:
            raise ProductionError("updated_at must not be earlier than created_at.")
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "updated_at", updated)
        if not isinstance(self.settings, ProjectSettings):
            raise ProductionError("settings must be a ProjectSettings value.")
        if not isinstance(self.tracks, tuple):
            object.__setattr__(self, "tracks", tuple(self.tracks))
        if len(self.tracks) > MAX_TRACKS:
            raise ProductionError(f"A production may have at most {MAX_TRACKS} tracks.")
        track_ids: set[str] = set()
        clip_ids: set[str] = set()
        clip_count = 0
        for track in self.tracks:
            if not isinstance(track, Track):
                raise ProductionError("tracks must contain Track values.")
            if track.track_id in track_ids:
                raise ProductionError(f"Duplicate track_id '{track.track_id}'.")
            track_ids.add(track.track_id)
            for clip in track.clips:
                clip_count += 1
                if clip.clip_id in clip_ids:
                    raise ProductionError(
                        f"clip_id '{clip.clip_id}' is used more than once across the production."
                    )
                clip_ids.add(clip.clip_id)
                if clip.timeline_end_frame > self.settings.duration_frames:
                    raise ProductionError(
                        f"Clip '{clip.clip_id}' ends at frame {clip.timeline_end_frame}, "
                        f"beyond settings.duration_frames={self.settings.duration_frames}."
                    )
        if clip_count > MAX_CLIPS:
            raise ProductionError(f"A production may have at most {MAX_CLIPS} clips.")

    @property
    def duration_frames(self) -> int:
        return self.settings.duration_frames

    def to_dict(self) -> dict[str, Any]:
        return {
            "production_version": self.production_version,
            "production_id": self.production_id,
            "title": self.title,
            "template_id": self.template_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "settings": self.settings.to_dict(),
            "tracks": [track.to_dict() for track in self.tracks],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Production":
        obj = _require_object(data, "production")
        if "production_version" in obj:
            version = obj["production_version"]
            if isinstance(version, bool) or version != PRODUCTION_VERSION:
                raise ProductionError(
                    f"Unsupported production_version {version!r}; expected {PRODUCTION_VERSION}."
                )
        _reject_unknown(obj, _PRODUCTION_KEYS, "production")
        _require_keys(obj, _PRODUCTION_KEYS, "production")
        raw_tracks = _require_list(obj["tracks"], "tracks")
        return cls(
            production_version=obj["production_version"],
            production_id=obj["production_id"],
            title=obj["title"],
            template_id=obj["template_id"],
            created_at=obj["created_at"],
            updated_at=obj["updated_at"],
            settings=ProjectSettings.from_dict(obj["settings"]),
            tracks=tuple(Track.from_dict(item) for item in raw_tracks),
        )

    def iter_clips(self) -> Iterator[tuple[Track, Clip]]:
        for track in self.tracks:
            for clip in track.clips:
                yield track, clip

    def find_track(self, track_id: str) -> Track | None:
        for track in self.tracks:
            if track.track_id == track_id:
                return track
        return None

    def find_clip(self, clip_id: str) -> tuple[Track, Clip] | None:
        for track, clip in self.iter_clips():
            if clip.clip_id == clip_id:
                return track, clip
        return None

    def furthest_clip_end_frame(self) -> int:
        furthest = 0
        for _, clip in self.iter_clips():
            furthest = max(furthest, clip.timeline_end_frame)
        return furthest

    def with_settings(self, settings: ProjectSettings) -> "Production":
        return replace(self, settings=settings)

    def with_tracks(self, tracks: tuple[Track, ...] | list[Track]) -> "Production":
        return replace(self, tracks=tuple(tracks))


def replace_track(production: Production, updated: Track) -> Production:
    """Return a production with one existing track replaced in place."""
    found = False
    tracks: list[Track] = []
    for track in production.tracks:
        if track.track_id == updated.track_id:
            tracks.append(updated)
            found = True
        else:
            tracks.append(track)
    if not found:
        raise ProductionError(f"Unknown track_id '{updated.track_id}'.")
    return production.with_tracks(tracks)


__all__ = [
    "PRODUCTION_VERSION",
    "TEMPLATE_IDS",
    "MAX_TRACKS",
    "MAX_CLIPS",
    "MAX_TITLE_CHARS",
    "MAX_TRACK_NAME_CHARS",
    "MIN_GAIN_DB",
    "MAX_GAIN_DB",
    "MIN_PAN",
    "MAX_PAN",
    "PEAK_CEILING",
    "RenderSettings",
    "ProjectSettings",
    "Clip",
    "Track",
    "Production",
    "replace_track",
]
