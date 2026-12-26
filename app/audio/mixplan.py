"""Immutable Qt-free MixPlan for deterministic audio mixing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Protocol, Sequence

from ..production.timing import CANONICAL_SAMPLE_RATE
from ..production.model import Production, Track, Clip

def db_to_linear(db: float) -> float:
    return 10 ** (db / 20)

class AssetInfo(Protocol):
    path: str
    sample_rate: int
    channels: int
    sha256: str

class AssetResolver(Protocol):
    def get_asset(self, asset_id: str) -> AssetInfo:
        ...

@dataclass(frozen=True)
class MixClip:
    """Immutable clip facts for the mixer."""

    clip_id: str
    asset_id: str
    source_sha256: str
    source_path: str
    
    # Timing (canonical 44,100 Hz frames)
    timeline_start_frame: int
    timeline_end_frame: int
    source_in_frame: int
    source_out_frame: int
    
    # Source metadata (native)
    source_sample_rate: int
    source_channels: int
    
    # Mixing
    clip_gain_linear: float
    track_gain_linear: float
    clip_pan: float
    track_pan: float
    fade_in_frames: int
    fade_out_frames: int
    
    # Deterministic order
    track_index: int
    clip_index: int

    @property
    def clip_frames(self) -> int:
        return self.source_out_frame - self.source_in_frame


@dataclass(frozen=True)
class MixPlan:
    """Immutable, deterministic mix definition."""

    plan_version: int = 1
    sample_rate: int = CANONICAL_SAMPLE_RATE
    channels: int = 2
    total_frames: int = 0
    block_frames: int = 1024
    peak_ceiling: float = 0.98
    master_gain_db: float = 0.0
    clips: tuple[MixClip, ...] = ()

    def digest(self) -> str:
        """Deterministic digest of the mix plan."""
        return "not-implemented"

def build_mix_plan(production: Production, resolver: AssetResolver) -> MixPlan:
    """Convert production into a MixPlan."""
    
    # Track selection logic
    def is_track_audible(track: Track, all_tracks: Sequence[Track]) -> bool:
        if track.mute:
            return False
        any_solo = any(t.solo for t in all_tracks)
        if any_solo and not track.solo:
            return False
        return True

    audible_clips = []
    
    for t_idx, track in enumerate(production.tracks):
        if not is_track_audible(track, production.tracks):
            continue
            
        for c_idx, clip in enumerate(track.clips):
            asset = resolver.get_asset(clip.asset_id)
            
            # Architecture rule 7.1: Clip gain applies before track gain
            clip_gain = db_to_linear(clip.gain_db)
            track_gain = db_to_linear(track.gain_db)
            
            audible_clips.append(
                MixClip(
                    clip_id=clip.clip_id,
                    asset_id=clip.asset_id,
                    source_sha256=clip.asset_sha256,
                    source_path=asset.path,
                    timeline_start_frame=clip.timeline_start_frame,
                    timeline_end_frame=clip.timeline_end_frame,
                    source_in_frame=clip.source_in_frame,
                    source_out_frame=clip.source_out_frame,
                    source_sample_rate=asset.sample_rate,
                    source_channels=asset.channels,
                    clip_gain_linear=clip_gain,
                    track_gain_linear=track_gain,
                    clip_pan=clip.pan,
                    track_pan=track.pan,
                    fade_in_frames=clip.fade_in_frames,
                    fade_out_frames=clip.fade_out_frames,
                    track_index=t_idx,
                    clip_index=c_idx
                )
            )

    return MixPlan(
        total_frames=production.settings.duration_frames,
        master_gain_db=production.settings.master_gain_db,
        clips=tuple(audible_clips)
    )
