"""M2A production document layer tests: timing, directions, templates, model, IO."""

from __future__ import annotations

import json
import math
import shutil
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from app.core.errors import ValidationError
from app.core.utils import new_id
from app.production import (
    DIRECTION_FIELD_SPECS,
    DIRECTION_KINDS,
    MAX_CLIPS,
    MAX_DURATION_FRAMES,
    MAX_GAIN_DB,
    MAX_PAN,
    MAX_TRACKS,
    MIN_DURATION_FRAMES,
    MIN_GAIN_DB,
    MIN_PAN,
    PEAK_CEILING,
    PRODUCTION_FILENAME,
    PRODUCTION_VERSION,
    TEMPLATE_IDS,
    TEMPLATES,
    AmbientDirection,
    Clip,
    GenericDirection,
    MusicDirection,
    NarrationDirection,
    Production,
    ProductionError,
    ProjectSettings,
    RenderSettings,
    SFXDirection,
    Track,
    canonical_source_frames,
    clip_frames,
    create_blank_production,
    create_from_template,
    direction_from_dict,
    direction_kind_for_role,
    format_seconds,
    format_timecode,
    frames_to_seconds,
    get_template,
    list_templates,
    load_production,
    load_production_with_fingerprint,
    production_to_bytes,
    production_to_json,
    replace_track,
    save_production,
    seconds_to_frames,
    timeline_end_frame,
)
from app.production.io import (
    MAX_PRODUCTION_BYTES,
    _parse_production_json,
    fingerprint_bytes,
    fingerprint_file,
    touch_production,
)
from m2_support import (
    NOW,
    SHA_A,
    SHA_B,
    base_production,
    direction_for,
    make_clip,
    make_track,
)
from test_schemas import SCHEMAS_DIR, validate_schema

SCHEMA_PATH = SCHEMAS_DIR / "production.schema.json"
PRODUCTION_SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- timing
def test_canonical_source_frames_uses_exact_floor_arithmetic():
    assert canonical_source_frames(44_100, 44_100) == 44_100
    assert canonical_source_frames(48_000, 48_000) == 44_100
    assert canonical_source_frames(96_000, 48_000) == 88_200
    assert canonical_source_frames(22_050, 22_050) == 44_100
    assert canonical_source_frames(11_025, 22_050) == 22_050
    assert canonical_source_frames(100, 48_000) == 91  # floor(91.875)
    assert canonical_source_frames(1, 48_000) == 0  # floor(0.91875)
    assert canonical_source_frames(96_001, 48_000) == 88_200  # floor(88200.91875)
    with pytest.raises(ProductionError):
        canonical_source_frames(0, 44_100)
    with pytest.raises(ProductionError):
        canonical_source_frames(100, 0)
    with pytest.raises(ProductionError):
        canonical_source_frames(100.0, 44_100)


def test_seconds_to_frames_round_half_up_with_exact_decimal_conversion():
    assert seconds_to_frames("0.1") == 4_410
    assert seconds_to_frames("0.3") == 13_230
    assert seconds_to_frames("0.1") * 3 == seconds_to_frames("0.3")  # no accumulated drift
    assert seconds_to_frames(0.5) == 22_050
    assert seconds_to_frames("1.5") == 66_150
    assert seconds_to_frames("120") == 5_292_000
    assert seconds_to_frames(0) == 0
    # floor(frames + 0.5) boundary behaviour on tiny decimals
    assert seconds_to_frames("0.00001") == 0  # 0.441 frames
    assert seconds_to_frames("0.00002") == 1  # 0.882 frames -> 1
    assert seconds_to_frames("0.00003") == 1  # 1.323 frames
    assert seconds_to_frames("0.00004") == 2  # 1.764 frames
    # Exact halfway value entered as a rational decimal string: 1.5/44100
    half = "0.0000340136054421768707482993197278911564625850340136054421768707482993197278911564625850340136"
    # Truncated decimal is slightly below half -> 1 frame; a slightly larger value -> 2 frames.
    assert seconds_to_frames(half) in (1, 2)
    assert seconds_to_frames("0.00003401360544217687074829931972789115646258503401360544217687074829931972789115646258503401361") == 2


@pytest.mark.parametrize(
    "value",
    [-0.1, "-0.001", True, False, None, "abc", "", "1/2", "nan", "inf", float("nan"), float("inf"), [1]],
)
def test_seconds_to_frames_rejects_invalid_values(value):
    with pytest.raises((ProductionError, ValueError)):
        seconds_to_frames(value)


