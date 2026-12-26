"""ZIP member-name safety checks shared by job packs and result packs."""

from __future__ import annotations

from .errors import ImportArchiveError


def validate_archive_member_name(name: str, *, error: type[Exception] = ImportArchiveError) -> str:
    """Reject absolute paths, traversal segments, backslashes and drive/colon names.

    Directory entries (names ending in ``/``) are intentionally rejected: V4
    job packs list every file explicitly and result packs are root-level only.
    """
    if not isinstance(name, str) or not name:
        raise error("Archive member name is empty.")
    if "\\" in name or ":" in name or "\x00" in name:
        raise error(f"Unsafe archive member name: {name!r}.")
    if name.startswith("/") or name.endswith("/"):
        raise error(f"Archive member must be a relative file path: {name!r}.")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise error(f"Archive member contains an unsafe path segment: {name!r}.")
    if any(ord(ch) < 32 for ch in name):
        raise error(f"Archive member contains a control character: {name!r}.")
    return name


def validate_root_member_name(name: str) -> str:
    """Result-pack audio members must be plain root-level filenames."""
    checked = validate_archive_member_name(name)
    if "/" in checked:
        raise ImportArchiveError(
            f"Result pack members must be at the archive root, got: {name!r}."
        )
    return checked
