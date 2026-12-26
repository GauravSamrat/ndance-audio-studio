"""Licence summary and enforcement policy (Qt-free, verbatim manifest facts).

Export rules fixed by the architecture:
- allowed: permitted subject to licence conditions (no acknowledgement);
- conditional: warning + explicit acknowledgement;
- unknown: clearly not cleared + warning + explicit acknowledgement;
- not_allowed: hard block that no acknowledgement can override.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..production import Clip, Production, Track
from ..project.manifest import AssetManifest, AudioAsset, LicenceInfo

LICENCE_STATUSES = ("allowed", "conditional", "not_allowed", "unknown")

BADGE_TEXT = {
    "allowed": "Commercial use: allowed",
    "conditional": "Commercial use: conditional — review notes",
    "not_allowed": "Commercial use: not allowed — export blocked",
    "unknown": "Commercial use: unknown — not cleared for commercial use",
    "unresolved": "Licence not cleared (asset unresolved)",
}


def track_audibility(production: Production) -> dict[str, bool]:
    """Return track_id -> audible using mute/solo rules computed before muting."""
    any_solo = any(track.solo for track in production.tracks)
    return {
        track.track_id: (not track.mute and (not any_solo or track.solo))
        for track in production.tracks
    }


@dataclass(frozen=True)
class LicenceEntry:
    asset_id: str
    asset_sha256s: tuple[str, ...]
    clip_ids: tuple[str, ...]
    track_ids: tuple[str, ...]
    total_clip_frames: int
    audible_at_render: bool
    licence: LicenceInfo | None
    filename: str | None
    asset_type: str | None
    provider: str | None
    model_name: str | None
    model_version: str | None
    unresolved_reason: str | None = None

    @property
    def commercial_use(self) -> str:
        return self.licence.commercial_use if self.licence is not None else "unresolved"

    @property
    def hard_blocked(self) -> bool:
        return self.commercial_use == "not_allowed"

    @property
    def requires_acknowledgement(self) -> bool:
        return self.commercial_use in ("conditional", "unknown")

    @property
    def badge_text(self) -> str:
        return BADGE_TEXT[self.commercial_use]

    @property
    def licence_dict(self) -> dict | None:
        return None if self.licence is None else self.licence.to_dict()

    @property
    def attribution_required(self) -> bool:
        return bool(
            self.licence is not None
            and self.licence.attribution_required is True
            and self.licence.attribution_text
        )

    @property
    def attribution_text(self) -> str | None:
        return self.licence.attribution_text if self.attribution_required else None


@dataclass(frozen=True)
class LicenceSummary:
    entries: tuple[LicenceEntry, ...] = ()

    def counts(self) -> dict[str, int]:
        counts = {status: 0 for status in (*LICENCE_STATUSES, "unresolved")}
        for entry in self.entries:
            counts[entry.commercial_use] += 1
        return counts

    @property
    def hard_blocked_entries(self) -> tuple[LicenceEntry, ...]:
        return tuple(entry for entry in self.entries if entry.hard_blocked)

    @property
    def unresolved_entries(self) -> tuple[LicenceEntry, ...]:
        return tuple(entry for entry in self.entries if entry.commercial_use == "unresolved")

    @property
    def warning_entries(self) -> tuple[LicenceEntry, ...]:
        return tuple(entry for entry in self.entries if entry.requires_acknowledgement)

    @property
    def attribution_entries(self) -> tuple[LicenceEntry, ...]:
        return tuple(entry for entry in self.entries if entry.attribution_required)


@dataclass(frozen=True)
class LicenceDecision:
    permitted: bool
    blocked: bool
    hard_blocked: bool
    requires_acknowledgement: bool
    hard_block_asset_ids: tuple[str, ...]
    unresolved_asset_ids: tuple[str, ...]
    warning_asset_ids: tuple[str, ...]
    reasons: tuple[str, ...]


def build_licence_summary(
    production: Production,
    manifest: AssetManifest | None,
) -> LicenceSummary:
    """Collect licence facts for all clip-referenced assets, in first-use order."""
    audible_tracks = track_audibility(production)
    order: list[str] = []
    aggregated: dict[str, dict] = {}
    by_id: dict[str, AudioAsset] = {} if manifest is None else dict(manifest.by_id)

    for track, clip in production.iter_clips():
        record = aggregated.get(clip.asset_id)
        if record is None:
            order.append(clip.asset_id)
            record = {
                "sha": set(),
                "clip_ids": [],
                "track_ids": [],
                "total": 0,
                "audible": False,
            }
            aggregated[clip.asset_id] = record
        record["sha"].add(clip.asset_sha256)
        record["clip_ids"].append(clip.clip_id)
        if track.track_id not in record["track_ids"]:
            record["track_ids"].append(track.track_id)
        record["total"] += clip.clip_frames
        if audible_tracks.get(track.track_id, False):
            record["audible"] = True

    entries: list[LicenceEntry] = []
    for asset_id in order:
        record = aggregated[asset_id]
        asset = by_id.get(asset_id)
        licence = asset.licence if asset is not None else None
        entries.append(
            LicenceEntry(
                asset_id=asset_id,
                asset_sha256s=tuple(sorted(record["sha"])),
                clip_ids=tuple(record["clip_ids"]),
                track_ids=tuple(record["track_ids"]),
                total_clip_frames=int(record["total"]),
                audible_at_render=bool(record["audible"]),
                licence=licence,
                filename=asset.filename if asset is not None else None,
                asset_type=asset.asset_type if asset is not None else None,
                provider=asset.provider if asset is not None else None,
                model_name=asset.model_name if asset is not None else None,
                model_version=asset.model_version if asset is not None else None,
                unresolved_reason=None if asset is not None else "asset_missing",
            )
        )
    return LicenceSummary(entries=tuple(entries))


def evaluate_export_licence(
    summary: LicenceSummary,
    *,
    acknowledged: bool = False,
) -> LicenceDecision:
    """Apply the fixed export licence policy.

    ``acknowledged`` can satisfy warnings for ``conditional``/``unknown`` only.
    It can never override a ``not_allowed`` hard block or unresolved assets.
    """
    hard = tuple(entry.asset_id for entry in summary.hard_blocked_entries)
    unresolved = tuple(entry.asset_id for entry in summary.unresolved_entries)
    warnings = tuple(entry.asset_id for entry in summary.warning_entries)
    reasons: list[str] = []
    for entry in summary.hard_blocked_entries:
        reasons.append(
            f"Asset '{entry.asset_id}' is marked commercial_use='not_allowed'; "
            "export is hard-blocked and acknowledgement cannot override it."
        )
    for entry in summary.unresolved_entries:
        reasons.append(
            f"Asset '{entry.asset_id}' has unresolved licence facts; export is blocked."
        )
    acknowledged_flag = bool(acknowledged)
    if warnings and not acknowledged_flag:
        reasons.append(
            "Licence warnings for assets "
            + ", ".join(warnings)
            + " must be explicitly acknowledged before export."
        )
    blocked = bool(hard or unresolved)
    permitted = (not blocked) and (not warnings or acknowledged_flag)
    return LicenceDecision(
        permitted=permitted,
        blocked=blocked,
        hard_blocked=bool(hard),
        requires_acknowledgement=bool(warnings),
        hard_block_asset_ids=hard,
        unresolved_asset_ids=unresolved,
        warning_asset_ids=warnings,
        reasons=tuple(reasons),
    )


def licence_warning_text(entry: LicenceEntry) -> str:
    """Plain warning text shown in UI/report; facts are copied, never inferred."""
    if entry.licence is None:
        return (
            f"{entry.asset_id}: {entry.badge_text}. "
            "Licence facts are unavailable until the asset resolves."
        )
    parts = [f"{entry.asset_id}: {entry.badge_text}."]
    if entry.licence.name:
        parts.append(f"Licence: {entry.licence.name}.")
    if entry.licence.commercial_use_notes:
        parts.append(f"Notes: {entry.licence.commercial_use_notes}")
    if entry.licence.attribution_required and entry.licence.attribution_text:
        parts.append(f"Attribution: {entry.licence.attribution_text}")
    return " ".join(parts)


__all__ = [
    "LICENCE_STATUSES",
    "BADGE_TEXT",
    "track_audibility",
    "LicenceEntry",
    "LicenceSummary",
    "LicenceDecision",
    "build_licence_summary",
    "evaluate_export_licence",
    "licence_warning_text",
]