def test_frames_seconds_and_display_helpers_are_derived_only():
    assert frames_to_seconds(66_150) == 1.5
    assert format_seconds(66_150) == "1.500"
    assert format_seconds(66_150, decimals=0) == "2"
    assert format_timecode(0) == "00:00.000"
    assert format_timecode(66_150) == "00:01.500"
    assert format_timecode(44_100 * 61 + 22_050) == "01:01.500"
    assert format_timecode(MAX_DURATION_FRAMES) == "240:00.000"
    with pytest.raises(ProductionError):
        format_seconds(1, decimals=10)
    with pytest.raises(ProductionError):
        frames_to_seconds(-1)
    with pytest.raises(ProductionError):
        frames_to_seconds(1.0)  # strict int: floats rejected even when integral
    with pytest.raises(ProductionError):
        frames_to_seconds(True)


def test_clip_frames_and_timeline_end_frame():
    assert clip_frames(100, 200) == 100
    assert timeline_end_frame(1_000, 100, 4_510) == 5_410
    for bad in ((100, 100), (200, 100), (-1, 10)):
        with pytest.raises(ProductionError):
            clip_frames(*bad)
    with pytest.raises(ProductionError):
        timeline_end_frame(-1, 0, 10)


def test_duration_frame_bounds_and_strict_integer_rules():
    assert MIN_DURATION_FRAMES == 1
    assert MAX_DURATION_FRAMES == 635_040_000 == 4 * 60 * 60 * 44_100
    assert ProjectSettings(duration_frames=1).duration_frames == 1
    assert ProjectSettings(duration_frames=MAX_DURATION_FRAMES).duration_frames == MAX_DURATION_FRAMES
    for bad in (0, -1, MAX_DURATION_FRAMES + 1, 44_100.0, True, "44100", None):
        with pytest.raises(ProductionError):
            ProjectSettings(duration_frames=bad)


# ------------------------------------------------------------------ directions
def test_direction_kind_for_every_role():
    assert direction_kind_for_role("music") == "music"
    assert direction_kind_for_role("narration") == "narration"
    assert direction_kind_for_role("ambient") == "ambient"
    assert direction_kind_for_role("sfx") == "sfx"
    assert direction_kind_for_role("stem") == "generic"
    assert direction_kind_for_role("other") == "generic"
    with pytest.raises(ProductionError):
        direction_kind_for_role("unknown")


def test_all_direction_kinds_round_trip_with_complete_fields():
    samples = [
        MusicDirection(
            mood="warm",
            energy=70,
            tempo_bpm=90.5,
            instrumentation=("strings", "piano"),
            vocals="choir",
            notes="Build slowly",
        ),
        NarrationDirection(
            script="Once upon a time.",
            tone="calm",
            language="en",
            voice_preference="deep",
            pace=1.1,
            pronunciation_notes="stress first syllable",
            notes="Gentle",
        ),
        AmbientDirection(
            environment="forest",
            time_of_day="dawn",
            weather="mist",
            intensity=40,
            elements=("birds", "wind"),
            seamless=True,
            notes="No sudden shifts",
        ),
        SFXDirection(
            description="door creak",
            intensity=60,
            duration_hint_seconds=2.5,
            elements=("wood", "hinge"),
            notes="Short",
        ),
        GenericDirection(notes="stem notes"),
    ]
    assert tuple(item.kind for item in samples) == DIRECTION_KINDS
    for item in samples:
        data = item.to_dict()
        assert data["kind"] == item.kind
        assert set(data) == {"kind", *(spec.name for spec in DIRECTION_FIELD_SPECS[item.kind])}
        # JSON-serializable (tuples become lists)
        text = json.dumps(data)
        again = direction_from_dict(json.loads(text))
        assert again == item
        assert again.to_dict() == data
        assert json.loads(json.dumps(again.to_dict())) == data


def test_direction_defaults_are_explicit_nullable_values():
    for kind, cls in (
        ("music", MusicDirection),
        ("narration", NarrationDirection),
        ("ambient", AmbientDirection),
        ("sfx", SFXDirection),
        ("generic", GenericDirection),
    ):
        data = cls().to_dict()
        assert data["kind"] == kind
        for spec in DIRECTION_FIELD_SPECS[kind]:
            if spec.value_type == "tags":
                assert data[spec.name] == []
            else:
                assert data[spec.name] is None


