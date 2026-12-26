"""File, hashing, ID and timestamp helpers used across V4 foundation modules."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def new_id(prefix: str) -> str:
    """Return a new opaque, filesystem-safe identifier such as ``ast_<32 hex>``."""
    return f"{prefix}_{uuid.uuid4().hex}"


def utc_now_iso() -> str:
    """Current UTC time in the canonical manifest timestamp form."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def normalize_timestamp(
    value: Any, label: str = "timestamp", *, error: type[Exception] = ValueError
) -> str:
    """Validate an ISO-8601 timestamp with timezone and normalize it to UTC ``Z``."""
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise error(f"{label} must be an ISO-8601 timestamp string with a timezone.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise error(f"{label} is not a valid ISO-8601 timestamp: {value!r}.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise error(f"{label} must include a timezone (for example 'Z' or '+05:30').")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_file(path: Path | str) -> str:
    """Return the lowercase SHA-256 hex digest of a file, read in bounded chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_bytes(path: Path | str, data: bytes) -> Path:
    """Atomically write bytes via a temporary file in the destination directory."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, destination)
        temp_name = ""
    finally:
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
    return destination


def json_loads_strict(
    text: str, *, error: type[Exception], label: str
) -> Any:
    """Parse JSON while rejecting NaN/Infinity and non-string/bytes input."""

    def _reject_constant(value: str) -> Any:
        raise error(f"{label} contains the non-standard JSON constant {value!r}.")

    try:
        return json.loads(text, parse_constant=_reject_constant)
    except error:
        raise
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise error(f"Invalid JSON in {label}: {exc}") from exc


def decode_utf8_text(raw: bytes, *, error: type[Exception], label: str) -> str:
    """Decode strict UTF-8 and reject a leading byte-order mark."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise error(f"{label} is not valid UTF-8: {exc}") from exc
    if text.startswith("\ufeff"):
        raise error(f"{label} must not start with a UTF-8 byte-order mark.")
    return text


def json_text(data: Any) -> str:
    """Serialize JSON deterministically with a trailing newline."""
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def write_json_atomic(path: Path | str, data: Any) -> Path:
    """Atomically write deterministic UTF-8 JSON."""
    return atomic_write_bytes(path, json_text(data).encode("utf-8"))
