"""M2A Qt-free studio tests: resolver, licence policy, commands, controller, session."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.core.errors import AssError
from app.library.library import AssetLibrary
from app.production import (
    MAX_DURATION_FRAMES,
    TEMPLATE_IDS,
    MusicDirection,
    NarrationDirection,
    Production,
    ProjectSettings,
    create_blank_production,
    create_from_template,
    load_production,
    save_production,
)
from app.production.errors import ProductionError
from app.project.manifest import LicenceInfo
from app.studio import (
    BADGE_TEXT,
    CommandError,
    ExternalChangeError,
    LicenceDecision,
    Problem,
    SessionError,
    StudioController,
    StudioSession,
    build_licence_summary,
    evaluate_export_licence,
    resolve_production,
    track_audibility,
)
from app.studio.commands import (
    add_clip,
    add_track,
    delete_clip,
    delete_clips,
    move_clip,
    move_clips,
    relink_clip,
    remove_track,
    rename_track,
    set_clip_direction,
    set_clip_fades,
    set_clip_gain_db,
    set_clip_pan,
    set_master_gain_db,
    set_project_duration,
    set_title,
    set_track_default_direction,
    set_track_gain_db,
    set_track_mute,
    set_track_pan,
    set_track_solo,
    trim_clip,
)
from m2_support import (
    NOW,
    SHA_A,
    SHA_B,
    base_production,
    direction_for,
    import_named_wav,
    import_wav,
    make_clip,
    make_library,
    make_track,
    manifest_asset_entry,
    read_manifest,
    sha256_bytes,
    tree_fingerprint,
    write_manifest,
)

V4_ROOT = Path(__file__).resolve().parents[1]


def _licence(commercial_use: str, name: str, **kwargs) -> LicenceInfo:
    return LicenceInfo(name=name, commercial_use=commercial_use, **kwargs)


def _production_with(asset, *, role: str = "music", source_out: int = 44_100, **track_kwargs):
    clip = make_clip(
        asset_id=asset.asset_id,
        asset_sha256=asset.checksum.value,
        source_out=source_out,
        role=role,
    )
    track = make_track(role, clips=(clip,), **track_kwargs)
    production = base_production(duration_frames=max(441_000, source_out + 1_000), tracks=(track,))
    return production, track, clip


# -------------------------------------------------------------------- resolver
def test_resolve_clean_project_is_read_only(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music", duration=1.0, sample_rate=44_100)
    production, track, clip = _production_with(asset)
    before = tree_fingerprint(library.root)
    project_bytes = json.dumps(production.to_dict()).encode("utf-8")

    resolved = resolve_production(production, library)

    assert resolved.is_clean and resolved.can_preview_export
    assert resolved.library_available and resolved.library_error is None
    assert resolved.library_root == library.root.resolve() if resolved.library_root is not None else True
    assert len(resolved.clips) == 1
    item = resolved.clips[0]
    assert item.ok and item.status == "ok" and item.problems == ()
    assert item.clip_id == clip.clip_id and item.track_id == track.track_id
    assert item.asset_id == asset.asset_id and item.asset_sha256 == asset.checksum.value
    assert item.audio_path == library.audio_dir / asset.filename
    assert item.audio_info is not None and item.audio_info.sample_rate == 44_100
    assert item.canonical_source_frames == 44_100
    assert resolved.clip(clip.clip_id) is item
    assert resolved.clip_status(clip.clip_id) == "ok"
    assert resolved.clip("clip_missing") is None
    assert resolved.problems_for_clip(clip.clip_id) == ()
    assert resolved.problems_for_track(track.track_id) == ()
    assert resolved.licence.counts() == {
        "allowed": 0,
        "conditional": 0,
        "not_allowed": 0,
        "unknown": 1,
        "unresolved": 0,
    }
    assert resolved.library_snapshot() == sha256_bytes((library.root / "manifest.json").read_bytes())
    # Resolution never writes to the library or project.
    assert tree_fingerprint(library.root) == before
    assert json.dumps(production.to_dict()).encode("utf-8") == project_bytes
    # Accepts a path as well as an AssetLibrary.
    by_path = resolve_production(production, library.root)
    assert by_path.is_clean and by_path.clips[0].ok


def test_resolve_non_44100_source_uses_floor_canonical_length(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music48.wav", asset_type="music", duration=2.0, sample_rate=48_000, channels=2)
    production, _, clip = _production_with(asset, source_out=88_200)
    resolved = resolve_production(production, library)
    assert resolved.is_clean
    assert resolved.clips[0].audio_info.sample_rate == 48_000
    assert resolved.clips[0].audio_info.channels == 2
    assert resolved.clips[0].canonical_source_frames == 88_200
    # One frame beyond the canonical length is out of range (never clamped).
    one_too_far = production.with_tracks(
        (replace(production.tracks[0], clips=(replace(clip, source_out_frame=88_201),)),)
    )
    resolved = resolve_production(one_too_far, library)
    assert not resolved.is_clean
    assert [p.code for p in resolved.problems] == ["source_out_of_range"]
    assert resolved.clips[0].canonical_source_frames == 88_200
    assert resolved.clips[0].status == "unresolved"


def test_resolve_empty_production_needs_no_library(tmp_path: Path):
    production = create_blank_production(now=NOW)
    for library in (None, tmp_path / "does_not_exist"):
        resolved = resolve_production(production, library)
        assert resolved.is_clean and resolved.can_preview_export
        assert resolved.clips == () and resolved.problems == ()
        assert resolved.licence.entries == ()
    resolved = resolve_production(production, None)
    assert resolved.library_available is False and resolved.library_error


def test_resolve_reports_library_unavailable_per_clip(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    production, _, _ = _production_with(asset)

    def codes(result):
        return [p.code for p in result.problems]

    # No library configured
    result = resolve_production(production, None)
    assert codes(result) == ["library_unavailable"]
    assert result.clips[0].status == "unresolved" and not result.can_preview_export
    assert result.licence.entries[0].commercial_use == "unresolved"
    assert result.licence.entries[0].licence is None

    # Folder missing
    result = resolve_production(production, tmp_path / "missing_library")
    assert codes(result) == ["library_unavailable"]
    assert result.library_available is False

    # Manifest missing
    empty_library = tmp_path / "empty_library"
    empty_library.mkdir()
    result = resolve_production(production, empty_library)
    assert codes(result) == ["library_unavailable"]

    # Manifest invalid JSON
    invalid = tmp_path / "invalid_library"
    invalid.mkdir()
    (invalid / "manifest.json").write_text("{not json", encoding="utf-8")
    result = resolve_production(production, invalid)
    assert codes(result) == ["library_unavailable"]
    assert "manifest" in result.library_error.lower()


def test_resolve_asset_missing_and_type_mismatch(tmp_path: Path):
    library = make_library(tmp_path)
    music = import_wav(library, tmp_path / "music.wav", asset_type="music", duration=1.0)
    narration = import_wav(library, tmp_path / "narration.wav", asset_type="narration", duration=1.2)

    missing_prod, _, _ = _production_with(
        replace(music, asset_id="ast_" + "0" * 32, checksum=music.checksum)
    )
    result = resolve_production(missing_prod, library)
    assert [p.code for p in result.problems] == ["asset_missing"]
    assert result.problems[0].asset_id == "ast_" + "0" * 32
    assert result.clips[0].asset is None

    # A narration asset placed on a music-role track is a type mismatch.
    mismatch_clip = make_clip(
        asset_id=narration.asset_id, asset_sha256=narration.checksum.value, role="music", source_out=44_100
    )
    mismatch_prod = base_production(tracks=(make_track("music", clips=(mismatch_clip,)),))
    result = resolve_production(mismatch_prod, library)
    assert [p.code for p in result.problems] == ["asset_type_mismatch"]
    assert result.clips[0].asset is not None  # manifest facts still available for the inspector


def test_resolve_asset_changed_in_library(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    production, _, _ = _production_with(asset, )
    changed_clip = replace(production.tracks[0].clips[0], asset_sha256=SHA_B)
    changed = production.with_tracks((replace(production.tracks[0], clips=(changed_clip,)),))
    result = resolve_production(changed, library)
    assert [p.code for p in result.problems] == ["asset_changed_in_library"]
    assert result.library_available is True
    # The project snapshot is never silently rewritten.
    assert changed.tracks[0].clips[0].asset_sha256 == SHA_B
    assert load_library_checksum(library, asset.asset_id) == asset.checksum.value


def load_library_checksum(library: AssetLibrary, asset_id: str) -> str:
    return manifest_asset_entry(library, asset_id)["checksum"]["value"]


def test_resolve_file_missing_when_file_deleted_or_asset_inactive(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    production, _, _ = _production_with(asset)

    # Variant 1: manifest still active, audio file deleted from disk.
    audio_file = library.audio_dir / asset.filename
    audio_file.unlink()
    result = resolve_production(production, library)
    assert [p.code for p in result.problems] == ["file_missing"]
    assert result.clips[0].asset is not None

    # Variant 2: manifest record is inactive (no audio file).
    library2 = make_library(tmp_path / "other")
    asset2 = import_wav(library2, tmp_path / "music2.wav", asset_type="music", duration=1.5, frequency=330.0)
    production2, _, _ = _production_with(asset2, source_out=66_150)
    data = read_manifest(library2)
    data["assets"][0].update(
        source_kind="generated",
        provider="local-test",
        model_name="test-model",
        model_version="1",
        prompt_or_text="unused in M2A test",
        generation_status="failed",
        filename=None,
        checksum=None,
        sample_rate=None,
        channels=None,
        duration_seconds=None,
        job_id="job_" + "1" * 32,
        request_asset_id="ast_" + "2" * 32,
    )
    write_manifest(library2, data)
    result = resolve_production(production2, library2)
    assert [p.code for p in result.problems] == ["file_missing"]


def test_resolve_file_checksum_mismatch(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    production, _, _ = _production_with(asset)
    audio_file = library.audio_dir / asset.filename
    audio_file.write_bytes(audio_file.read_bytes() + b"tampered")
    result = resolve_production(production, library)
    assert [p.code for p in result.problems] == ["file_checksum_mismatch"]
    assert result.clips[0].status == "unresolved"
    # Read-only: the tampered file is not "repaired" or rewritten.
    assert audio_file.read_bytes().endswith(b"tampered")


def test_resolve_file_metadata_mismatch(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music", sample_rate=44_100)
    production, _, _ = _production_with(asset)
    data = read_manifest(library)
    data["assets"][0]["sample_rate"] = 48_000  # file stays 44.1 kHz, checksum still matches
    write_manifest(library, data)
    result = resolve_production(production, library)
    assert [p.code for p in result.problems] == ["file_metadata_mismatch"]


def test_resolve_audio_unreadable(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    audio_file = library.audio_dir / asset.filename
    garbage = b"this is definitely not a wave file"
    audio_file.write_bytes(garbage)
    new_digest = sha256_bytes(garbage)
    data = read_manifest(library)
    data["assets"][0]["checksum"]["value"] = new_digest
    write_manifest(library, data)
    production, _, _ = _production_with(asset)
    clip = replace(production.tracks[0].clips[0], asset_sha256=new_digest)
    production = production.with_tracks((replace(production.tracks[0], clips=(clip,)),))
    result = resolve_production(production, library)
    assert [p.code for p in result.problems] == ["audio_unreadable"]


def test_resolve_source_out_of_range_never_clamps(tmp_path: Path):
    library = make_library(tmp_path)
    asset = import_wav(library, tmp_path / "music.wav", asset_type="music")
    production, _, clip = _production_with(asset, source_out=44_101)
    result = resolve_production(production, library)
    assert [p.code for p in result.problems] == ["source_out_of_range"]
    assert "44100" in result.problems[0].message
    assert result.clips[0].canonical_source_frames == 44_100
    # Exact end is accepted.
    exact = production.with_tracks((replace(production.tracks[0], clips=(replace(clip, source_out_frame=44_100),)),))
    assert resolve_production(exact, library).is_clean


def test_resolver_reports_every_unresolved_clip_and_problem():
    # Two clips each with an independent problem -> two blocking problems.
    library_prod = base_production(
        duration_frames=441_000,
        tracks=(
            make_track(
                "music",
                clips=(
                    make_clip(asset_id="ast_" + "1" * 32, asset_sha256=SHA_A),
                    make_clip(asset_id="ast_" + "2" * 32, asset_sha256=SHA_B, start=44_100),
                ),
            ),
        ),
    )
    result = resolve_production(library_prod, None)
    assert [p.code for p in result.problems] == ["library_unavailable", "library_unavailable"]
    assert [p.clip_id for p in result.problems] == [c.clip_id for c in library_prod.tracks[0].clips]
    assert all(p.track_id == library_prod.tracks[0].track_id for p in result.problems)
    assert len(result.problems_for_track(library_prod.tracks[0].track_id)) == 2
    for clip in library_prod.tracks[0].clips:
        assert result.clip_status(clip.clip_id) == "unresolved"
        assert result.problems_for_clip(clip.clip_id)[0].blocking is True


def test_problem_record_is_typed_and_validated():
    problem = Problem(code="asset_missing", message="missing", track_id="trk_x", clip_id="clip_x", asset_id="ast_x")
    assert problem.blocking is True
    assert problem.to_dict()["code"] == "asset_missing"
    with pytest.raises(ValueError):
        Problem(code="not_a_code", message="x")
    with pytest.raises(ValueError):
        Problem(code="asset_missing", message="   ")


# --------------------------------------------------------------------- licence
def _four_licence_library(tmp_path: Path):
    library = make_library(tmp_path)
    spec = [
        ("a_allowed", "music", _licence("allowed", "CC0", attribution_required=False), 1.0, 300.0),
        (
            "b_conditional",
            "music",
            _licence(
                "conditional",
                "CC-BY 4.0",
                commercial_use_notes="Credit the composer.",
                attribution_required=True,
                attribution_text="Music by Test Composer",
            ),
            1.2,
            320.0,
        ),
        ("c_unknown", "music", None, 1.4, 340.0),
        (
            "d_not_allowed",
            "music",
            _licence("not_allowed", "All rights reserved", commercial_use_notes="Personal listening only."),
            1.6,
            360.0,
        ),
    ]
    assets = {}
    for name, asset_type, licence, duration, frequency in spec:
        assets[name] = import_named_wav(
            library,
            tmp_path / "sources",
            name,
            asset_type=asset_type,
            duration=duration,
            frequency=frequency,
            licence=licence,
        )
    return library, assets


def _production_for_assets(assets_by_track):
    tracks = []
    for index, (track_name, asset) in enumerate(assets_by_track):
        clip = make_clip(
            asset_id=asset.asset_id,
            asset_sha256=asset.checksum.value,
            start=index * 10_000,
            source_out=44_100,
            role="music",
        )
        tracks.append(make_track("music", name=track_name, clips=(clip,)))
    return base_production(duration_frames=441_000, tracks=tracks)


def test_licence_summary_collects_all_clip_assets_in_first_use_order(tmp_path: Path):
    library, assets = _four_licence_library(tmp_path)
    production = _production_for_assets(
        [("T1", assets["c_unknown"]), ("T2", assets["d_not_allowed"]), ("T3", assets["a_allowed"]), ("T4", assets["b_conditional"])]
    )
    summary = build_licence_summary(production, library.load())
    assert [entry.asset_id for entry in summary.entries] == [
        assets["c_unknown"].asset_id,
        assets["d_not_allowed"].asset_id,
        assets["a_allowed"].asset_id,
        assets["b_conditional"].asset_id,
    ]
    assert summary.counts() == {"allowed": 1, "conditional": 1, "not_allowed": 1, "unknown": 1, "unresolved": 0}
    by_id = {entry.asset_id: entry for entry in summary.entries}
    allowed = by_id[assets["a_allowed"].asset_id]
    conditional = by_id[assets["b_conditional"].asset_id]
    unknown = by_id[assets["c_unknown"].asset_id]
    not_allowed = by_id[assets["d_not_allowed"].asset_id]
    # Licence facts are copied verbatim.
    for entry, asset in (
        (allowed, assets["a_allowed"]),
        (conditional, assets["b_conditional"]),
        (unknown, assets["c_unknown"]),
        (not_allowed, assets["d_not_allowed"]),
    ):
        assert entry.licence_dict == asset.licence.to_dict()
        assert entry.filename == asset.filename and entry.provider == asset.provider
        assert entry.total_clip_frames == 44_100
        assert entry.audible_at_render is True
    assert allowed.commercial_use == "allowed" and not allowed.requires_acknowledgement and not allowed.hard_blocked
    assert conditional.commercial_use == "conditional" and conditional.requires_acknowledgement
    assert conditional.attribution_required and conditional.attribution_text == "Music by Test Composer"
    assert unknown.commercial_use == "unknown" and unknown.requires_acknowledgement
    assert "not cleared for commercial use" in unknown.badge_text
    assert not_allowed.commercial_use == "not_allowed" and not_allowed.hard_blocked
    assert len(summary.warning_entries) == 2 and len(summary.hard_blocked_entries) == 1
    assert len(summary.attribution_entries) == 1


def test_licence_summary_audibility_uses_mute_solo_before_muting(tmp_path: Path):
    library, assets = _four_licence_library(tmp_path)
    production = _production_for_assets(
        [("T1", assets["a_allowed"]), ("T2", assets["b_conditional"]), ("T3", assets["c_unknown"])]
    )
    # Track order: a_allowed, b_conditional, c_unknown.
    # Mute track 1, solo track 2: only track 2 is audible; muted & non-solo tracks excluded.
    t1, t2, t3 = production.tracks
    muted_solo = production.with_tracks(
        (replace(t1, mute=True), replace(t2, solo=True), replace(t3, mute=False, solo=False))
    )
    assert track_audibility(muted_solo) == {t1.track_id: False, t2.track_id: True, t3.track_id: False}
    summary = build_licence_summary(muted_solo, library.load())
    assert [entry.commercial_use for entry in summary.entries] == ["allowed", "conditional", "unknown"]
    assert [entry.audible_at_render for entry in summary.entries] == [False, True, False]
    assert len(summary.entries) == 3  # muted/soloed-out assets still listed and counted

    # Any solo suppresses non-solo tracks even if the solo track itself is muted.
    muted_solo_itself = production.with_tracks(
        (replace(t1, solo=True, mute=True), replace(t2, solo=False, mute=False), replace(t3, solo=False, mute=False))
    )
    assert track_audibility(muted_solo_itself) == {t1.track_id: False, t2.track_id: False, t3.track_id: False}
    summary = build_licence_summary(muted_solo_itself, library.load())
    assert all(not entry.audible_at_render for entry in summary.entries)

    # Without any solo, mute alone decides.
    only_mute = production.with_tracks((replace(t1, mute=True), t2, t3))
    assert track_audibility(only_mute) == {t1.track_id: False, t2.track_id: True, t3.track_id: True}


def test_export_licence_policy_enforces_all_statuses(tmp_path: Path):
    library, assets = _four_licence_library(tmp_path)
    by_status = {name.split("_", 1)[1]: asset for name, asset in assets.items()}

    def summary_for(*names):
        production = _production_for_assets([(f"T{i}", by_status[name]) for i, name in enumerate(names)])
        return build_licence_summary(production, library.load())

    allowed_only = summary_for("allowed")
    decision = evaluate_export_licence(allowed_only)
    assert isinstance(decision, LicenceDecision)
    assert decision.permitted and not decision.blocked and not decision.requires_acknowledgement
    assert decision.reasons == ()
    assert evaluate_export_licence(allowed_only, acknowledged=True).permitted

    for status in ("conditional", "unknown"):
        summary = summary_for(status)
        unack = evaluate_export_licence(summary)
        assert not unack.permitted and not unack.blocked and unack.requires_acknowledgement
        assert unack.warning_asset_ids == (by_status[status].asset_id,)
        assert any("acknowledged" in reason for reason in unack.reasons)
        ack = evaluate_export_licence(summary, acknowledged=True)
        assert ack.permitted and not ack.blocked and ack.warning_asset_ids == (by_status[status].asset_id,)
        assert ack.reasons == ()

    not_allowed_summary = summary_for("not_allowed")
    for acknowledged in (False, True):
        decision = evaluate_export_licence(not_allowed_summary, acknowledged=acknowledged)
        assert not decision.permitted and decision.blocked and decision.hard_blocked
        assert decision.hard_block_asset_ids == (by_status["not_allowed"].asset_id,)
        assert any("cannot override" in reason for reason in decision.reasons)
    assert not_allowed_summary.counts()["not_allowed"] == 1
    assert not_allowed_summary.entries[0].badge_text == BADGE_TEXT["not_allowed"]

    # Mixed: acknowledgement clears warnings but never the hard block.
    mixed = summary_for("allowed", "conditional", "unknown", "not_allowed")
    decision = evaluate_export_licence(mixed, acknowledged=True)
    assert not decision.permitted and decision.blocked and decision.hard_blocked
    assert decision.warning_asset_ids == (by_status["conditional"].asset_id, by_status["unknown"].asset_id)
    assert not evaluate_export_licence(mixed, acknowledged=False).permitted


def test_unresolved_licence_facts_block_even_with_acknowledgement():
    asset = None
    production = _production_for_assets([])  # empty
    clip = make_clip(asset_id="ast_" + "9" * 32, asset_sha256=SHA_A, role="music")
    production = base_production(tracks=(make_track("music", clips=(clip,)),))
    summary = build_licence_summary(production, None)
    assert summary.counts()["unresolved"] == 1
    entry = summary.entries[0]
    assert entry.commercial_use == "unresolved" and entry.licence is None and entry.unresolved_reason == "asset_missing"
    assert entry.badge_text == BADGE_TEXT["unresolved"]
    for acknowledged in (False, True):
        decision = evaluate_export_licence(summary, acknowledged=acknowledged)
        assert not decision.permitted and decision.blocked
        assert decision.unresolved_asset_ids == ("ast_" + "9" * 32,)
    # Empty summary is trivially permitted.
    empty = build_licence_summary(create_blank_production(now=NOW), None)
    assert empty.entries == () and evaluate_export_licence(empty).permitted


# ---------------------------------------------------------------- Qt-free layer
def test_production_and_studio_do_not_import_qt():
    for package in ("production", "studio"):
        for path in (V4_ROOT / "app" / package).glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith(("PySide6", "shiboken6")), path
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    assert not module.startswith(("PySide6", "shiboken6")), path


# -------------------------------------------------------------------- commands
def _controller_with_template(template_id: str = "podcast") -> tuple[StudioController, Production]:
    controller = StudioController()
    production = controller.new_from_template(template_id, now=NOW)
    return controller, production


def test_command_helpers_reject_invalid_without_mutation():
    controller, production = _controller_with_template()
    track = production.tracks[1]  # Music
    with pytest.raises(ProductionError):
        set_title(production, "  ")
    with pytest.raises(ProductionError):
        set_title(production, "x" * 201)
    with pytest.raises(ProductionError):
        set_project_duration(production, 0)
    with pytest.raises(ProductionError):
        set_project_duration(production, MAX_DURATION_FRAMES + 1)
    with pytest.raises(ProductionError):
        set_project_duration(production, 2_646_000.0)
    with pytest.raises(ProductionError):
        set_master_gain_db(production, 12.5)
    with pytest.raises(ProductionError):
        set_master_gain_db(production, -61)
    with pytest.raises(ProductionError):
        add_track(production, name="X", role="polka")
    with pytest.raises(ProductionError):
        add_track(production, name="", role="music")
    with pytest.raises(CommandError):
        remove_track(production, "trk_missing")
    with pytest.raises(CommandError):
        rename_track(production, "trk_missing", "X")
    with pytest.raises(CommandError):
        set_track_gain_db(production, "trk_missing", 0.0)
    with pytest.raises(ProductionError):
        set_track_gain_db(production, track.track_id, 99.0)
    with pytest.raises(ProductionError):
        set_track_pan(production, track.track_id, 2.0)
    with pytest.raises(ProductionError):
        set_track_mute(production, track.track_id, "yes")
    with pytest.raises(ProductionError):
        set_track_solo(production, track.track_id, 1)
    with pytest.raises(CommandError):
        set_clip_gain_db(production, "clip_missing", 0.0)
    with pytest.raises(CommandError):
        set_clip_pan(production, "clip_missing", 0.0)
    with pytest.raises(CommandError):
        set_clip_fades(production, "clip_missing", fade_in_frames=0)
    with pytest.raises(CommandError):
        delete_clip(production, "clip_missing")
    with pytest.raises(CommandError):
        delete_clips(production, [])
    with pytest.raises(CommandError):
        delete_clips(production, ["clip_missing"])
    with pytest.raises(CommandError):
        move_clip(production, "clip_missing", 0)
    with pytest.raises(CommandError):
        move_clips(production, [], 10)
    with pytest.raises(CommandError):
        trim_clip(production, "clip_missing", source_in_frame=0)
    with pytest.raises(CommandError):
        relink_clip(production, "clip_missing", asset_id="ast_x", asset_sha256=SHA_A, asset_type="music", canonical_source_frames=100)
    assert controller.production == production and controller.history_length == 0


def test_command_track_and_project_edits_are_pure():
    controller, production = _controller_with_template()
    original = production
    renamed = set_title(production, "Renamed")
    assert renamed.title == "Renamed" and production.title == "Podcast Episode"
    longer = set_project_duration(production, 4_410_000)
    assert longer.duration_frames == 4_410_000 and production.duration_frames == 2_646_000
    louder = set_master_gain_db(production, 3.5)
    assert louder.settings.master_gain_db == 3.5 and production.settings.master_gain_db == 0.0
    added = add_track(production, name="Extra", role="music")
    assert len(added.tracks) == len(production.tracks) + 1
    assert added.tracks[-1].name == "Extra" and added.tracks[-1].role == "music"
    assert added.tracks[-1].gain_db == -3.0 and added.tracks[-1].pan == 0.0
    assert added.tracks[-1].default_direction == MusicDirection()
    inserted = add_track(production, name="First", role="other", position=0)
    assert inserted.tracks[0].name == "First" and inserted.tracks[0].role == "other"
    with pytest.raises(ProductionError):
        add_track(production, name="Bad", role="music", position=99)
    music = production.tracks[1]
    renamed_track = rename_track(production, music.track_id, "Score")
    assert renamed_track.tracks[1].name == "Score"
    gained = set_track_gain_db(production, music.track_id, 2.5)
    assert gained.tracks[1].gain_db == 2.5
    panned = set_track_pan(production, music.track_id, -0.5)
    assert panned.tracks[1].pan == -0.5
    muted = set_track_mute(production, music.track_id, True)
    assert muted.tracks[1].mute is True
    soloed = set_track_solo(production, music.track_id, True)
    assert soloed.tracks[1].solo is True
    removed = remove_track(production, music.track_id)
    assert music.track_id not in {t.track_id for t in removed.tracks}
    with pytest.raises(ProductionError):
        set_track_default_direction(production, music.track_id, NarrationDirection())
    new_direction = MusicDirection(mood="calm", energy=25)
    directed = set_track_default_direction(production, music.track_id, new_direction)
    assert directed.tracks[1].default_direction == new_direction
    # Every helper above left the original untouched.
    assert production == original


def test_add_clip_validates_role_copies_direction_and_auto_extends():
    controller, production = _controller_with_template("podcast")
    tracks = {track.role: track for track in production.tracks}
    music = tracks["music"]
    narration = tracks["narration"]
    music.default_direction  # default direction should be copied into new clips
    assert music.default_direction.mood == "upbeat, friendly"
    added = add_clip(
        production,
        track_id=music.track_id,
        asset_id="ast_" + "a" * 32,
        asset_sha256=SHA_A,
        asset_type="music",
        timeline_start_frame=0,
        source_in_frame=0,
        source_out_frame=44_100,
    )
    clip = added.tracks[1].clips[0]
    assert clip.direction == music.default_direction and clip.direction is not None
    assert clip.clip_id.startswith("clip_")
    assert added.duration_frames == production.duration_frames  # inside default 60 s duration
    # Wrong asset type for the track role is rejected.
    with pytest.raises(CommandError):
        add_clip(
            production,
            track_id=music.track_id,
            asset_id="ast_" + "a" * 32,
            asset_sha256=SHA_A,
            asset_type="narration",
            timeline_start_frame=0,
            source_out_frame=44_100,
        )
    with pytest.raises(CommandError):
        add_clip(
            production,
            track_id="trk_missing",
            asset_id="ast_" + "a" * 32,
            asset_sha256=SHA_A,
            asset_type="music",
            timeline_start_frame=0,
            source_out_frame=44_100,
        )
    with pytest.raises(ProductionError):
        add_clip(
            production,
            track_id=music.track_id,
            asset_id="ast_" + "a" * 32,
            asset_sha256=SHA_A,
            asset_type="music",
            timeline_start_frame=0,
            source_out_frame=0,
        )
    # Clip placed past the end auto-extends the same result in one command.
    blank = create_blank_production(duration_frames=44_100, now=NOW)
    blank = add_track(blank, name="Music", role="music")
    extended = add_clip(
        blank,
        track_id=blank.tracks[0].track_id,
        asset_id="ast_" + "a" * 32,
        asset_sha256=SHA_A,
        asset_type="music",
        timeline_start_frame=22_050,
        source_out_frame=44_100,
    )
    assert extended.duration_frames == 22_050 + 44_100 == 66_150
    assert extended.tracks[0].clips[0].timeline_end_frame == 66_150
    # A clip whose end exceeds the 4-hour cap is rejected.
    huge = create_blank_production(duration_frames=MAX_DURATION_FRAMES, now=NOW)
    huge = add_track(huge, name="Music", role="music")
    with pytest.raises(ProductionError):
        add_clip(
            huge,
            track_id=huge.tracks[0].track_id,
            asset_id="ast_" + "a" * 32,
            asset_sha256=SHA_A,
            asset_type="music",
            timeline_start_frame=MAX_DURATION_FRAMES,
            source_out_frame=10,
        )


def _production_with_two_clips():
    production = create_blank_production(duration_frames=441_000, now=NOW)
    controller = StudioController()
    controller._install(production, saved=False, path=None, fingerprint=None)
    controller.apply("Add music", add_track, name="Music", role="music")
    music_id = controller.production.tracks[0].track_id
    controller.apply(
        "Add clip 1",
        add_clip,
        track_id=music_id,
        asset_id="ast_" + "1" * 32,
        asset_sha256=SHA_A,
        asset_type="music",
        timeline_start_frame=44_100,
        source_out_frame=88_200,
    )
    controller.apply(
        "Add clip 2",
        add_clip,
        track_id=music_id,
        asset_id="ast_" + "2" * 32,
        asset_sha256=SHA_B,
        asset_type="music",
        timeline_start_frame=220_500,
        source_out_frame=88_200,
    )
    return controller, controller.production


def test_move_trim_fade_delete_and_relink_commands():
    controller, production = _production_with_two_clips()
    music = production.tracks[0]
    clip1, clip2 = music.clips
    assert clip2.timeline_end_frame == 220_500 + 88_200 == 308_700

    # Move: negative rejected, otherwise positional update; auto-extends past the end.
    with pytest.raises(CommandError):
        move_clip(production, clip1.clip_id, -1)
    moved = move_clip(production, clip1.clip_id, 430_000)
    assert moved.tracks[0].clips[0].timeline_start_frame == 430_000
    assert moved.duration_frames == 430_000 + 88_200
    assert production.duration_frames == 441_000  # original untouched

    # Grouped move is atomic: if any clip would cross frame 0, nothing changes.
    with pytest.raises(CommandError):
        move_clips(production, [clip1.clip_id, clip2.clip_id], -300_000)
    shifted = move_clips(production, [clip1.clip_id, clip2.clip_id], 10_000)
    assert [c.timeline_start_frame for c in shifted.tracks[0].clips] == [54_100, 230_500]
    # Delta that pushes the last clip past duration auto-extends once.
    shifted_far = move_clips(production, [clip1.clip_id, clip2.clip_id], 200_000)
    assert shifted_far.duration_frames == 308_700 + 200_000 == 508_700
    with pytest.raises(CommandError):
        move_clips(production, [clip1.clip_id], 10.5)  # type: ignore[arg-type]

    # Trim: partial source range, both ends, and fade clamping in one command.
    trimmed = trim_clip(production, clip1.clip_id, timeline_start_frame=50_000, source_in_frame=10_000, source_out_frame=80_000)
    assert trimmed.tracks[0].clips[0].source_in_frame == 10_000
    assert trimmed.tracks[0].clips[0].source_out_frame == 80_000
    assert trimmed.tracks[0].clips[0].timeline_end_frame == 50_000 + 70_000 == 120_000
    with pytest.raises(ProductionError):
        trim_clip(production, clip1.clip_id, source_in_frame=5_000, source_out_frame=5_000)
    # Trim beyond current project duration is rejected (no silent auto-extend).
    with pytest.raises(CommandError):
        trim_clip(production, clip2.clip_id, source_out_frame=308_701)  # ends at 308701 > 441000? adjust below
    # Use first clip to force beyond duration.
    with pytest.raises(CommandError):
        trim_clip(production, clip1.clip_id, timeline_start_frame=400_000)
    # Fades: valid, clamped by trim, and rejected when they exceed the clip.
    faded = set_clip_fades(production, clip1.clip_id, fade_in_frames=4_410, fade_out_frames=8_820)
    assert faded.tracks[0].clips[0].fade_in_frames == 4_410
    assert faded.tracks[0].clips[0].fade_out_frames == 8_820
    with pytest.raises(ProductionError):
        set_clip_fades(production, clip1.clip_id, fade_in_frames=50_000, fade_out_frames=50_000)
    with pytest.raises(ProductionError):
        set_clip_fades(production, clip1.clip_id, fade_in_frames=-1)
    clamped = trim_clip(
        faded,
        clip1.clip_id,
        source_in_frame=0,
        source_out_frame=10_000,
        fade_in_frames=5_000,
        fade_out_frames=5_000,
    )
    assert clamped.tracks[0].clips[0].clip_frames == 10_000
    assert clamped.tracks[0].clips[0].fade_in_frames + clamped.tracks[0].clips[0].fade_out_frames == 10_000

    # Clip gain / pan.
    gained = set_clip_gain_db(production, clip1.clip_id, -6.0)
    assert gained.tracks[0].clips[0].gain_db == -6.0
    panned = set_clip_pan(production, clip1.clip_id, 0.25)
    assert panned.tracks[0].clips[0].pan == 0.25
    with pytest.raises(ProductionError):
        set_clip_gain_db(production, clip1.clip_id, 13.0)
    with pytest.raises(ProductionError):
        set_clip_pan(production, clip1.clip_id, -1.5)

    # Clip Creative Direction must match the track role.
    with pytest.raises(CommandError):
        set_clip_direction(production, clip1.clip_id, NarrationDirection())
    directed = set_clip_direction(production, clip1.clip_id, MusicDirection(mood="tense"))
    assert directed.tracks[0].clips[0].direction.mood == "tense"
    assert production.tracks[0].clips[0].direction.mood is None

    # Delete clip and grouped delete (atomic).
    one_left = delete_clip(production, clip1.clip_id)
    assert [c.clip_id for c in one_left.tracks[0].clips] == [clip2.clip_id]
    both_gone = delete_clips(production, [clip1.clip_id, clip2.clip_id])
    assert both_gone.tracks[0].clips == ()
    with pytest.raises(CommandError):
        delete_clips(production, [clip1.clip_id, "clip_missing"])
    assert len(production.tracks[0].clips) == 2

    # Relink: compatible role, replacement long enough, only id + sha change.
    with pytest.raises(CommandError):
        relink_clip(production, clip1.clip_id, asset_id="ast_" + "3" * 32, asset_sha256="c" * 64, asset_type="narration", canonical_source_frames=88_200)
    with pytest.raises(CommandError):
        relink_clip(production, clip1.clip_id, asset_id="ast_" + "3" * 32, asset_sha256="c" * 64, asset_type="music", canonical_source_frames=88_199)
    relinked = relink_clip(
        production,
        clip1.clip_id,
        asset_id="ast_" + "3" * 32,
        asset_sha256="c" * 64,
        asset_type="music",
        canonical_source_frames=88_200,
    )
    updated = relinked.tracks[0].clips[0]
    assert updated.asset_id == "ast_" + "3" * 32 and updated.asset_sha256 == "c" * 64
    for field in ("clip_id", "timeline_start_frame", "source_in_frame", "source_out_frame", "gain_db", "pan", "fade_in_frames", "fade_out_frames", "direction"):
        assert getattr(updated, field) == getattr(clip1, field)


# -------------------------------------------------------------------- controller
def test_controller_history_dirty_and_selection_semantics(tmp_path: Path):
    session = StudioSession()
    controller = StudioController(session=session)
    assert controller.production is None and not controller.is_dirty and not controller.can_undo
    with pytest.raises(CommandError):
        controller.apply("Nothing", add_track, name="X", role="music")

    production = controller.new_blank(title="History", now=NOW)
    assert controller.production == production and controller.is_dirty  # unsaved new document
    assert controller.history_length == 0 and not controller.can_undo and not controller.can_redo

    notifications = []
    controller.add_listener(lambda: notifications.append(1))
    controller.apply("Add music", add_track, name="Music", role="music")
    assert controller.history_length == 1 and controller.can_undo and not controller.can_redo
    assert controller.undo_label == "Add music" and controller.redo_label is None
    assert notifications
    track_id = controller.production.tracks[0].track_id

    # A no-op command adds no history entry and does not notify.
    before_count = len(notifications)
    controller.apply("Rename to same", rename_track, track_id, "Music")
    assert controller.history_length == 1 and len(notifications) == before_count
    # An invalid command changes nothing and adds no history.
    with pytest.raises(CommandError):
        controller.apply("Bad rename", rename_track, "trk_missing", "X")
    assert controller.history_length == 1
    # A command returning a non-Production is rejected.
    with pytest.raises(CommandError):
        controller.apply("Bad command", lambda p: "not a production")  # type: ignore[arg-type]

    controller.apply("Rename track", rename_track, track_id, "Score")
    controller.apply("Mute track", set_track_mute, track_id, True)
    assert controller.history_length == 3
    # Undo / redo walk the stack.
    controller.undo()
    assert controller.production.tracks[0].mute is False and controller.can_redo
    assert controller.undo_label == "Rename track" and controller.redo_label == "Mute track"
    controller.redo()
    assert controller.production.tracks[0].mute is True
    controller.undo()
    controller.undo()
    assert controller.production.tracks[0].name == "Music"
    assert controller.history_length == 3 and not controller.can_redo is False

    # New edit after undo discards redo.
    controller.apply("Solo track", set_track_solo, track_id, True)
    assert controller.history_length == 2 and not controller.can_redo
    assert controller.redo_label is None
    controller.redo()  # no-op when nothing to redo
    assert controller.history_length == 2

    # Save marks clean; undo back to the saved point becomes clean again; redo dirty again.
    path = tmp_path / "production.json"
    saved = controller.save_project(path)
    assert not controller.is_dirty and controller.path == path and controller.fingerprint is not None
    assert controller.history_length == 2  # save does not clear the stack
    controller.undo()
    assert controller.is_dirty  # track still has old name "Music" vs saved "Score"
    controller.redo()
    assert not controller.is_dirty
    assert controller.production.to_dict() | {"updated_at": saved.updated_at} == saved.to_dict()
    controller.undo()
    controller.apply("Add ambience", add_track, name="Ambience", role="ambient")
    assert controller.is_dirty and not controller.can_redo
    # Reload from disk resets history and returns to the saved state.
    controller.reload_from_disk()
    assert not controller.can_undo and not controller.can_redo and not controller.is_dirty
    assert controller.production.title == "History"
    assert [track.name for track in controller.production.tracks] == ["Music"]
    assert controller.production.tracks[0].solo is True  # saved state had Solo active

    # Selection helpers.
    controller.apply("Unmute", set_track_mute, track_id, False)
    controller.apply("Add ambience track", add_track, name="Temp", role="ambient")
    ambience_track_id = controller.production.tracks[-1].track_id
    controller.apply(
        "Add ambience clip",
        add_clip,
        track_id=ambience_track_id,
        asset_id="ast_" + "4" * 32,
        asset_sha256=SHA_A,
        asset_type="ambient",
        timeline_start_frame=0,
        source_out_frame=44_100,
    )
    controller.clear_selection()
    ambience_track = controller.production.tracks[-1]
    controller.select_clip(ambience_track.clips[0].clip_id)
    assert controller.selected_clip_id == ambience_track.clips[0].clip_id
    assert controller.selected_track_id == ambience_track.track_id
    controller.select_track(track_id)
    assert controller.selected_track_id == track_id and controller.selected_clip_id is None
    controller.select_clip(ambience_track.clips[0].clip_id)
    controller.apply("Delete clip", delete_clip, ambience_track.clips[0].clip_id)
    assert controller.selected_clip_id is None
    with pytest.raises(CommandError):
        controller.select_clip("clip_missing")
    with pytest.raises(CommandError):
        controller.select_track("trk_missing")


def test_controller_history_cap_is_100_entries():
    controller = StudioController()
    controller.new_blank(now=NOW)
    controller.apply("Add track", add_track, name="Music", role="music")
    for index in range(110):
        controller.apply(f"Gain {index}", set_track_gain_db, controller.production.tracks[0].track_id, float(index % 5))
    assert controller.history_length == 100
    assert controller.history_index == 100
    undone = 0
    while controller.can_undo:
        controller.undo()
        undone += 1
    assert undone == 100
    assert not controller.can_undo
    redone = 0
    while controller.can_redo:
        controller.redo()
        redone += 1
    assert redone == 100


def test_controller_gesture_coalescing_cancel_and_finish():
    controller, production = _production_with_two_clips()
    clip_id = production.tracks[0].clips[0].clip_id
    initial_clip = production.tracks[0].clips[0]
    base_history = controller.history_length

    # Several live updates become one history entry at finish.
    controller.update_gesture("drag:1", "Move clip", move_clip, clip_id, 50_000)
    controller.update_gesture("drag:1", "Move clip", move_clip, clip_id, 60_000)
    controller.update_gesture("drag:1", "Move clip", move_clip, clip_id, 70_000)
    assert controller.gesture_active
    assert controller.production.tracks[0].clips[0].timeline_start_frame == 70_000
    assert controller.history_length == base_history  # not committed yet
    with pytest.raises(CommandError):
        controller.update_gesture("other", "Other", move_clip, clip_id, 0)
    assert controller.finish_gesture() is True
    assert not controller.gesture_active
    assert controller.history_length == base_history + 1
    assert controller.undo_label == "Move clip"
    controller.undo()
    assert controller.production.tracks[0].clips[0].timeline_start_frame == initial_clip.timeline_start_frame
    assert controller.history_length == base_history + 1  # undo redoable
    controller.redo()
    assert controller.production.tracks[0].clips[0].timeline_start_frame == 70_000

    # Cancel restores the pre-gesture production and records nothing.
    base_history = controller.history_length
    controller.update_gesture("trim:1", "Trim clip", trim_clip, clip_id, source_out_frame=80_000)
    assert controller.production.tracks[0].clips[0].source_out_frame == 80_000
    assert controller.cancel_gesture() is True
    assert controller.production.tracks[0].clips[0].source_out_frame == initial_clip.source_out_frame
    assert controller.history_length == base_history and not controller.gesture_active

    # A gesture with no net change commits no entry.
    controller.update_gesture("drag:2", "Move clip", move_clip, clip_id, 70_000)
    assert controller.finish_gesture() is False
    assert controller.history_length == base_history

    # A regular apply while a gesture is active finishes the gesture first.
    controller.update_gesture("drag:3", "Move clip", move_clip, clip_id, 80_000)
    controller.apply("Rename track", rename_track, controller.production.tracks[0].track_id, "Score")
    assert not controller.gesture_active
    assert controller.history_length == base_history + 2
    assert controller.undo_label == "Rename track"
    # Undo the rename, then the gesture.
    controller.undo()
    controller.undo()
    assert controller.production.tracks[0].clips[0].timeline_start_frame == 70_000
    assert controller.finish_gesture() is False and controller.cancel_gesture() is False


def test_controller_library_setter_is_explicit_and_not_history():
    library = AssetLibrary(Path("C:/tmp/does-not-need-to-exist-for-this-test"))
    controller = StudioController()
    controller.new_blank(now=NOW)
    controller.set_library(library)
    assert controller.library is library and controller.history_length == 0
    controller.set_library(None)
    assert controller.library is None


# ---------------------------------------------------------------------- session
def test_session_open_save_and_external_change_conflict(tmp_path: Path):
    session = StudioSession()
    production = create_from_template("podcast", now=NOW)
    path = tmp_path / "production.json"
    saved = session.save(production, path)
    assert saved.path == path and saved.fingerprint == sha256_bytes(path.read_bytes())
    assert saved.production.updated_at >= production.updated_at
    loaded = session.open(path)
    assert loaded.production == saved.production and loaded.fingerprint == saved.fingerprint

    # Saving over an existing file without the expected fingerprint is refused.
    with pytest.raises(ExternalChangeError):
        session.save(production, path)
    with pytest.raises(ExternalChangeError):
        session.save(production, path, expected_fingerprint="0" * 64)
    assert load_production(path) == saved.production
    # Correct expected fingerprint succeeds.
    edited = replace(saved.production, title="Edited Once")
    second = session.save(edited, path, expected_fingerprint=saved.fingerprint, now="2026-12-26T12:00:00Z")
    assert second.fingerprint != saved.fingerprint
    assert load_production(path).title == "Edited Once"

    # Simulated external modification: conflict detected, file left untouched.
    external = load_production(path).to_dict()
    external["title"] = "External Edit"
    path.write_text(json.dumps(external, indent=2) + "\n", encoding="utf-8")
    external_bytes = path.read_bytes()
    assert session.has_external_change(path, second.fingerprint) is True
    assert session.has_external_change(path, sha256_bytes(external_bytes)) is False
    with pytest.raises(ExternalChangeError):
        session.save(replace(second.production, title="Local Edit"), path, expected_fingerprint=second.fingerprint)
    assert path.read_bytes() == external_bytes
    # Explicit overwrite (after user confirmation) is allowed.
    overwritten = session.save(replace(second.production, title="Overwrite"), path, expected_fingerprint=second.fingerprint, overwrite=True)
    assert load_production(path).title == "Overwrite"
    assert overwritten.fingerprint == sha256_bytes(path.read_bytes())

    # Save As to a new path without overwrite when it exists -> refused.
    other = tmp_path / "other.json"
    session.save(production, other)
    with pytest.raises(ExternalChangeError):
        session.save(edited, other)
    assert session.has_external_change(tmp_path / "missing.json", saved.fingerprint) is True
    with pytest.raises(SessionError):
        session.save(production, tmp_path)  # directory destination


def test_controller_save_failure_keeps_dirty_state_and_previous_file(tmp_path: Path, monkeypatch):
    controller = StudioController()
    controller.new_blank(title="Failure", now=NOW)
    controller.apply("Rename", set_title, "Prepare Save")
    path = tmp_path / "production.json"
    controller.save_project(path)
    assert not controller.is_dirty
    controller.apply("Rename again", set_title, "Second Version")
    assert controller.is_dirty
    before_bytes = path.read_bytes()
    before_production = controller.production
    before_fingerprint = controller.fingerprint

    def fail_save(*args, **kwargs):
        raise ProductionError("simulated disk full")

    monkeypatch.setattr("app.studio.session.save_production", fail_save)
    with pytest.raises(ProductionError):
        controller.save_project()
    assert controller.is_dirty
    assert controller.production is before_production
    assert controller.fingerprint == before_fingerprint
    assert path.read_bytes() == before_bytes
    assert controller.can_undo


def test_session_open_rejects_invalid_files(tmp_path: Path):
    session = StudioSession()
    with pytest.raises(ProductionError):
        session.open(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text('{"production_version": 2}', encoding="utf-8")
    with pytest.raises(ProductionError):
        session.open(bad)
    # Opening a bad file leaves an existing controller document untouched.
    controller = StudioController()
    original = controller.new_blank(now=NOW)
    with pytest.raises(ProductionError):
        controller.open_project(bad)
    assert controller.production == original


def test_new_from_template_controller_has_no_apply_and_fresh_history():
    controller = StudioController()
    for template_id in TEMPLATE_IDS:
        production = controller.new_from_template(template_id, now=NOW)
        assert production.template_id == template_id
        assert controller.history_length == 0 and not controller.can_undo and controller.is_dirty
        assert controller.path is None and controller.fingerprint is None
    for forbidden in ("apply_template", "applyTemplate", "set_template"):
        assert not hasattr(controller, forbidden)
        assert not hasattr(StudioSession(), forbidden)