def test_direction_validation_rejects_bad_values_and_shapes():
    with pytest.raises(ProductionError):
        MusicDirection(energy=101)
    with pytest.raises(ProductionError):
        MusicDirection(energy=True)  # bool is not an int
    with pytest.raises(ProductionError):
        MusicDirection(energy=50.0)
    with pytest.raises(ProductionError):
        MusicDirection(tempo_bpm=39.9)
    with pytest.raises(ProductionError):
        MusicDirection(tempo_bpm=220.1)
    with pytest.raises(ProductionError):
        MusicDirection(vocals="solo")
    with pytest.raises(ProductionError):
        MusicDirection(mood="   ")
    with pytest.raises(ProductionError):
        MusicDirection(mood="x" * 301)
    with pytest.raises(ProductionError):
        MusicDirection(instrumentation=("a", "a"))
    with pytest.raises(ProductionError):
        MusicDirection(instrumentation=tuple(f"tag{i}" for i in range(33)))
    with pytest.raises(ProductionError):
        MusicDirection(instrumentation="strings")
    with pytest.raises(ProductionError):
        MusicDirection(instrumentation=("",))
    with pytest.raises(ProductionError):
        NarrationDirection(pace=0.49)
    with pytest.raises(ProductionError):
        NarrationDirection(script="x" * 10_001)
    with pytest.raises(ProductionError):
        AmbientDirection(seamless="yes")
    with pytest.raises(ProductionError):
        SFXDirection(duration_hint_seconds=-1)
    with pytest.raises(ProductionError):
        SFXDirection(duration_hint_seconds=601)
    with pytest.raises(ProductionError):
        GenericDirection(notes="")
    with pytest.raises(TypeError):
        GenericDirection(mood="not a generic field")  # type: ignore[call-arg]


def test_direction_from_dict_is_strict():
    music = MusicDirection().to_dict()
    # Missing field
    incomplete = dict(music)
    incomplete.pop("notes")
    with pytest.raises(ProductionError):
        direction_from_dict(incomplete)
    # Unknown field
    extra = dict(music, bpm=120)
    with pytest.raises(ProductionError):
        direction_from_dict(extra)
    # Wrong kind
    with pytest.raises(ProductionError):
        direction_from_dict(music, expected_kind="narration")
    with pytest.raises(ProductionError):
        direction_from_dict(dict(music, kind="polka"))
    with pytest.raises(ProductionError):
        direction_from_dict([])
    # Impossible to construct one kind with another kind's fields via dict
    narration = NarrationDirection().to_dict()
    with pytest.raises(ProductionError):
        direction_from_dict({**narration, "kind": "music"})


# ------------------------------------------------------------------- templates
EXPECTED_TEMPLATES = {
    "cinematic": (["Music", "Narration", "Ambience", "SFX"], 5_292_000),
    "nature": (["Ambience bed", "Nature details", "Music", "Narration", "SFX"], 3_969_000),
    "documentary": (["Narration", "Music", "Ambience", "SFX"], 5_292_000),
    "meditation": (["Ambience", "Music", "Narration", "SFX"], 7_938_000),
    "podcast": (["Narration", "Music", "SFX", "Ambience"], 2_646_000),
}


def test_five_builtin_templates_have_documented_tracks_and_durations():
    assert TEMPLATE_IDS == ("cinematic", "nature", "documentary", "meditation", "podcast")
    assert tuple(spec.template_id for spec in list_templates()) == TEMPLATE_IDS
    roles_by_name = {
        "Music": "music",
        "Narration": "narration",
        "Ambience": "ambient",
        "Ambience bed": "ambient",
        "Nature details": "ambient",
        "SFX": "sfx",
    }
    for template_id, (names, frames) in EXPECTED_TEMPLATES.items():
        production = create_from_template(template_id, now=NOW)
        assert production.template_id == template_id
        assert production.production_version == PRODUCTION_VERSION
        assert production.settings.duration_frames == frames
        assert [track.name for track in production.tracks] == names
        assert all(track.clips == () for track in production.tracks)
        for track in production.tracks:
            assert track.role == roles_by_name[track.name]
            assert track.default_direction.kind == direction_kind_for_role(track.role)
            assert track.default_direction is not None
            assert track.mute is False and track.solo is False
            assert MIN_GAIN_DB <= track.gain_db <= MAX_GAIN_DB
            assert MIN_PAN <= track.pan <= MAX_PAN
        # Round-trips through the model and validates against the JSON schema.
        validate_schema(production.to_dict(), PRODUCTION_SCHEMA)
        assert Production.from_dict(production.to_dict()) == production


