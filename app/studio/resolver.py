"""Read-only resolution of a Production against the local M1 asset library."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..audio.probe import AudioInfo
from ..audio.verify import verify_audio_asset
from ..core.errors import (
    AssetVerificationError,
    ChecksumMismatchError,
    ManifestError,
    UnsupportedAudioError,
)
from ..library.library import AssetLibrary
from ..production import (
    Production,
    canonical_source_frames,
)
from ..production.io import fingerprint_file
from ..project.manifest import AssetManifest, AudioAsset, load_manifest
from .licence import LicenceSummary, build_licence_summary
from .problems import Problem


@dataclass(frozen=True)
class ResolvedClip:
    track_id: str
    clip_id: str
    asset_id: str
    asset_sha256: str
    status: str  # "ok" | "unresolved"
    problems: tuple[Problem, ...] = ()
    asset: AudioAsset | None = None
    audio_path: Path | None = None
    audio_info: AudioInfo | None = None
    canonical_source_frames: int | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok" and not self.problems


@dataclass(frozen=True)
class ResolvedProduction:
    production: Production
    library_root: Path | None
    library_available: bool
    library_error: str | None
    clips: tuple[ResolvedClip, ...]
    problems: tuple[Problem, ...]
    licence: LicenceSummary

    @property
    def is_clean(self) -> bool:
        return not self.problems

    @property
    def can_preview_export(self) -> bool:
        """M2A gate: any unresolved clip blocks preview and export."""
        return not self.problems

    def clip(self, clip_id: str) -> ResolvedClip | None:
        for item in self.clips:
            if item.clip_id == clip_id:
                return item
        return None

    def clip_status(self, clip_id: str) -> str:
        item = self.clip(clip_id)
        return "unresolved" if item is None else item.status

    def problems_for_clip(self, clip_id: str) -> tuple[Problem, ...]:
        item = self.clip(clip_id)
        return () if item is None else item.problems

    def problems_for_track(self, track_id: str) -> tuple[Problem, ...]:
        return tuple(problem for problem in self.problems if problem.track_id == track_id)

    def library_snapshot(self) -> str:
        if not self.library_available or self.library_root is None:
            return "unavailable"
        manifest_path = self.library_root / "manifest.json"
        try:
            return fingerprint_file(manifest_path)
        except Exception:
            return "unavailable"


def _library_root_and_object(library: AssetLibrary | Path | str | None) -> tuple[Path | None, AssetLibrary | None]:
    if library is None:
        return None, None
    if isinstance(library, AssetLibrary):
        return library.root, library
    obj = AssetLibrary(Path(library))
    return obj.root, obj


def resolve_production(
    production: Production,
    library: AssetLibrary | Path | str | None,
) -> ResolvedProduction:
    """Verify every clip reference without writing to library or project.

    Verification combines manifest checks with the M1 checksum/probe helpers.
    Each referenced asset is verified at most once per resolution call.
    """
    if not isinstance(production, Production):
        raise TypeError("resolve_production expects a Production value.")

    root, library_obj = _library_root_and_object(library)
    manifest: AssetManifest | None = None
    library_error: str | None = None
    if root is None or library_obj is None:
        library_error = "No asset library is selected."
    elif not root.is_dir():
        library_error = f"Asset library folder does not exist: '{root}'."
    else:
        manifest_path = root / "manifest.json"
        if not manifest_path.is_file():
            library_error = f"Library manifest is missing: '{manifest_path}'."
        else:
            try:
                manifest = load_manifest(manifest_path)
            except (ManifestError, OSError) as exc:
                library_error = f"Library manifest is unavailable or invalid: {exc}"
    library_available = manifest is not None
    licence = build_licence_summary(production, manifest)

    if not any(True for _ in production.iter_clips()):
        # Empty productions require no library/audio facts.
        return ResolvedProduction(
            production=production,
            library_root=root,
            library_available=library_available,
            library_error=library_error,
            clips=(),
            problems=(),
            licence=licence,
        )

    verification_cache: dict[tuple[str, str], dict[str, Any]] = {}
    resolved_clips: list[ResolvedClip] = []
    problems: list[Problem] = []

    for track, clip in production.iter_clips():
        clip_problems: list[Problem] = []
        asset: AudioAsset | None = None
        audio_path: Path | None = None
        audio_info: AudioInfo | None = None
        canonical_frames: int | None = None

        def add_problem(
            code: str,
            message: str,
            *,
            asset_obj: AudioAsset | None = None,
        ) -> None:
            asset_id = clip.asset_id if asset_obj is None else asset_obj.asset_id
            clip_problems.append(
                Problem(
                    code=code,
                    message=message,
                    track_id=track.track_id,
                    clip_id=clip.clip_id,
                    asset_id=asset_id,
                )
            )

        if not library_available or manifest is None or library_obj is None:
            add_problem(
                "library_unavailable",
                library_error or "Asset library is unavailable.",
            )
        else:
            asset = manifest.by_id.get(clip.asset_id)
            if asset is None:
                add_problem(
                    "asset_missing",
                    f"Asset '{clip.asset_id}' is not present in the library manifest.",
                )
            else:
                if asset.asset_type != track.role:
                    add_problem(
                        "asset_type_mismatch",
                        f"Asset '{asset.asset_id}' has type '{asset.asset_type}', "
                        f"which is not compatible with track role '{track.role}'.",
                        asset_obj=asset,
                    )
                elif asset.checksum is not None and asset.checksum.value != clip.asset_sha256:
                    add_problem(
                        "asset_changed_in_library",
                        f"Asset '{asset.asset_id}' in the library has checksum {asset.checksum.value!r}, "
                        f"but the clip snapshot expects {clip.asset_sha256!r}. Relink explicitly.",
                        asset_obj=asset,
                    )
                elif not asset.has_audio_file or asset.filename is None or asset.checksum is None:
                    add_problem(
                        "file_missing",
                        f"Asset '{asset.asset_id}' has no audio file "
                        f"(generation_status={asset.generation_status}).",
                        asset_obj=asset,
                    )
                else:
                    key = (asset.asset_id, clip.asset_sha256)
                    cached = verification_cache.get(key)
                    if cached is None:
                        candidate_path = library_obj.audio_dir / asset.filename
                        cached = {
                            "asset": asset,
                            "path": candidate_path,
                            "info": None,
                            "problem_code": None,
                            "problem_message": None,
                        }
                        if not candidate_path.is_file():
                            cached["problem_code"] = "file_missing"
                            cached["problem_message"] = (
                                f"Audio file for asset '{asset.asset_id}' is missing: "
                                f"'{candidate_path.name}'."
                            )
                        else:
                            try:
                                cached["info"] = verify_audio_asset(asset, candidate_path)
                            except ChecksumMismatchError as exc:
                                cached["problem_code"] = "file_checksum_mismatch"
                                cached["problem_message"] = str(exc)
                            except AssetVerificationError as exc:
                                cached["problem_code"] = "file_metadata_mismatch"
                                cached["problem_message"] = str(exc)
                            except UnsupportedAudioError as exc:
                                cached["problem_code"] = "audio_unreadable"
                                cached["problem_message"] = str(exc)
                            except (ManifestError, OSError) as exc:
                                cached["problem_code"] = "audio_unreadable"
                                cached["problem_message"] = str(exc)
                        verification_cache[key] = cached
                    audio_path = cached["path"]
                    if cached["problem_code"] is not None:
                        add_problem(
                            cached["problem_code"],
                            cached["problem_message"],
                            asset_obj=asset,
                        )
                    else:
                        audio_info = cached["info"]
                        canonical_frames = canonical_source_frames(
                            audio_info.frames, audio_info.sample_rate
                        )
                        if clip.source_out_frame > canonical_frames:
                            add_problem(
                                "source_out_of_range",
                                f"Clip source range [{clip.source_in_frame}, {clip.source_out_frame}) "
                                f"exceeds asset '{asset.asset_id}' canonical length of "
                                f"{canonical_frames} frames at 44,100 Hz.",
                                asset_obj=asset,
                            )

        status = "ok" if not clip_problems else "unresolved"
        resolved = ResolvedClip(
            track_id=track.track_id,
            clip_id=clip.clip_id,
            asset_id=clip.asset_id,
            asset_sha256=clip.asset_sha256,
            status=status,
            problems=tuple(clip_problems),
            asset=asset,
            audio_path=audio_path,
            audio_info=audio_info,
            canonical_source_frames=canonical_frames,
        )
        resolved_clips.append(resolved)
        problems.extend(clip_problems)

    return ResolvedProduction(
        production=production,
        library_root=root,
        library_available=library_available,
        library_error=library_error,
        clips=tuple(resolved_clips),
        problems=tuple(problems),
        licence=licence,
    )


__all__ = ["ResolvedClip", "ResolvedProduction", "resolve_production"]
