"""Strict production.json load/save with deterministic serialization and fingerprints."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..core.utils import (
    atomic_write_bytes,
    decode_utf8_text,
    json_text,
    normalize_timestamp,
    utc_now_iso,
)
from .errors import ProductionError
from .model import Production

PRODUCTION_FILENAME = "production.json"
MAX_PRODUCTION_BYTES = 5 * 1024 * 1024

__all__ = [
    "PRODUCTION_FILENAME",
    "MAX_PRODUCTION_BYTES",
    "production_to_json",
    "production_to_bytes",
    "fingerprint_bytes",
    "fingerprint_file",
    "touch_production",
    "load_production",
    "load_production_with_fingerprint",
    "save_production",
]


def production_to_json(production: Production) -> str:
    if not isinstance(production, Production):
        raise ProductionError("Expected a Production value.")
    return json_text(production.to_dict())


def production_to_bytes(production: Production) -> bytes:
    return production_to_json(production).encode("utf-8")


def fingerprint_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint_file(path: Path | str) -> str:
    target = Path(path)
    try:
        return fingerprint_bytes(target.read_bytes())
    except OSError as exc:
        raise ProductionError(f"Cannot read production file '{target}': {exc}") from exc


def touch_production(production: Production, *, now: str | None = None) -> Production:
    """Return a copy whose updated_at is refreshed (never earlier than before)."""
    if not isinstance(production, Production):
        raise ProductionError("Expected a Production value.")
    candidate = (
        utc_now_iso()
        if now is None
        else normalize_timestamp(now, "now", error=ProductionError)
    )
    updated = max(production.updated_at, production.created_at, candidate)
    return replace(production, updated_at=updated)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ProductionError(f"production.json contains duplicate key {key!r}.")
        result[key] = value
    return result


def _reject_constant(value: str) -> Any:
    raise ProductionError(
        f"production.json contains the non-standard JSON constant {value!r}."
    )


def _parse_production_json(text: str) -> dict[str, Any]:
    try:
        document = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except ProductionError:
        raise
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise ProductionError(f"Invalid JSON in production.json: {exc}") from exc
    if not isinstance(document, dict):
        raise ProductionError("production.json root must be an object.")
    return document


def load_production_with_fingerprint(path: Path | str) -> tuple[Production, str]:
    """Load and validate production.json without modifying it.

    Returns ``(production, sha256_of_exact_file_bytes)``.
    """
    target = Path(path)
    if not target.exists():
        raise ProductionError(f"Production file does not exist: '{target}'.")
    if not target.is_file():
        raise ProductionError(f"Production path is not a regular file: '{target}'.")
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise ProductionError(f"Cannot read production file '{target}': {exc}") from exc
    if size > MAX_PRODUCTION_BYTES:
        raise ProductionError(
            f"production.json is {size} bytes; maximum supported size is {MAX_PRODUCTION_BYTES} bytes."
        )
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise ProductionError(f"Cannot read production file '{target}': {exc}") from exc
    if len(raw) > MAX_PRODUCTION_BYTES:
        raise ProductionError(
            f"production.json exceeds the maximum supported size of {MAX_PRODUCTION_BYTES} bytes."
        )
    text = decode_utf8_text(raw, error=ProductionError, label="production.json")
    production = Production.from_dict(_parse_production_json(text))
    return production, fingerprint_bytes(raw)


def load_production(path: Path | str) -> Production:
    production, _ = load_production_with_fingerprint(path)
    return production


def save_production(
    path: Path | str,
    production: Production,
    *,
    now: str | None = None,
) -> Production:
    """Serialize, touch updated_at and atomically replace ``path``.

    Returns the saved Production (with refreshed timestamp). On failure the
    previous destination is untouched.
    """
    destination = Path(path)
    if destination.exists() and destination.is_dir():
        raise ProductionError(f"Production destination is a directory: '{destination}'.")
    saved = touch_production(production, now=now)
    data = production_to_bytes(saved)
    if len(data) > MAX_PRODUCTION_BYTES:
        raise ProductionError(
            f"production.json would be {len(data)} bytes; maximum supported size is {MAX_PRODUCTION_BYTES} bytes."
        )
    try:
        atomic_write_bytes(destination, data)
    except OSError as exc:
        raise ProductionError(f"Cannot save production file '{destination}': {exc}") from exc
    return saved
