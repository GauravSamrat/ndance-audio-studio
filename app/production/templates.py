"""Built-in M2 templates and blank-project creation (new projects only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..core.utils import new_id, normalize_timestamp, utc_now_iso
from .direction import (
    AmbientDirection,
    GenericDirection,
    MusicDirection,
    NarrationDirection,
    SFXDirection,
)
from .errors import ProductionError
from .model import (
    PRODUCTION_VERSION,
    Production,
    ProjectSettings,
    RenderSettings,
    TEMPLATE_IDS,
    Track,
)
from .timing import CANONICAL_SAMPLE_RATE

DEFAULT_DURATION_FRAMES = 120 * CANONICAL_SAMPLE_RATE
ROLE_DEFAULT_GAIN_DB: dict[str, float] = {
    "music": -3.0,
    "narration": 0.0,
    "ambient": -6.0,
    "sfx": -3.0,
    "stem": -3.0,
    "other": 0.0,
}
_ROLE_DEFAULT_LABEL = {
    "music": "Music",
    "narration": "Narration",
    "ambient": "Ambience",
    "sfx": "SFX",
    "stem": "Stem",
    "other": "Other",
}


@dataclass(frozen=True)
class TemplateTrackSpec:
    name: str
    role: str
    gain_db: float
    pan: float
    default_direction: Any


@dataclass(frozen=True)
class TemplateSpec:
    template_id: str
    default_title: str
    description: str
    duration_frames: int
    tracks: tuple[TemplateTrackSpec, ...]


def _track(name: str, role: str, direction: Any, *, gain_db: float | None = None) -> TemplateTrackSpec:
    return TemplateTrackSpec(
        name=name,
        role=role,
        gain_db=ROLE_DEFAULT_GAIN_DB[role] if gain_db is None else gain_db,
        pan=0.0,
        default_direction=direction,
    )


TEMPLATES: dict[str, TemplateSpec] = {
    "cinematic": TemplateSpec(
        template_id="cinematic",
        default_title="Cinematic Story",
        description="Orchestral spaces, narration, ambience bed and accents for a scored story.",
        duration_frames=120 * CANONICAL_SAMPLE_RATE,
        tracks=(
            _track(
                "Music",
                "music",
                MusicDirection(
                    mood="cinematic, emotional",
                    energy=45,
                    vocals="none",
                    notes="Shape the emotional arc and leave room for narration.",
                ),
            ),
            _track(
                "Narration",
                "narration",
                NarrationDirection(
                    tone="warm, grounded",
                    language="en",
                    pace=1.0,
                    notes="Lead the story with clear, unhurried phrasing.",
                ),
            ),
            _track(
                "Ambience",
                "ambient",
                AmbientDirection(
                    environment="scene-setting bed",
                    intensity=30,
                    seamless=True,
                    notes="Keep the bed subtle under music and narration.",
                ),
            ),
            _track(
                "SFX",
                "sfx",
                SFXDirection(
                    description="Accents and transitions",
                    notes="Use sparingly to mark scene transitions.",
                ),
            ),
        ),
    ),
    "nature": TemplateSpec(
        template_id="nature",
        default_title="Nature Soundscape",
        description="Layered natural ambience, close details, music, narration and effects.",
        duration_frames=90 * CANONICAL_SAMPLE_RATE,
        tracks=(
            _track(
                "Ambience bed",
                "ambient",
                AmbientDirection(
                    environment="wide natural soundscape",
                    intensity=40,
                    seamless=True,
                    notes="A continuous, believable outdoor bed.",
                ),
            ),
            _track(
                "Nature details",
                "ambient",
                AmbientDirection(
                    environment="close nature details",
                    intensity=25,
                    notes="Birds, water, insects and other foreground details.",
                ),
            ),
            _track(
                "Music",
                "music",
                MusicDirection(
                    mood="organic, spacious",
                    energy=30,
                    vocals="none",
                    notes="Restrained texture that supports the landscape.",
                ),
            ),
            _track(
                "Narration",
                "narration",
                NarrationDirection(
                    tone="warm, curious",
                    language="en",
                    pace=0.95,
                    notes="Gentle observational delivery.",
                ),
            ),
            _track(
                "SFX",
                "sfx",
                SFXDirection(
                    description="Natural accents and transitions",
                    notes="Keep accents gentle and local to the scene.",
                ),
            ),
        ),
    ),
    "documentary": TemplateSpec(
        template_id="documentary",
        default_title="Documentary Story",
        description="Narration-led structure with reflective music, ambience and effects.",
        duration_frames=120 * CANONICAL_SAMPLE_RATE,
        tracks=(
            _track(
                "Narration",
                "narration",
                NarrationDirection(
                    tone="clear, authoritative",
                    language="en",
                    pace=1.0,
                    notes="Prioritize clarity and factual pacing.",
                ),
            ),
            _track(
                "Music",
                "music",
                MusicDirection(
                    mood="reflective, restrained",
                    energy=35,
                    vocals="none",
                    notes="Support the narrative without competing with speech.",
                ),
            ),
            _track(
                "Ambience",
                "ambient",
                AmbientDirection(
                    environment="documentary scene atmosphere",
                    intensity=25,
                    seamless=True,
                    notes="Ground each section in a believable place.",
                ),
            ),
            _track(
                "SFX",
                "sfx",
                SFXDirection(
                    description="Editorial transitions and accents",
                    notes="Mark chapter changes cleanly.",
                ),
            ),
        ),
    ),
    "meditation": TemplateSpec(
        template_id="meditation",
        default_title="Meditation Journey",
        description="Long-form calm ambience, gentle music, narration and soft accents.",
        duration_frames=180 * CANONICAL_SAMPLE_RATE,
        tracks=(
            _track(
                "Ambience",
                "ambient",
                AmbientDirection(
                    environment="calm, spacious atmosphere",
                    intensity=25,
                    seamless=True,
                    notes="Slow, unobtrusive texture with no sudden shifts.",
                ),
            ),
            _track(
                "Music",
                "music",
                MusicDirection(
                    mood="peaceful, meditative",
                    energy=20,
                    vocals="none",
                    notes="Long tones, gentle movement and generous silence.",
                ),
            ),
            _track(
                "Narration",
                "narration",
                NarrationDirection(
                    tone="calm, intimate",
                    language="en",
                    pace=0.85,
                    notes="Slow delivery with generous pauses.",
                ),
            ),
            _track(
                "SFX",
                "sfx",
                SFXDirection(
                    description="Gentle bells or singing bowls",
                    notes="Use rarely and leave long decays.",
                ),
            ),
        ),
    ),
    "podcast": TemplateSpec(
        template_id="podcast",
        default_title="Podcast Episode",
        description="Conversational narration with a friendly theme, stingers and light room tone.",
        duration_frames=60 * CANONICAL_SAMPLE_RATE,
        tracks=(
            _track(
                "Narration",
                "narration",
                NarrationDirection(
                    tone="conversational, clear",
                    language="en",
                    pace=1.0,
                    notes="Keep speech natural and easy to follow.",
                ),
            ),
            _track(
                "Music",
                "music",
                MusicDirection(
                    mood="upbeat, friendly",
                    energy=50,
                    vocals="none",
                    notes="Theme and transitions; duck under speech later in a mix.",
                ),
            ),
            _track(
                "SFX",
                "sfx",
                SFXDirection(
                    description="Stingers and transitions",
                    notes="Short, clean marks between segments.",
                ),
            ),
            _track(
                "Ambience",
                "ambient",
                AmbientDirection(
                    environment="light room tone",
                    intensity=15,
                    seamless=True,
                    notes="Very quiet bed to smooth edits.",
                ),
            ),
        ),
    ),
}

if tuple(TEMPLATES) != TEMPLATE_IDS:
    raise RuntimeError("Template registry does not match TEMPLATE_IDS.")


def list_templates() -> tuple[TemplateSpec, ...]:
    """Return the five built-in templates in fixed order."""
    return tuple(TEMPLATES[template_id] for template_id in TEMPLATE_IDS)


def get_template(template_id: str) -> TemplateSpec:
    try:
        return TEMPLATES[template_id]
    except KeyError as exc:
        raise ProductionError(
            f"Unknown template_id {template_id!r}; expected one of: {', '.join(TEMPLATE_IDS)}."
        ) from exc


def _timestamps(now: str | None) -> tuple[str, str]:
    stamp = utc_now_iso() if now is None else normalize_timestamp(now, "now", error=ProductionError)
    return stamp, stamp


def create_blank_production(
    *,
    title: str = "Untitled Production",
    duration_frames: int = DEFAULT_DURATION_FRAMES,
    now: str | None = None,
) -> Production:
    """Create a fresh empty production (no templates, no tracks, no history)."""
    created, updated = _timestamps(now)
    return Production(
        production_version=PRODUCTION_VERSION,
        production_id=new_id("prod"),
        title=title,
        template_id=None,
        created_at=created,
        updated_at=updated,
        settings=ProjectSettings(
            duration_frames=duration_frames,
            sample_rate=CANONICAL_SAMPLE_RATE,
            channels=2,
            master_gain_db=0.0,
            render=RenderSettings(),
        ),
        tracks=(),
    )


def create_from_template(
    template_id: str,
    *,
    title: str | None = None,
    now: str | None = None,
) -> Production:
    """Create a new production from one built-in template with empty tracks."""
    spec = get_template(template_id)
    created, updated = _timestamps(now)
    tracks = tuple(
        Track(
            track_id=new_id("trk"),
            name=track.name,
            role=track.role,
            gain_db=track.gain_db,
            pan=track.pan,
            mute=False,
            solo=False,
            default_direction=track.default_direction,
            clips=(),
        )
        for track in spec.tracks
    )
    return Production(
        production_version=PRODUCTION_VERSION,
        production_id=new_id("prod"),
        title=title if title is not None else spec.default_title,
        template_id=spec.template_id,
        created_at=created,
        updated_at=updated,
        settings=ProjectSettings(
            duration_frames=spec.duration_frames,
            sample_rate=CANONICAL_SAMPLE_RATE,
            channels=2,
            master_gain_db=0.0,
            render=RenderSettings(),
        ),
        tracks=tracks,
    )


__all__ = [
    "DEFAULT_DURATION_FRAMES",
    "ROLE_DEFAULT_GAIN_DB",
    "TemplateTrackSpec",
    "TemplateSpec",
    "TEMPLATES",
    "list_templates",
    "get_template",
    "create_blank_production",
    "create_from_template",
]