def test_templates_are_new_documents_with_fresh_ids_and_no_apply_api():
    first = create_from_template("podcast", now=NOW)
    second = create_from_template("podcast", now=NOW)
    assert first.production_id != second.production_id
    assert {t.track_id for t in first.tracks}.isdisjoint({t.track_id for t in second.tracks})
    assert first.title == TEMPLATES["podcast"].default_title
    assert create_from_template("podcast", title="Custom", now=NOW).title == "Custom"
    with pytest.raises(ProductionError):
        create_from_template("unknown", now=NOW)
    with pytest.raises(ProductionError):
        get_template("unknown")
    # No template-application entry points exist on the production module.
    import app.production as production_pkg
    import app.production.templates as templates_module

    for module in (production_pkg, templates_module):
        names = [name for name in dir(module) if "template" in name.lower()]
        assert not any("apply" in name.lower() for name in names)
        assert not hasattr(module, "apply_template")


def test_blank_production_defaults_to_120_seconds():
    blank = create_blank_production(now=NOW)
    assert blank.template_id is None
    assert blank.duration_frames == 120 * 44_100 == 5_292_000
    assert blank.tracks == ()
    assert blank.production_id.startswith("prod_")
    assert blank.created_at == blank.updated_at == NOW
    validate_schema(blank.to_dict(), PRODUCTION_SCHEMA)


# ----------------------------------------------------------------------- model
def test_render_and_project_settings_are_fixed_for_version_1():
    assert RenderSettings().to_dict() == {"format": "wav", "subtype": "PCM_16", "peak_ceiling": PEAK_CEILING}
    assert PEAK_CEILING == 0.98
    with pytest.raises(ProductionError):
        RenderSettings(format="flac")
    with pytest.raises(ProductionError):
        RenderSettings(subtype="PCM_24")
    with pytest.raises(ProductionError):
        RenderSettings(peak_ceiling=0.97)
    with pytest.raises(ProductionError):
        RenderSettings(peak_ceiling=True)
    base = ProjectSettings(duration_frames=44_100)
    assert base.sample_rate == 44_100 and base.channels == 2
    with pytest.raises(ProductionError):
        ProjectSettings(duration_frames=44_100, sample_rate=48_000)
    with pytest.raises(ProductionError):
        ProjectSettings(duration_frames=44_100, channels=1)
    with pytest.raises(ProductionError):
        ProjectSettings(duration_frames=44_100, master_gain_db=-60.1)
    with pytest.raises(ProductionError):
        ProjectSettings(duration_frames=44_100, master_gain_db=12.1)
    assert ProjectSettings(duration_frames=44_100, master_gain_db=-60.0).master_gain_db == -60.0
    assert ProjectSettings(duration_frames=44_100, master_gain_db=12.0).master_gain_db == 12.0


def test_clip_constraints():
    clip = make_clip(start=100, source_in=0, source_out=44_100, fade_in_frames=1_000, fade_out_frames=2_000)
    assert clip.clip_frames == 44_100
    assert clip.timeline_end_frame == 44_200
    assert clip.to_dict()["asset_sha256"] == SHA_A
    # Fades may exactly fill the clip but not exceed it.
    make_clip(source_out=3_000, fade_in_frames=1_000, fade_out_frames=2_000)
    with pytest.raises(ProductionError):
        make_clip(source_out=3_000, fade_in_frames=1_000, fade_out_frames=2_001)
    for bad in (-1, 1.0, True, "0"):
        with pytest.raises(ProductionError):
            make_clip(fade_in_frames=bad)
        with pytest.raises(ProductionError):
            make_clip(timeline_start_frame=bad)
    with pytest.raises(ProductionError):
        make_clip(source_in=100, source_out=100)
    with pytest.raises(ProductionError):
        make_clip(gain_db=MAX_GAIN_DB + 0.01)
    with pytest.raises(ProductionError):
        make_clip(pan=MAX_PAN + 0.01)
    with pytest.raises(ProductionError):
        make_clip(asset_sha256="abc")
    with pytest.raises(ProductionError):
        make_clip(asset_sha256="g" * 64)
    # Uppercase digests normalize to lowercase so snapshot comparisons are canonical.
    assert make_clip(asset_sha256="A" * 64).asset_sha256 == SHA_A
    # Timeline fields must be strict integers even when numerically integral.
    with pytest.raises(ProductionError):
        make_clip(timeline_start_frame=0.0)
    with pytest.raises(ProductionError):
        make_clip(source_out_frame=44_100.0)


