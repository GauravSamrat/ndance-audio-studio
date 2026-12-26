"""Probe audio metadata without decoding samples.

WAV is read with the standard-library ``wave`` module (PCM only). Float or
extensible WAV plus FLAC, OGG and MP3 use the optional ``soundfile`` package
when it is installed. V4 never installs packages at runtime.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

from ..core.constants import ALLOWED_AUDIO_EXTENSIONS, MAX_CHANNELS
from ..core.errors import UnsupportedAudioError

_EXPECTED_FORMATS: dict[str, frozenset[str]] = {
    ".wav": frozenset({"WAV", "WAVEX"}),
    ".flac": frozenset({"FLAC"}),
    ".ogg": frozenset({"OGG"}),
    ".mp3": frozenset({"MP3"}),
}


@dataclass(frozen=True)
class AudioInfo:
    sample_rate: int
    channels: int
    frames: int
    duration_seconds: float
    format: str


def allowed_audio_extension(path: Path | str) -> str:
    """Return the lowercase extension or raise for non-audio extensions."""
    extension = Path(path).suffix.lower()
    if extension not in ALLOWED_AUDIO_EXTENSIONS:
        raise UnsupportedAudioError(
            f"Unsupported audio file type {extension or '(no extension)'!r}; "
            f"supported extensions are {', '.join(ALLOWED_AUDIO_EXTENSIONS)}."
        )
    return extension


def _validate_info(sample_rate: int, channels: int, frames: int, fmt: str, path: Path) -> AudioInfo:
    if sample_rate <= 0:
        raise UnsupportedAudioError(f"Audio has an invalid sample rate in '{path.name}'.")
    if channels <= 0 or channels > MAX_CHANNELS:
        raise UnsupportedAudioError(
            f"Only mono or stereo audio is supported, got {channels} channel(s) "
            f"in '{path.name}'."
        )
    if frames <= 0:
        raise UnsupportedAudioError(f"Audio file '{path.name}' contains no sample frames.")
    return AudioInfo(
        sample_rate=int(sample_rate),
        channels=int(channels),
        frames=int(frames),
        duration_seconds=frames / sample_rate,
        format=fmt,
    )


def _probe_with_wave(path: Path) -> AudioInfo:
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            sample_rate = handle.getframerate()
            frames = handle.getnframes()
            compression = handle.getcomptype()
    except (wave.Error, EOFError, OSError) as exc:
        raise UnsupportedAudioError(f"Not a readable PCM WAV file: '{path.name}': {exc}") from exc
    if compression != "NONE":
        raise UnsupportedAudioError(
            f"Compressed WAV ({compression}) is not supported by the standard reader."
        )
    return _validate_info(sample_rate, channels, frames, "WAV", path)


def _probe_with_soundfile(path: Path, extension: str) -> AudioInfo:
    try:
        import soundfile as sf  # optional dependency; imported lazily
    except (ImportError, OSError) as exc:
        raise UnsupportedAudioError(
            f"Reading {extension} files requires the optional 'soundfile' package; "
            f"WAV files work without it. ({exc})"
        ) from exc
    try:
        info = sf.info(str(path))
    except Exception as exc:  # libsndfile errors surface through several exception types
        raise UnsupportedAudioError(f"Could not read audio file '{path.name}': {exc}") from exc
    fmt = str(info.format).upper()
    expected = _EXPECTED_FORMATS.get(extension, frozenset())
    if fmt not in expected:
        raise UnsupportedAudioError(
            f"File '{path.name}' has extension {extension} but contains {fmt or 'unknown'} data."
        )
    return _validate_info(info.samplerate, info.channels, info.frames, fmt, path)


def probe_audio(path: Path | str) -> AudioInfo:
    """Return validated metadata for a supported audio file.

    The extension is checked first; a text file renamed to ``.wav`` still
    fails because the container must actually parse.
    """
    audio_path = Path(path)
    extension = allowed_audio_extension(audio_path)
    if not audio_path.exists():
        raise UnsupportedAudioError(f"Audio file does not exist: '{audio_path}'.")
    if not audio_path.is_file():
        raise UnsupportedAudioError(f"Audio path is not a regular file: '{audio_path}'.")

    if extension == ".wav":
        try:
            return _probe_with_wave(audio_path)
        except UnsupportedAudioError as wave_error:
            # Float/extensible WAV needs libsndfile. If soundfile is not
            # installed, report the original standard-reader error.
            try:
                import soundfile  # noqa: F401
            except (ImportError, OSError):
                raise wave_error
            try:
                return _probe_with_soundfile(audio_path, extension)
            except UnsupportedAudioError:
                raise wave_error
    return _probe_with_soundfile(audio_path, extension)
