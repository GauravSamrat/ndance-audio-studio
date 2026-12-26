"""Pure, validated production edit commands (Qt-free).

Every command accepts an immutable Production and returns a new Production, or
raises without changing anything. History, dirty state and coalescing live in
``StudioController``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..core.constants import ASSET_TYPES
from ..core.utils import new_id
from ..core.validation import require_bool
from ..production import (
    MAX_DURATION_FRAMES,
    MAX_TITLE_CHARS,
    Clip,
    Production,
    ProjectSettings,
    Track,
    direction_kind_for_role,
    new_direction,
    replace_track,
    require_frame,
)
from ..production.errors import ProductionError
from ..production.templates import ROLE_DEFAULT_GAIN_DB


class CommandError(ProductionError):
    """A studio edit command is invalid for the current production."""


def _ensure_production(production: Production) -> None:
    if not isinstance(production, Production):
        raise CommandError("Expected a Production value.")


def _require_track(production: Production, track_id: str) -> Track:
    track = production.find_track(track_id)
    if track is None:
        raise CommandError(f"Unknown track_id '{track_id}'.")
    return track


def _require_clip(production: Production, clip_id: str) -> tuple[Track, Clip]:
    found = production.find_clip(clip_id)
    if found is None:
        raise CommandError(f"Unknown clip_id '{clip_id}'.")
    return found


def _unique_id(prefix: str, existing: set[str]) -> str:
    for _ in range(10):
        candidate = new_id(prefix)
        if candidate not in existing:
            return candidate
    raise CommandError(f"Could not allocate a unique {prefix} identifier.")


def _existing_track_ids(production: Production) -> set[str]:
    return {track.track_id for track in production.tracks}


def _existing_clip_ids(production: Production) -> set[str]:
    return {clip.clip_id for _, clip in production.iter_clips()}


def _replace_track_clips(production: Production, track: Track, clips: tuple[Clip, ...]) -> Production:
    return replace_track(production, replace(track, clips=clips))


def _replace_clip(production: Production, track: Track, clip: Clip) -> Production:
    clips = tuple(clip if item.clip_id == clip.clip_id else item for item in track.clips)
    return _replace_track_clips(production, track, clips)


def _extended_settings(production: Production, required_end_frame: int) -> ProjectSettings:
    if required_end_frame <= production.settings.duration_frames:
        return production.settings
    if required_end_frame > MAX_DURATION_FRAMES:
        raise CommandError(
            f"Clip end frame {required_end_frame} exceeds the maximum project duration "
            f"of {MAX_DURATION_FRAMES} frames."
        )
    return replace(production.settings, duration_frames=required_end_frame)


def _with_settings_and_tracks(
    production: Production,
    settings: ProjectSettings,
    tracks: tuple[Track, ...],
) -> Production:
    candidate = replace(production, settings=settings, tracks=tracks)
    candidate.to_dict()  # force validation through the immutable model
    return candidate


def set_title(production: Production, title: str) -> Production:
    _ensure_production(production)
    if not isinstance(title, str) or not title.strip():
        raise CommandError("Project title must not be blank.")
    if len(title) > MAX_TITLE_CHARS:
        raise CommandError(f"Project title must be at most {MAX_TITLE_CHARS} characters.")
    return replace(production, title=title)


def set_project_duration(production: Production, duration_frames: int) -> Production:
    _ensure_production(production)
    frames = require_frame(duration_frames, "duration_frames", minimum=1, maximum=MAX_DURATION_FRAMES)
    furthest = production.furthest_clip_end_frame()
    if frames < furthest:
        raise CommandError(
            f"Project duration {frames} frames is shorter than the furthest clip end "
            f"({furthest} frames). Trim or remove that clip first."
        )
    return production.with_settings(replace(production.settings, duration_frames=frames))


def set_master_gain_db(production: Production, gain_db: float) -> Production:
    _ensure_production(production)
    try:
        settings = replace(production.settings, master_gain_db=gain_db)
    except ProductionError as exc:
        raise CommandError(str(exc)) from exc
    return production.with_settings(settings)


def add_track(
    production: Production,
    *,
    name: str,
    role: str,
    gain_db: float | None = None,
    pan: float = 0.0,
    default_direction: Any = None,
    position: int | None = None,
) -> Production:
    _ensure_production(production)
    if role not in ASSET_TYPES:
        raise CommandError("Track role must be one of: " + ", ".join(ASSET_TYPES) + ".")
    direction = (
        new_direction(direction_kind_for_role(role))
        if default_direction is None
        else default_direction
    )
    chosen_gain = ROLE_DEFAULT_GAIN_DB[role] if gain_db is None else gain_db
    track = Track(
        track_id=_unique_id("trk", _existing_track_ids(production)),
        name=name,
        role=role,
        gain_db=chosen_gain,
        pan=pan,
        mute=False,
        solo=False,
        default_direction=direction,
        clips=(),
    )
    tracks = list(production.tracks)
    if position is None:
        tracks.append(track)
    else:
        if isinstance(position, bool) or not isinstance(position, int) or not (0 <= position <= len(tracks)):
            raise CommandError("Track insertion position is out of range.")
        tracks.insert(position, track)
    return production.with_tracks(tracks)


def remove_track(production: Production, track_id: str) -> Production:
    _ensure_production(production)
    _require_track(production, track_id)
    return production.with_tracks([t for t in production.tracks if t.track_id != track_id])


def rename_track(production: Production, track_id: str, name: str) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    return replace_track(production, replace(track, name=name))


def set_track_gain_db(production: Production, track_id: str, gain_db: float) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    return replace_track(production, replace(track, gain_db=gain_db))


def set_track_pan(production: Production, track_id: str, pan: float) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    return replace_track(production, replace(track, pan=pan))


def set_track_mute(production: Production, track_id: str, mute: bool) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    require_bool(mute, "mute", error=CommandError)
    return replace_track(production, replace(track, mute=mute))


def set_track_solo(production: Production, track_id: str, solo: bool) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    require_bool(solo, "solo", error=CommandError)
    return replace_track(production, replace(track, solo=solo))


def set_track_default_direction(
    production: Production, track_id: str, direction: Any
) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    expected = direction_kind_for_role(track.role)
    if getattr(direction, "kind", None) != expected:
        raise CommandError(
            f"Track role '{track.role}' requires a '{expected}' Creative Direction block."
        )
    return replace_track(production, replace(track, default_direction=direction))


def add_clip(
    production: Production,
    *,
    track_id: str,
    asset_id: str,
    asset_sha256: str,
    asset_type: str,
    timeline_start_frame: int,
    source_in_frame: int = 0,
    source_out_frame: int,
    gain_db: float = 0.0,
    pan: float = 0.0,
    fade_in_frames: int = 0,
    fade_out_frames: int = 0,
    direction: Any = None,
) -> Production:
    _ensure_production(production)
    track = _require_track(production, track_id)
    if asset_type not in ASSET_TYPES or asset_type != track.role:
        raise CommandError(
            f"Asset type '{asset_type}' is not compatible with track role '{track.role}'."
        )
    clip = Clip(
        clip_id=_unique_id("clip", _existing_clip_ids(production)),
        asset_id=asset_id,
        asset_sha256=asset_sha256,
        timeline_start_frame=timeline_start_frame,
        source_in_frame=source_in_frame,
        source_out_frame=source_out_frame,
        gain_db=gain_db,
        pan=pan,
        fade_in_frames=fade_in_frames,
        fade_out_frames=fade_out_frames,
        direction=track.default_direction if direction is None else direction,
    )
    end = clip.timeline_end_frame
    settings = _extended_settings(production, end)
    tracks = tuple(
        replace(item, clips=item.clips + (clip,)) if item.track_id == track.track_id else item
        for item in production.tracks
    )
    return _with_settings_and_tracks(production, settings, tracks)


def move_clip(production: Production, clip_id: str, timeline_start_frame: int) -> Production:
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    if isinstance(timeline_start_frame, bool) or not isinstance(timeline_start_frame, int):
        raise CommandError("timeline_start_frame must be an integer.")
    if timeline_start_frame < 0:
        raise CommandError("A clip cannot be moved before frame 0.")
    start = require_frame(timeline_start_frame, "timeline_start_frame")
    updated = replace(clip, timeline_start_frame=start)
    settings = _extended_settings(production, updated.timeline_end_frame)
    tracks = tuple(
        replace(
            item,
            clips=tuple(updated if c.clip_id == clip_id else c for c in item.clips),
        )
        if item.track_id == track.track_id
        else item
        for item in production.tracks
    )
    return _with_settings_and_tracks(production, settings, tracks)


def move_clips(
    production: Production, clip_ids: list[str] | tuple[str, ...], delta_frames: int
) -> Production:
    _ensure_production(production)
    if isinstance(delta_frames, bool) or not isinstance(delta_frames, int):
        raise CommandError("delta_frames must be an integer.")
    ids = tuple(dict.fromkeys(clip_ids))
    if not ids:
        raise CommandError("No clips were selected to move.")
    found: dict[str, tuple[Track, Clip]] = {}
    for clip_id in ids:
        found[clip_id] = _require_clip(production, clip_id)
    required_end = production.settings.duration_frames
    updated_by_id: dict[str, Clip] = {}
    for clip_id in ids:
        _, clip = found[clip_id]
        new_start = clip.timeline_start_frame + delta_frames
        if new_start < 0:
            raise CommandError("Moving these clips would place a clip before frame 0.")
        updated = replace(clip, timeline_start_frame=new_start)
        updated_by_id[clip_id] = updated
        required_end = max(required_end, updated.timeline_end_frame)
    settings = _extended_settings(production, required_end)
    tracks = tuple(
        replace(
            track,
            clips=tuple(updated_by_id.get(item.clip_id, item) for item in track.clips),
        )
        for track in production.tracks
    )
    return _with_settings_and_tracks(production, settings, tracks)


def trim_clip(
    production: Production,
    clip_id: str,
    *,
    timeline_start_frame: int | None = None,
    source_in_frame: int | None = None,
    source_out_frame: int | None = None,
    fade_in_frames: int | None = None,
    fade_out_frames: int | None = None,
) -> Production:
    """Trim a clip atomically, optionally clamping fades in the same command."""
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    updated = replace(
        clip,
        timeline_start_frame=(
            clip.timeline_start_frame if timeline_start_frame is None else timeline_start_frame
        ),
        source_in_frame=clip.source_in_frame if source_in_frame is None else source_in_frame,
        source_out_frame=clip.source_out_frame if source_out_frame is None else source_out_frame,
        fade_in_frames=clip.fade_in_frames if fade_in_frames is None else fade_in_frames,
        fade_out_frames=clip.fade_out_frames if fade_out_frames is None else fade_out_frames,
    )
    if updated.timeline_end_frame > production.settings.duration_frames:
        raise CommandError(
            "Trim would extend the clip beyond the current project duration. "
            "Increase the project duration first."
        )
    if updated.fade_in_frames + updated.fade_out_frames > updated.clip_frames:
        raise CommandError(
            "Trimmed clip is shorter than its fades; shorten the fades first."
        )
    return _replace_clip(production, track, updated)


def set_clip_fades(
    production: Production,
    clip_id: str,
    *,
    fade_in_frames: int | None = None,
    fade_out_frames: int | None = None,
) -> Production:
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    updated = replace(
        clip,
        fade_in_frames=clip.fade_in_frames if fade_in_frames is None else fade_in_frames,
        fade_out_frames=clip.fade_out_frames if fade_out_frames is None else fade_out_frames,
    )
    return _replace_clip(production, track, updated)


def set_clip_gain_db(production: Production, clip_id: str, gain_db: float) -> Production:
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    return _replace_clip(production, track, replace(clip, gain_db=gain_db))


def set_clip_pan(production: Production, clip_id: str, pan: float) -> Production:
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    return _replace_clip(production, track, replace(clip, pan=pan))


def set_clip_direction(production: Production, clip_id: str, direction: Any) -> Production:
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    expected = direction_kind_for_role(track.role)
    if getattr(direction, "kind", None) != expected:
        raise CommandError(
            f"Track role '{track.role}' requires a '{expected}' Creative Direction block."
        )
    return _replace_clip(production, track, replace(clip, direction=direction))


def delete_clip(production: Production, clip_id: str) -> Production:
    _ensure_production(production)
    track, _ = _require_clip(production, clip_id)
    return _replace_track_clips(
        production, track, tuple(item for item in track.clips if item.clip_id != clip_id)
    )


def delete_clips(production: Production, clip_ids: list[str] | tuple[str, ...]) -> Production:
    """Grouped atomic deletion: all referenced clips must exist."""
    _ensure_production(production)
    ids = tuple(dict.fromkeys(clip_ids))
    if not ids:
        raise CommandError("No clips were selected to delete.")
    for clip_id in ids:
        _require_clip(production, clip_id)
    remove = set(ids)
    tracks = tuple(
        replace(track, clips=tuple(clip for clip in track.clips if clip.clip_id not in remove))
        for track in production.tracks
    )
    return production.with_tracks(tracks)


def relink_clip(
    production: Production,
    clip_id: str,
    *,
    asset_id: str,
    asset_sha256: str,
    asset_type: str,
    canonical_source_frames: int,
) -> Production:
    """Explicitly replace a clip reference after verification by the caller.

    The existing canonical source span must fit the replacement asset; source
    timing is never changed or clamped by relinking.
    """
    _ensure_production(production)
    track, clip = _require_clip(production, clip_id)
    if asset_type != track.role:
        raise CommandError(
            f"Replacement asset type '{asset_type}' is not compatible with track role '{track.role}'."
        )
    available = require_frame(
        canonical_source_frames, "canonical_source_frames", minimum=1
    )
    if clip.source_out_frame > available:
        raise CommandError(
            f"Replacement asset has {available} canonical frames, but the clip needs "
            f"source_out_frame {clip.source_out_frame}. Trim the clip first."
        )
    updated = replace(clip, asset_id=asset_id, asset_sha256=asset_sha256)
    return _replace_clip(production, track, updated)


__all__ = [
    "CommandError",
    "set_title",
    "set_project_duration",
    "set_master_gain_db",
    "add_track",
    "remove_track",
    "rename_track",
    "set_track_gain_db",
    "set_track_pan",
    "set_track_mute",
    "set_track_solo",
    "set_track_default_direction",
    "add_clip",
    "move_clip",
    "move_clips",
    "trim_clip",
    "set_clip_fades",
    "set_clip_gain_db",
    "set_clip_pan",
    "set_clip_direction",
    "delete_clip",
    "delete_clips",
    "relink_clip",
]