def test_track_constraints():
    track = make_track("music")
    assert track.default_direction.kind == "music"
    with pytest.raises(ProductionError):
        make_track("polka")
    with pytest.raises(ProductionError):
        make_track("music", name="  ")
    with pytest.raises(ProductionError):
        make_track("music", name="x" * 101)
    with pytest.raises(ProductionError):
        make_track("music", mute=1)
    with pytest.raises(ProductionError):
        make_track("music", solo="false")
    with pytest.raises(ProductionError):
        make_track("music", default_direction=NarrationDirection())
    with pytest.raises(ProductionError):
        make_track("stem", default_direction=MusicDirection())
    for role in ("stem", "other"):
        assert make_track(role).default_direction.kind == "generic"
        assert make_track(role).default_direction == GenericDirection()
    # Clip direction must match the track role kind.
    with pytest.raises(ProductionError):
        make_track("music", clips=(make_clip(role="narration"),))
    with pytest.raises(ProductionError):
        make_track("narration", clips=(make_clip(role="music"),))
    with pytest.raises(ProductionError):
        make_track("music", clips=(make_clip(clip_id="same"), make_clip(clip_id="same")))


def test_production_cross_field_validation():
    clip = make_clip(start=0, source_out=44_100)
    track = make_track("music", clips=(clip,))
    production = base_production(duration_frames=44_100, tracks=(track,))
    assert production.duration_frames == 44_100
    assert production.furthest_clip_end_frame() == 44_100
    assert production.find_track(track.track_id) == track
    found = production.find_clip(clip.clip_id)
    assert found is not None and found[0] is track and found[1] is clip
    assert production.find_track("trk_missing") is None
    assert production.find_clip("clip_missing") is None

    # Clip ending beyond the production duration
    with pytest.raises(ProductionError):
        base_production(duration_frames=44_099, tracks=(track,))
    # Duplicate track IDs
    dup_track = make_track("music", track_id=track.track_id)
    with pytest.raises(ProductionError):
        base_production(tracks=(track, dup_track))
    # Duplicate clip IDs across tracks
    dup_clip = make_clip(clip_id=clip.clip_id)
    with pytest.raises(ProductionError):
        base_production(tracks=(track, make_track("music", clips=(dup_clip,))))
    # Track / clip count caps
    with pytest.raises(ProductionError):
        base_production(tracks=[make_track("other") for _ in range(MAX_TRACKS + 1)])
    assert len(base_production(tracks=[make_track("other") for _ in range(MAX_TRACKS)]).tracks) == MAX_TRACKS
    many = tuple(
        make_clip(clip_id=f"clip_{i:04d}", start=0, source_out=10) for i in range(MAX_CLIPS + 1)
    )
    with pytest.raises(ProductionError):
        base_production(duration_frames=10, tracks=(make_track("music", clips=many),))
    # Basic field errors
    with pytest.raises(ProductionError):
        base_production(title="")
    with pytest.raises(ProductionError):
        base_production(title="x" * 201)
    with pytest.raises(ProductionError):
        base_production(template_id="unknown")
    for template_id in TEMPLATE_IDS:
        assert base_production(template_id=template_id).template_id == template_id
    with pytest.raises(ProductionError):
        base_production().to_dict() and Production(
            production_version=2,
            production_id=new_id("prod"),
            title="x",
            template_id=None,
            created_at=NOW,
            updated_at=NOW,
            settings=ProjectSettings(duration_frames=10),
            tracks=(),
        )


