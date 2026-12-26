"""Small explicit validation helpers.

Each helper accepts an ``error`` exception type so callers can raise the
domain-specific error (``ManifestError``, ``JobPackError``, ...) without a
validation framework or extra dependency.
"""

from __future__ import annotations

import math
import re
from typing import Any

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")
_FORBIDDEN_FILENAME_CHARS = set('<>:"/\\|?*')
_RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def _fail(error: type[Exception], message: str) -> None:
    raise error(message)


def require_nonempty_str(
    value: Any, label: str, *, error: type[Exception] = ValueError
) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(error, f"{label} must be a non-empty string.")
    if value != value.strip():
        _fail(error, f"{label} must not have leading or trailing whitespace.")
    return value


def optional_nonempty_str(
    value: Any, label: str, *, error: type[Exception] = ValueError
) -> str | None:
    if value is None:
        return None
    return require_nonempty_str(value, label, error=error)


def require_bool(value: Any, label: str, *, error: type[Exception] = ValueError) -> bool:
    if not isinstance(value, bool):
        _fail(error, f"{label} must be true or false.")
    return value


def optional_bool(
    value: Any, label: str, *, error: type[Exception] = ValueError
) -> bool | None:
    if value is None:
        return None
    return require_bool(value, label, error=error)


def require_int(
    value: Any,
    label: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    error: type[Exception] = ValueError,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(error, f"{label} must be an integer.")
    if minimum is not None and value < minimum:
        _fail(error, f"{label} must be at least {minimum}.")
    if maximum is not None and value > maximum:
        _fail(error, f"{label} must be at most {maximum}.")
    return value


def optional_int(
    value: Any,
    label: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    error: type[Exception] = ValueError,
) -> int | None:
    if value is None:
        return None
    return require_int(value, label, minimum=minimum, maximum=maximum, error=error)


def require_number(
    value: Any,
    label: str,
    *,
    exclusive_min: float | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    error: type[Exception] = ValueError,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(error, f"{label} must be a number.")
    number = float(value)
    if not math.isfinite(number):
        _fail(error, f"{label} must be finite.")
    if exclusive_min is not None and number <= exclusive_min:
        _fail(error, f"{label} must be greater than {exclusive_min:g}.")
    if minimum is not None and number < minimum:
        _fail(error, f"{label} must be at least {minimum:g}.")
    if maximum is not None and number > maximum:
        _fail(error, f"{label} must be at most {maximum:g}.")
    return number


def require_id(value: Any, label: str, *, error: type[Exception] = ValueError) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        _fail(
            error,
            f"{label} must match [A-Za-z0-9][A-Za-z0-9_-]{{2,63}} "
            "(3-64 letters, digits, underscores or hyphens; no path separators).",
        )
    return value


def require_safe_filename(
    value: Any, label: str, *, error: type[Exception] = ValueError
) -> str:
    """Require a portable leaf filename (no directory, drive or traversal parts)."""
    reserved = (
        isinstance(value, str)
        and value.split(".", 1)[0].rstrip(" ").upper() in _RESERVED_WINDOWS_NAMES
    )
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or value in {".", ".."}
        or len(value) > 200
        or value.endswith((".", " "))
        or reserved
        or any(ch in _FORBIDDEN_FILENAME_CHARS or ord(ch) < 32 for ch in value)
    ):
        _fail(
            error,
            f"{label} must be a single portable filename without directories, "
            "control characters, reserved Windows device names or "
            "Windows-forbidden characters.",
        )
    return value
