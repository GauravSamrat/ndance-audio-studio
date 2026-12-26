"""Tagged Creative Direction blocks — saved creative instructions only.

Nothing in this module feeds audio mixing, preview or rendering. Direction
values are plain validated data serialized into production.json.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from ..core.validation import (
    require_bool,
    require_int,
    require_nonempty_str,
    require_number,
)
from .errors import ProductionError

__all__ = [
    "DIRECTION_KINDS",
    "DIRECTION_FIELD_SPECS",
    "DirectionFieldSpec",
    "MusicDirection",
    "NarrationDirection",
    "AmbientDirection",
    "SFXDirection",
    "GenericDirection",
    "direction_kind_for_role",
    "direction_from_dict",
    "new_direction",
]


@dataclass(frozen=True)
class DirectionFieldSpec:
    """UI-agnostic metadata describing one direction field."""

    name: str
    value_type: str  # text | int | number | tags | choice | bool
    nullable: bool = True
    min_value: float | None = None
    max_value: float | None = None
    max_length: int | None = None
    choices: tuple[str, ...] = ()
    max_items: int | None = None
    tag_max_length: int | None = None


DIRECTION_FIELD_SPECS: dict[str, tuple[DirectionFieldSpec, ...]] = {
    "music": (
        DirectionFieldSpec("mood", "text", max_length=300),
        DirectionFieldSpec("energy", "int", min_value=0, max_value=100),
        DirectionFieldSpec("tempo_bpm", "number", min_value=40, max_value=220),
        DirectionFieldSpec(
            "instrumentation", "tags", nullable=False, max_items=32, tag_max_length=100
        ),
        DirectionFieldSpec(
            "vocals", "choice", choices=("none", "lead", "choir", "texture")
        ),
        DirectionFieldSpec("notes", "text", max_length=2000),
    ),
    "narration": (
        DirectionFieldSpec("script", "text", max_length=10_000),
        DirectionFieldSpec("tone", "text", max_length=200),
        DirectionFieldSpec("language", "text", max_length=40),
        DirectionFieldSpec("voice_preference", "text", max_length=300),
        DirectionFieldSpec("pace", "number", min_value=0.5, max_value=2.0),
        DirectionFieldSpec("pronunciation_notes", "text", max_length=2000),
        DirectionFieldSpec("notes", "text", max_length=2000),
    ),
    "ambient": (
        DirectionFieldSpec("environment", "text", max_length=300),
        DirectionFieldSpec("time_of_day", "text", max_length=100),
        DirectionFieldSpec("weather", "text", max_length=200),
        DirectionFieldSpec("intensity", "int", min_value=0, max_value=100),
        DirectionFieldSpec(
            "elements", "tags", nullable=False, max_items=32, tag_max_length=100
        ),
        DirectionFieldSpec("seamless", "bool"),
        DirectionFieldSpec("notes", "text", max_length=2000),
    ),
    "sfx": (
        DirectionFieldSpec("description", "text", max_length=500),
        DirectionFieldSpec("intensity", "int", min_value=0, max_value=100),
        DirectionFieldSpec(
            "duration_hint_seconds", "number", min_value=0, max_value=600
        ),
        DirectionFieldSpec(
            "elements", "tags", nullable=False, max_items=32, tag_max_length=100
        ),
        DirectionFieldSpec("notes", "text", max_length=2000),
    ),
    "generic": (
        DirectionFieldSpec("notes", "text", max_length=2000),
    ),
}

DIRECTION_KINDS = tuple(DIRECTION_FIELD_SPECS)
_ROLE_TO_KIND = {
    "music": "music",
    "narration": "narration",
    "ambient": "ambient",
    "sfx": "sfx",
    "stem": "generic",
    "other": "generic",
}


def direction_kind_for_role(role: str) -> str:
    """Return the direction kind required for an M1 asset/track role."""
    try:
        return _ROLE_TO_KIND[role]
    except KeyError as exc:
        raise ProductionError(f"Unknown role for Creative Direction: {role!r}.") from exc


def _validate_value(spec: DirectionFieldSpec, value: Any, label: str) -> Any:
    if value is None:
        if not spec.nullable:
            raise ProductionError(f"{label} must not be null.")
        return None
    if spec.value_type == "text":
        text = require_nonempty_str(value, label, error=ProductionError)
        if spec.max_length is not None and len(text) > spec.max_length:
            raise ProductionError(f"{label} must be at most {spec.max_length} characters.")
        return text
    if spec.value_type == "int":
        return require_int(
            value,
            label,
            minimum=int(spec.min_value) if spec.min_value is not None else None,
            maximum=int(spec.max_value) if spec.max_value is not None else None,
            error=ProductionError,
        )
    if spec.value_type == "number":
        return require_number(
            value,
            label,
            minimum=spec.min_value,
            maximum=spec.max_value,
            error=ProductionError,
        )
    if spec.value_type == "tags":
        if not isinstance(value, (list, tuple)):
            raise ProductionError(f"{label} must be an array of strings.")
        if spec.max_items is not None and len(value) > spec.max_items:
            raise ProductionError(f"{label} must contain at most {spec.max_items} items.")
        tags: list[str] = []
        seen: set[str] = set()
        for index, item in enumerate(value):
            tag = require_nonempty_str(item, f"{label}[{index}]", error=ProductionError)
            if spec.tag_max_length is not None and len(tag) > spec.tag_max_length:
                raise ProductionError(
                    f"{label}[{index}] must be at most {spec.tag_max_length} characters."
                )
            if tag in seen:
                raise ProductionError(f"{label} must not contain duplicate tag {tag!r}.")
            seen.add(tag)
            tags.append(tag)
        return tuple(tags)
    if spec.value_type == "choice":
        if not isinstance(value, str) or value not in spec.choices:
            raise ProductionError(f"{label} must be one of: {', '.join(spec.choices)}.")
        return value
    if spec.value_type == "bool":
        return require_bool(value, label, error=ProductionError)
    raise ProductionError(f"Unsupported direction field type {spec.value_type!r}.")


def _normalise_direction(instance: Any, kind: str) -> None:
    for spec in DIRECTION_FIELD_SPECS[kind]:
        value = getattr(instance, spec.name)
        validated = _validate_value(spec, value, f"direction.{spec.name}")
        object.__setattr__(instance, spec.name, validated)


def _direction_to_dict(kind: str, instance: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": kind}
    for spec in DIRECTION_FIELD_SPECS[kind]:
        value = getattr(instance, spec.name)
        result[spec.name] = list(value) if spec.value_type == "tags" else value
    return result


def _reject_unknown_and_missing(data: dict[str, Any], kind: str) -> None:
    expected = {"kind", *(spec.name for spec in DIRECTION_FIELD_SPECS[kind])}
    unknown = sorted(set(data) - expected)
    if unknown:
        raise ProductionError(f"{kind} direction has unknown field(s): {', '.join(unknown)}.")
    missing = sorted(expected - set(data))
    if missing:
        raise ProductionError(f"{kind} direction is missing required field(s): {', '.join(missing)}.")


@dataclass(frozen=True)
class MusicDirection:
    mood: str | None = None
    energy: int | None = None
    tempo_bpm: float | None = None
    instrumentation: tuple[str, ...] = field(default_factory=tuple)
    vocals: str | None = None
    notes: str | None = None

    kind: ClassVar[str] = "music"

    def __post_init__(self) -> None:
        _normalise_direction(self, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return _direction_to_dict(self.kind, self)


@dataclass(frozen=True)
class NarrationDirection:
    script: str | None = None
    tone: str | None = None
    language: str | None = None
    voice_preference: str | None = None
    pace: float | None = None
    pronunciation_notes: str | None = None
    notes: str | None = None

    kind: ClassVar[str] = "narration"

    def __post_init__(self) -> None:
        _normalise_direction(self, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return _direction_to_dict(self.kind, self)


@dataclass(frozen=True)
class AmbientDirection:
    environment: str | None = None
    time_of_day: str | None = None
    weather: str | None = None
    intensity: int | None = None
    elements: tuple[str, ...] = field(default_factory=tuple)
    seamless: bool | None = None
    notes: str | None = None

    kind: ClassVar[str] = "ambient"

    def __post_init__(self) -> None:
        _normalise_direction(self, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return _direction_to_dict(self.kind, self)


@dataclass(frozen=True)
class SFXDirection:
    description: str | None = None
    intensity: int | None = None
    duration_hint_seconds: float | None = None
    elements: tuple[str, ...] = field(default_factory=tuple)
    notes: str | None = None

    kind: ClassVar[str] = "sfx"

    def __post_init__(self) -> None:
        _normalise_direction(self, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return _direction_to_dict(self.kind, self)


@dataclass(frozen=True)
class GenericDirection:
    notes: str | None = None

    kind: ClassVar[str] = "generic"

    def __post_init__(self) -> None:
        _normalise_direction(self, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return _direction_to_dict(self.kind, self)


DIRECTION_CLASSES: dict[str, type[Any]] = {
    "music": MusicDirection,
    "narration": NarrationDirection,
    "ambient": AmbientDirection,
    "sfx": SFXDirection,
    "generic": GenericDirection,
}


def new_direction(kind: str, **values: Any) -> Any:
    """Build a direction block, rejecting unknown or wrong-kind fields."""
    try:
        specs = DIRECTION_FIELD_SPECS[kind]
    except KeyError as exc:
        raise ProductionError(f"Unknown Creative Direction kind: {kind!r}.") from exc
    allowed = {spec.name for spec in specs}
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise ProductionError(f"{kind} direction has unknown field(s): {', '.join(unknown)}.")
    return DIRECTION_CLASSES[kind](**values)


def direction_from_dict(data: Any, *, expected_kind: str | None = None) -> Any:
    """Strictly parse one tagged direction block."""
    if not isinstance(data, dict):
        raise ProductionError("direction must be an object.")
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in DIRECTION_FIELD_SPECS:
        raise ProductionError(
            "direction.kind must be one of: " + ", ".join(DIRECTION_KINDS) + "."
        )
    if expected_kind is not None and kind != expected_kind:
        raise ProductionError(
            f"direction.kind must be '{expected_kind}' for this role, got '{kind}'."
        )
    _reject_unknown_and_missing(data, kind)
    values = {
        spec.name: _validate_value(spec, data[spec.name], f"direction.{spec.name}")
        for spec in DIRECTION_FIELD_SPECS[kind]
    }
    return DIRECTION_CLASSES[kind](**values)