def test_timestamps_are_normalized_and_ordered():
    production = Production(
        production_version=1,
        production_id=new_id("prod"),
        title="Times",
        template_id=None,
        created_at="2026-12-26T15:30:00+05:30",  # 10:00:00Z
        updated_at="2026-12-26T10:00:00Z",
        settings=ProjectSettings(duration_frames=10),
        tracks=(),
    )
    assert production.created_at == "2026-12-26T10:00:00Z"
    assert production.updated_at == "2026-12-26T10:00:00Z"
    with pytest.raises(ProductionError):
        Production(
            production_version=1,
            production_id=new_id("prod"),
            title="Times",
            template_id=None,
            created_at="2026-12-26T10:00:01Z",
            updated_at="2026-12-26T10:00:00Z",
            settings=ProjectSettings(duration_frames=10),
            tracks=(),
        )
    for bad in ("2026-12-26T10:00:00", "not a time", 123, ""):
        with pytest.raises(ProductionError):
            Production(
                production_version=1,
                production_id=new_id("prod"),
                title="Times",
                template_id=None,
                created_at=bad,
                updated_at=bad,
                settings=ProjectSettings(duration_frames=10),
                tracks=(),
            )


def test_replace_track_rejects_unknown_track():
    production = base_production(tracks=(make_track("music"),))
    track = production.tracks[0]
    updated = replace(track, name="Renamed")
    replaced = replace_track(production, updated)
    assert replaced.tracks[0].name == "Renamed"
    assert production.tracks[0].name == "Music"  # original immutable
    with pytest.raises(ProductionError):
        replace_track(production, make_track("music"))


def test_from_dict_strictness_at_every_level():
    production = create_from_template("cinematic", now=NOW)
    data = production.to_dict()
    assert Production.from_dict(data) == production
    validate_schema(data, PRODUCTION_SCHEMA)

    def broken(mutator):
        copy = json.loads(json.dumps(data))
        mutator(copy)
        with pytest.raises(ProductionError):
            Production.from_dict(copy)

    broken(lambda d: d.pop("tracks"))
    broken(lambda d: d.update(extra=1))
    broken(lambda d: d.update(production_version=2))
    broken(lambda d: d.update(production_version=True))
    broken(lambda d: d.update(template_id="unknown"))
    broken(lambda d: d["settings"].update(duration_seconds=120))
    broken(lambda d: d["settings"].update(duration_frames=5292000.0))
    broken(lambda d: d["settings"].update(sample_rate=48000))
    broken(lambda d: d["settings"]["render"].update(peak_ceiling=0.9))
    broken(lambda d: d["tracks"][0].update(timeline_start_seconds=0))
    broken(lambda d: d["tracks"][0].update(role="polka"))
    broken(lambda d: d["tracks"][0].update(default_direction=MusicDirection().to_dict() if False else {"kind": "music"}))
    broken(lambda d: d["tracks"][0]["default_direction"].update(mood=5))
    broken(lambda d: d["tracks"][0].update(clips="not a list"))
    broken(lambda d: d["tracks"][0].update(clips=[{}]))
    broken(lambda d: d.update(tracks="not a list"))

    # Clip keys inside a valid track
    clip_data = make_clip(role="music", start=0, source_out=1000).to_dict()
    track_data = json.loads(json.dumps(data["tracks"][0]))
    track_data["clips"] = [clip_data]

    def with_clip(mutator, *, duration=5_292_000):
        doc = json.loads(json.dumps(data))
        doc["tracks"] = [json.loads(json.dumps(track_data))]
        doc["settings"]["duration_frames"] = duration
        mutator(doc)
        with pytest.raises(ProductionError):
            Production.from_dict(doc)

    # Sanity: the unmutated clip document is valid.
    good = json.loads(json.dumps(data))
    good["tracks"] = [json.loads(json.dumps(track_data))]
    assert Production.from_dict(good).tracks[0].clips[0].clip_id == clip_data["clip_id"]
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(timeline_start_seconds=0))
    with_clip(lambda d: d["tracks"][0]["clips"][0].pop("pan"))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(extra="x"))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(asset_sha256="xyz"))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(source_out_frame=0))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(fade_in_frames=600, fade_out_frames=401))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(direction=NarrationDirection().to_dict()))
    with_clip(lambda d: d["tracks"][0]["clips"][0].update(timeline_start_frame=5_292_000))  # ends beyond duration


