"""Typed, Qt-free problem records produced by resolution and commands."""

from __future__ import annotations

from dataclasses import dataclass

PROBLEM_CODES = (
    "library_unavailable",
    "asset_missing",
    "asset_type_mismatch",
    "asset_changed_in_library",
    "file_missing",
    "audio_unreadable",
    "file_checksum_mismatch",
    "file_metadata_mismatch",
    "source_out_of_range",
)


@dataclass(frozen=True)
class Problem:
    """One blocking production problem; all problems block preview/export."""

    code: str
    message: str
    track_id: str | None = None
    clip_id: str | None = None
    asset_id: str | None = None

    def __post_init__(self) -> None:
        if self.code not in PROBLEM_CODES:
            raise ValueError(f"Unknown problem code {self.code!r}.")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("Problem.message must be non-empty.")

    @property
    def blocking(self) -> bool:
        return True

    def to_dict(self) -> dict[str, str | None]:
        return {
            "code": self.code,
            "message": self.message,
            "track_id": self.track_id,
            "clip_id": self.clip_id,
            "asset_id": self.asset_id,
        }


__all__ = ["PROBLEM_CODES", "Problem"]
