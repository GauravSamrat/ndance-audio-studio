"""Canonical timeline timing helpers for production.json v1.

Audio frames at 44,100 Hz are the only stored timeline unit. Seconds are a
deterministic presentation/input convenience and are never written back as
timing fields.
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

from ..core.validation import require_int
from .errors import ProductionError

CANONICAL_SAMPLE_RATE = 44_100
MIN_DURATION_FRAMES = 1
MAX_DURATION_FRAMES = 635_040_000  # 4 hours at 44,100 Hz

__all__ = [
    "CANONICAL_SAMPLE_RATE",
    "MIN_DURATION_FRAMES",
    "MAX_DURATION_FRAMES",
    "require_frame",
    "clip_frames",
    "timeline_end_frame",
    "canonical_source_frames",
    "frames_to_seconds",
    "seconds_to_frames",
    "format_seconds",
    "format_timecode",
]


def require_frame(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int | None = None,
) -> int:
    """Require a strict JSON integer frame value (booleans/floats rejected)."""
    return require_int(
        value,
        label,
        minimum=minimum,
        maximum=maximum,
        error=ProductionError,
    )


def clip_frames(source_in_frame: int, source_out_frame: int) -> int:
    """Return the non-empty half-open canonical length of a clip source range."""
    start = require_frame(source_in_frame, "source_in_frame")
    end = require_frame(source_out_frame, "source_out_frame")
    if end <= start:
        raise ProductionError("source_out_frame must be greater than source_in_frame.")
    return end - start


def timeline_end_frame(
    timeline_start_frame: int,
    source_in_frame: int,
    source_out_frame: int,
) -> int:
    """Return the exclusive project-timeline end frame of a clip."""
    start = require_frame(timeline_start_frame, "timeline_start_frame")
    return start + clip_frames(source_in_frame, source_out_frame)


def canonical_source_frames(native_frames: int, native_rate: int) -> int:
    """Map a native-rate source length to canonical 44,100 Hz frames.

    Uses exact integer arithmetic: ``floor(native_frames * 44100 / native_rate)``.
    """
    frames = require_int(native_frames, "native_frames", minimum=1, error=ProductionError)
    rate = require_int(native_rate, "native_rate", minimum=1, error=ProductionError)
    return (frames * CANONICAL_SAMPLE_RATE) // rate


def frames_to_seconds(frames: int) -> float:
    """Derive display seconds from canonical frames; never stored back."""
    value = require_frame(frames, "frames")
    return value / CANONICAL_SAMPLE_RATE


def seconds_to_frames(value: Any) -> int:
    """Convert a non-negative seconds value once to integer frames.

    Implements ``floor(Fraction(str(value)) * 44100 + 1/2)`` from the
    architecture. Non-decimal/ambiguous strings, non-finite numbers, booleans
    and negative values are rejected.
    """
    if isinstance(value, bool) or value is None:
        raise ProductionError("seconds value must be a finite non-negative number.")
    if isinstance(value, (int, float)) and not math.isfinite(float(value)):
        raise ProductionError("seconds value must be a finite non-negative number.")
    if isinstance(value, str):
        text = value.strip()
        if not text or "/" in text:
            raise ProductionError("seconds value must be a finite non-negative number.")
        source: Any = text
    else:
        source = value
    try:
        fraction = Fraction(str(source))
    except (ValueError, ZeroDivisionError) as exc:
        raise ProductionError("seconds value must be a finite non-negative number.") from exc
    if fraction < 0:
        raise ProductionError("seconds value must not be negative.")
    frames = math.floor(fraction * CANONICAL_SAMPLE_RATE + Fraction(1, 2))
    return require_frame(frames, "converted frames", minimum=0)


def format_seconds(frames: int, *, decimals: int = 3) -> str:
    """Format canonical frames as display-only seconds with a fixed precision."""
    if decimals < 0 or decimals > 9:
        raise ProductionError("decimals must be between 0 and 9.")
    seconds = frames_to_seconds(frames)
    return f"{seconds:.{decimals}f}"


def format_timecode(frames: int) -> str:
    """Format canonical frames as ``mm:ss.mmm`` display text."""
    value = require_frame(frames, "frames")
    milliseconds = int(round(value * 1000 / CANONICAL_SAMPLE_RATE))
    minutes, remainder = divmod(milliseconds, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"
