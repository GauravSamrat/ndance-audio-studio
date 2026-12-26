"""Display <-> canonical conversions used by Qt widgets."""

from __future__ import annotations

from ..production.timing import (
    CANONICAL_SAMPLE_RATE,
    format_timecode,
    frames_to_seconds,
    seconds_to_frames,
)

__all__ = [
    "format_seconds_text",
    "format_duration_text",
    "parse_seconds_text",
    "format_timecode",
    "grid_snap_frame",
    "frames_to_seconds",
    "seconds_to_frames",
]


def format_seconds_text(frames: int, *, decimals: int = 3) -> str:
    """Display-only seconds text derived from canonical frames."""
    return f"{frames_to_seconds(frames):.{decimals}f}"


def format_duration_text(frames: int) -> str:
    return f"{format_seconds_text(frames)} s"


def parse_seconds_text(
    text: str,
    *,
    allow_zero: bool = True,
    minimum_frames: int = 0,
    maximum_frames: int | None = None,
) -> int:
    """Convert user-entered seconds once to integer frames with exact decimal math."""
    frames = seconds_to_frames(text)
    if not allow_zero and frames == 0:
        raise ValueError("Value must be greater than zero.")
    if frames < minimum_frames:
        raise ValueError(f"Value converts to fewer than {minimum_frames} frames.")
    if maximum_frames is not None and frames > maximum_frames:
        raise ValueError(f"Value exceeds the maximum of {format_duration_text(maximum_frames)}.")
    return frames


def grid_snap_frame(frame: int, grid_frames: int) -> int:
    """Round a frame to the nearest grid point (non-negative frames)."""
    if grid_frames <= 0:
        raise ValueError("grid_frames must be positive.")
    if frame <= 0:
        return 0
    return ((frame + grid_frames // 2) // grid_frames) * grid_frames


_ = CANONICAL_SAMPLE_RATE
