"""Bounded, path-safe ZIP reading helpers.

V4 never calls ``ZipFile.extractall`` on an untrusted archive. Callers first
inspect every member name and declared size, then read or stream only the
members they expect, with hard size limits and CRC checks.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from .archives import validate_archive_member_name

_ALLOWED_COMPRESSION = {
    zipfile.ZIP_STORED,
    zipfile.ZIP_DEFLATED,
    zipfile.ZIP_BZIP2,
    zipfile.ZIP_LZMA,
}


@dataclass(frozen=True)
class ZipMember:
    name: str
    info: zipfile.ZipInfo


def inspect_zip_archive(
    path: Path | str,
    *,
    error: type[Exception],
    max_entries: int,
    max_uncompressed_bytes: int,
    max_member_bytes: int | None = None,
) -> tuple[Path, tuple[ZipMember, ...]]:
    """Open a ZIP and validate its directory without reading member contents."""
    archive_path = Path(path)
    if not archive_path.is_file():
        raise error(f"Archive does not exist or is not a file: '{archive_path}'.")
    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError, EOFError, ValueError, NotImplementedError) as exc:
        raise error(f"Not a readable ZIP archive '{archive_path}': {exc}") from exc

    if not infos:
        raise error(f"Archive '{archive_path}' is empty.")
    if len(infos) > max_entries:
        raise error(
            f"Archive has {len(infos)} entries; the limit is {max_entries}."
        )

    members: list[ZipMember] = []
    seen: set[str] = set()
    total = 0
    for info in infos:
        name = info.filename
        if info.is_dir() or name.endswith("/"):
            raise error(f"Directory entries are not allowed in V4 archives: {name!r}.")
        validate_archive_member_name(name, error=error)
        if name in seen:
            raise error(f"Archive contains duplicate member name: {name!r}.")
        seen.add(name)
        if info.flag_bits & 0x1:
            raise error(f"Encrypted archive members are not supported: {name!r}.")
        if info.compress_type not in _ALLOWED_COMPRESSION:
            raise error(f"Unsupported compression method for member {name!r}.")
        if info.file_size < 0:
            raise error(f"Archive member has an invalid size: {name!r}.")
        if max_member_bytes is not None and info.file_size > max_member_bytes:
            raise error(
                f"Archive member {name!r} is too large "
                f"({info.file_size} bytes; limit {max_member_bytes})."
            )
        total += info.file_size
        if total > max_uncompressed_bytes:
            raise error(
                f"Archive expands beyond the {max_uncompressed_bytes}-byte limit."
            )
        members.append(ZipMember(name=name, info=info))
    return archive_path, tuple(members)


def _read_failure(error: type[Exception], name: str, exc: BaseException) -> Exception:
    if isinstance(exc, error):
        return exc
    return error(f"Could not read archive member {name!r}: {exc}")


def read_zip_member(
    zf: zipfile.ZipFile,
    member: ZipMember,
    *,
    max_bytes: int,
    error: type[Exception],
) -> bytes:
    """Read one member into memory, enforcing the expected and maximum size."""
    if member.info.file_size > max_bytes:
        raise error(
            f"Archive member {member.name!r} is too large "
            f"({member.info.file_size} bytes; limit {max_bytes})."
        )
    try:
        with zf.open(member.info, "r") as handle:
            data = handle.read(max_bytes + 1)
    except Exception as exc:  # zipfile surfaces CRC/zlib errors as several types
        raise _read_failure(error, member.name, exc) from exc
    if len(data) > max_bytes:
        raise error(f"Archive member {member.name!r} exceeds the {max_bytes}-byte limit.")
    if len(data) != member.info.file_size:
        raise error(
            f"Archive member {member.name!r} has an inconsistent size "
            f"(header {member.info.file_size}, read {len(data)})."
        )
    return data


def copy_zip_member_to_file(
    zf: zipfile.ZipFile,
    member: ZipMember,
    destination: Path,
    *,
    max_bytes: int,
    error: type[Exception],
    chunk_size: int = 1024 * 1024,
) -> None:
    """Stream a member to disk, enforcing size limits and ZIP CRC checks."""
    if member.info.file_size > max_bytes:
        raise error(
            f"Archive member {member.name!r} is too large "
            f"({member.info.file_size} bytes; limit {max_bytes})."
        )
    written = 0
    try:
        with zf.open(member.info, "r") as source, destination.open("wb") as target:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise error(
                        f"Archive member {member.name!r} exceeds the {max_bytes}-byte limit."
                    )
                target.write(chunk)
        if written != member.info.file_size:
            raise error(
                f"Archive member {member.name!r} has an inconsistent size "
                f"(header {member.info.file_size}, read {written})."
            )
    except Exception as exc:
        try:
            destination.unlink()
        except OSError:
            pass
        raise _read_failure(error, member.name, exc) from exc


def write_zip_atomic(
    archive_path: Path | str,
    entries: list[tuple[str, bytes | Path]],
) -> Path:
    """Atomically write a deterministic ZIP archive.

    ``entries`` is an ordered list of ``(archive_name, data_or_path)``. The
    caller is responsible for validating names and contents first. All entries
    get a fixed timestamp and permissions so identical inputs produce
    byte-identical archives on the same Python/zlib version.
    """
    # Write through a temporary file next to the destination, then replace.
    import os
    import tempfile

    destination = Path(archive_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(fd)
    try:
        with zipfile.ZipFile(temp_name, "w") as zf:
            for name, source in entries:
                info = zipfile.ZipInfo(filename=name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o644 << 16
                is_text = name.endswith((".json", ".txt"))
                info.compress_type = (
                    zipfile.ZIP_DEFLATED if is_text else zipfile.ZIP_STORED
                )
                if isinstance(source, (bytes, bytearray)):
                    zf.writestr(info, bytes(source))
                else:
                    with Path(source).open("rb") as handle, zf.open(
                        info, "w", force_zip64=Path(source).stat().st_size > 0x7FFFFFFF
                    ) as target:
                        while True:
                            chunk = handle.read(1024 * 1024)
                            if not chunk:
                                break
                            target.write(chunk)
        with open(temp_name, "rb+") as handle:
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


__all__ = [
    "ZipMember",
    "inspect_zip_archive",
    "read_zip_member",
    "copy_zip_member_to_file",
    "write_zip_atomic",
]