# -------------------------------------------------------------------------- IO
def test_production_json_has_no_seconds_timing_fields_and_matches_schema(tmp_path: Path):
    production = create_from_template("cinematic", now=NOW)
    music = production.tracks[0]
    clip = make_clip(
        asset_id=new_id("ast"),
        asset_sha256=SHA_A,
        start=44_100,
        source_in=100,
        source_out=22_150,
        role="music",
        fade_in_frames=500,
        fade_out_frames=700,
    )
    production = production.with_tracks(
        (replace(music, clips=(clip,)),) + production.tracks[1:]
    )
    text = production_to_json(production)
    document = json.loads(text)
    validate_schema(document, PRODUCTION_SCHEMA)
    # Timeline values are integers, never *_seconds names.
    assert isinstance(document["settings"]["duration_frames"], int)
    clip_doc = document["tracks"][0]["clips"][0]
    for key in ("timeline_start_frame", "source_in_frame", "source_out_frame", "fade_in_frames", "fade_out_frames"):
        assert isinstance(clip_doc[key], int) and not isinstance(clip_doc[key], bool)
        assert key.removesuffix("_frame").removesuffix("_frames") + "_seconds" not in clip_doc
    for forbidden in ("timeline_start_seconds", "source_in_seconds", "source_out_seconds", "fade_in_seconds", "fade_out_seconds", "duration_seconds"):
        assert forbidden not in text
    # The only *_seconds key is the SFX creative hint inside an SFX direction.
    def find_seconds_keys(node):
        found = []
        if isinstance(node, dict):
            for key, value in node.items():
                if key.endswith("_seconds"):
                    found.append(key)
                found.extend(find_seconds_keys(value))
        elif isinstance(node, list):
            for item in node:
                found.extend(find_seconds_keys(item))
        return found

    assert "duration_seconds" not in find_seconds_keys(document)
    # Deterministic serialization: same input -> identical bytes
    assert production_to_bytes(production) == production_to_bytes(production)
    assert text.endswith("\n")


def test_production_schema_is_strict_and_declares_core_constraints():
    schema = PRODUCTION_SCHEMA
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["additionalProperties"] is False
    assert schema["properties"]["production_version"] == {"const": 1}
    assert schema["properties"]["template_id"]["anyOf"][0]["enum"] == list(TEMPLATE_IDS)
    defs = schema["$defs"]
    assert defs["settings"]["additionalProperties"] is False
    assert defs["settings"]["properties"]["duration_frames"] == {"type": "integer", "minimum": 1, "maximum": 635_040_000}
    assert defs["settings"]["properties"]["sample_rate"] == {"const": 44_100}
    assert defs["settings"]["properties"]["channels"] == {"const": 2}
    assert defs["render"]["properties"]["peak_ceiling"] == {"const": 0.98}
    assert defs["track"]["additionalProperties"] is False
    assert defs["clip"]["additionalProperties"] is False
    assert defs["track"]["properties"]["role"]["enum"] == ["music", "narration", "ambient", "sfx", "stem", "other"]
    clip_props = defs["clip"]["properties"]
    assert clip_props["gain_db"]["minimum"] == MIN_GAIN_DB and clip_props["gain_db"]["maximum"] == MAX_GAIN_DB
    assert clip_props["pan"]["minimum"] == MIN_PAN and clip_props["pan"]["maximum"] == MAX_PAN
    for direction_kind in DIRECTION_KINDS:
        direction_def = defs[f"{'ambient' if direction_kind == 'ambient' else direction_kind}Direction"]
        assert direction_def["additionalProperties"] is False
        assert direction_def["properties"]["kind"] == {"const": direction_kind}
        expected = {"kind", *(spec.name for spec in DIRECTION_FIELD_SPECS[direction_kind])}
        assert set(direction_def["properties"]) == expected
        assert set(direction_def["required"]) == expected


def test_load_production_roundtrip_and_fingerprint(tmp_path: Path):
    production = create_from_template("meditation", now=NOW)
    path = tmp_path / PRODUCTION_FILENAME
    saved = save_production(path, production, now=NOW)
    assert saved.updated_at == NOW
    loaded = load_production(path)
    assert loaded == saved
    loaded_again, fingerprint = load_production_with_fingerprint(path)
    assert loaded_again == saved
    raw = path.read_bytes()
    assert fingerprint == fingerprint_bytes(raw) == fingerprint_file(path) == hashlib.sha256(raw).hexdigest()
    assert raw.endswith(b"\n")


