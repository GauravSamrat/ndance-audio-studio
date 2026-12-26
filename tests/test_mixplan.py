import math
import pytest
from app.audio.mixplan import build_mix_plan, MixPlan, AssetResolver, AssetInfo
from app.production import Production, ProjectSettings, Track, Clip, MusicDirection
from dataclasses import dataclass

@dataclass
class MockAsset:
    path: str
    sample_rate: int
    channels: int
    sha256: str

class MockResolver:
    def __init__(self, assets):
        self.assets = assets
    def get_asset(self, asset_id: str) -> AssetInfo:
        return self.assets[asset_id]

def test_mixplan_conversion():
    # Setup production
    # Create a production with 1 track, 1 clip
    clip = Clip(
        clip_id="clip_001",
        asset_id="ast_001",
        asset_sha256="a" * 64,
        timeline_start_frame=0,
        source_in_frame=0,
        source_out_frame=44100,
        gain_db=0.0,
        pan=0.0,
        fade_in_frames=0,
        fade_out_frames=0,
        direction=MusicDirection()
    )
    track = Track(
        track_id="trk_001",
        name="Music",
        role="music",
        gain_db=-3.0,
        pan=0.0,
        mute=False,
        solo=False,
        default_direction=MusicDirection(),
        clips=(clip,)
    )
    prod = Production(
        production_version=1,
        production_id="prod_001",
        title="Test",
        template_id=None,
        created_at="2026-12-27T10:00:00Z",
        updated_at="2026-12-27T10:00:00Z",
        settings=ProjectSettings(duration_frames=44100),
        tracks=(track,)
    )
    
    # Resolver
    assets = {
        "ast_001": MockAsset(path="test.wav", sample_rate=44100, channels=2, sha256="a"*64)
    }
    resolver = MockResolver(assets)
    
    plan = build_mix_plan(prod, resolver)
    
    assert len(plan.clips) == 1
    mix_clip = plan.clips[0]
    assert mix_clip.clip_id == "clip_001"
    assert mix_clip.source_path == "test.wav"
    assert math.isclose(mix_clip.track_gain_linear, 10 ** (-3.0 / 20))
    assert mix_clip.clip_gain_linear == 1.0

def test_mixplan_mute_logic():
    # Setup production
    # Create a production with 2 tracks, track 1 muted
    clip1 = Clip(
        clip_id="clip_001",
        asset_id="ast_001",
        asset_sha256="a" * 64,
        timeline_start_frame=0,
        source_in_frame=0,
        source_out_frame=44100,
        direction=MusicDirection()
    )
    track1 = Track(
        track_id="trk_001",
        name="Music",
        role="music",
        gain_db=0.0,
        pan=0.0,
        mute=True,
        solo=False,
        default_direction=MusicDirection(),
        clips=(clip1,)
    )
    
    clip2 = Clip(
        clip_id="clip_002",
        asset_id="ast_002",
        asset_sha256="b" * 64,
        timeline_start_frame=0,
        source_in_frame=0,
        source_out_frame=44100,
        direction=MusicDirection()
    )
    track2 = Track(
        track_id="trk_002",
        name="Music2",
        role="music",
        gain_db=0.0,
        pan=0.0,
        mute=False,
        solo=False,
        default_direction=MusicDirection(),
        clips=(clip2,)
    )
    
    prod = Production(
        production_version=1,
        production_id="prod_001",
        title="Test",
        template_id=None,
        created_at="2026-12-27T10:00:00Z",
        updated_at="2026-12-27T10:00:00Z",
        settings=ProjectSettings(duration_frames=44100),
        tracks=(track1, track2)
    )
    
    assets = {
        "ast_001": MockAsset(path="test1.wav", sample_rate=44100, channels=2, sha256="a"*64),
        "ast_002": MockAsset(path="test2.wav", sample_rate=44100, channels=2, sha256="b"*64)
    }
    resolver = MockResolver(assets)
    
    plan = build_mix_plan(prod, resolver)
    
    assert len(plan.clips) == 1
    assert plan.clips[0].clip_id == "clip_002"
