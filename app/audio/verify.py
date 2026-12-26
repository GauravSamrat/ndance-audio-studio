"""Verify that an audio file still matches its manifest record."""

from __future__ import annotations

from pathlib import Path

from ..core.errors import (
    AssetVerificationError,
    ChecksumMismatchError,
    ManifestError,
)
from ..core.utils import sha256_file
from ..project.manifest import AudioAsset
from .probe import AudioInfo, probe_audio

DURATION_TOLERANCE_SECONDS = 0.05


def verify_audio_asset(
    asset: AudioAsset,
    path: Path | str,
    *,
    duration_tolerance: float = DURATION_TOLERANCE_SECONDS,
) -> AudioInfo:
    """Probe ``path`` and compare checksum and audio facts with ``asset``.

    Raises ``ChecksumMismatchError`` for content changes and
    ``AssetVerificationError`` for metadata changes. Missing or unreadable
    files raise ``UnsupportedAudioError`` (an ``AudioImportError``).
    """
    if not isinstance(asset, AudioAsset):
        raise ManifestError("verify_audio_asset expects an AudioAsset.")
    if not asset.has_audio_file or asset.checksum is None:
        raise ManifestError(
            f"Asset '{asset.asset_id}' has no audio file/checksum to verify "
            f"(status: {asset.generation_status})."
        )
    audio_path = Path(path)
    info = probe_audio(audio_path)
    actual_digest = sha256_file(audio_path)
    if actual_digest != asset.checksum.value:
        raise ChecksumMismatchError(
            f"Checksum mismatch for '{audio_path.name}': manifest expects "
            f"{asset.checksum.value}, file is {actual_digest}."
        )
    if info.sample_rate != asset.sample_rate:
        raise AssetVerificationError(
            f"Sample rate mismatch for '{audio_path.name}': manifest says "
            f"{asset.sample_rate}, file is {info.sample_rate}."
        )
    if info.channels != asset.channels:
        raise AssetVerificationError(
            f"Channel count mismatch for '{audio_path.name}': manifest says "
            f"{asset.channels}, file is {info.channels}."
        )
    if (
        asset.duration_seconds is None
        or abs(info.duration_seconds - asset.duration_seconds) > duration_tolerance
    ):
        raise AssetVerificationError(
            f"Duration mismatch for '{audio_path.name}': manifest says "
            f"{asset.duration_seconds}s, file is {info.duration_seconds:.6f}s."
        )
    return info


__all__ = ["DURATION_TOLERANCE_SECONDS", "verify_audio_asset"]