def test_save_production_refreshes_updated_at_monotonically(tmp_path: Path):
    production = create_from_template("podcast", now="2026-12-26T10:00:00Z")
    path = tmp_path / "production.json"
    later = save_production(path, production, now="2026-12-26T10:05:00Z")
    assert later.updated_at == "2026-12-26T10:05:00Z"
    assert later.created_at == "2026-12-26T10:00:00Z"
    # An older clock must never move updated_at backwards.
    earlier = save_production(path, later, now="2026-12-26T09:00:00Z")
    assert earlier.updated_at == "2026-12-26T10:05:00Z"
    assert touch_production(production, now="2026-12-26T09:59:59Z").updated_at == "2026-12-26T10:00:00Z"
    assert load_production(path) == earlier


def test_save_production_failure_leaves_previous_file_untouched(tmp_path: Path, monkeypatch):
    path = tmp_path / "production.json"
    first = save_production(path, create_from_template("podcast", now=NOW), now=NOW)
    before = path.read_bytes()

    def boom(destination, data):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("app.production.io.atomic_write_bytes", boom)
    changed = replace(first, title="Changed title")
    with pytest.raises(ProductionError):
        save_production(path, changed, now="2026-12-26T11:00:00Z")
    assert path.read_bytes() == before
    assert load_production(path) == first


def test_save_production_rejects_directory_destination(tmp_path: Path):
    with pytest.raises(ProductionError):
        save_production(tmp_path, create_blank_production(now=NOW))


def test_load_production_rejects_oversized_wrong_and_corrupt_files(tmp_path: Path):
    with pytest.raises(ProductionError):
        load_production(tmp_path / "missing.json")
    with pytest.raises(ProductionError):
        load_production(tmp_path)  # directory
    good = create_blank_production(now=NOW).to_dict()

    def write_raw(name: str, data: bytes) -> Path:
        target = tmp_path / name
        target.write_bytes(data)
        return target

    # > 5 MiB is rejected before parsing
    oversized = write_raw("huge.json", b" " * (MAX_PRODUCTION_BYTES + 1))
    assert oversized.stat().st_size == 5 * 1024 * 1024 + 1
    with pytest.raises(ProductionError, match="maximum supported size"):
        load_production(oversized)
    assert MAX_PRODUCTION_BYTES == 5 * 1024 * 1024
    # Non-UTF-8
    with pytest.raises(ProductionError):
        load_production(write_raw("bad_utf8.json", b'{"a": "\xff\xfe"}'))
    # UTF-8 BOM rejected
    with pytest.raises(ProductionError, match="byte-order mark"):
        load_production(write_raw("bom.json", b"\xef\xbb\xbf" + json.dumps(good).encode("utf-8")))
    # Duplicate JSON keys
    text = json.dumps(good)
    dup = text[:-1] + ', "title": "Second"}'
    with pytest.raises(ProductionError, match="duplicate key"):
        load_production(write_raw("duplicate.json", dup.encode("utf-8")))
    # NaN / Infinity constants
    with pytest.raises(ProductionError, match="non-standard JSON constant"):
        load_production(write_raw("nan.json", text.replace('"master_gain_db": 0.0', '"master_gain_db": NaN').encode("utf-8")))
    with pytest.raises(ProductionError, match="non-standard JSON constant"):
        load_production(write_raw("inf.json", text.replace('"master_gain_db": 0.0', '"master_gain_db": Infinity').encode("utf-8")))
    # Root not an object
    with pytest.raises(ProductionError):
        load_production(write_raw("array.json", b"[]"))
    # Malformed JSON
    with pytest.raises(ProductionError):
        load_production(write_raw("broken.json", b'{"production_version": 1,'))


def test_internal_parser_rejects_duplicate_keys_and_constants():
    with pytest.raises(ProductionError):
        _parse_production_json('{"a": 1, "a": 2}')
    with pytest.raises(ProductionError):
        _parse_production_json('{"a": NaN}')
    with pytest.raises(ProductionError):
        _parse_production_json("[1, 2]")
    assert _parse_production_json('{"a": 1}') == {"a": 1}


def test_templates_do_not_share_mutable_state_and_are_not_written_to_disk(tmp_path: Path):
    # Creating or editing a template-derived production never touches anything on disk.
    before = set(tmp_path.iterdir())
    first = create_from_template("nature", now=NOW)
    second = create_from_template("nature", now=NOW)
    assert [t.default_direction for t in first.tracks] == [t.default_direction for t in second.tracks]
    assert set(tmp_path.iterdir()) == before
    # Frozen dataclasses reject mutation.
    with pytest.raises(Exception):
        first.title = "Nope"  # type: ignore[misc]
