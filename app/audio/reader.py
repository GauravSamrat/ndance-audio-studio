"""Bounded audio source reader for WAV files."""

import wave
from pathlib import Path
from typing import Optional

class AudioSourceReader:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._handle = wave.open(str(self.path), "rb")
        
        self.sample_rate = self._handle.getframerate()
        self.channels = self._handle.getnchannels()
        self.frames = self._handle.getnframes()
        self.sampwidth = self._handle.getsampwidth()

    @property
    def sample_width(self) -> int:
        return self.sampwidth

    def read_block(self, n_frames: int) -> bytes:
        """Read up to n_frames from the current position."""
        return self._handle.readframes(n_frames)

    def seek(self, frame_index: int) -> None:
        """Seek to a specific frame index."""
        if frame_index < 0 or frame_index > self.frames:
            raise ValueError(f"Frame index {frame_index} out of range [0, {self.frames}]")
        self._handle.setpos(frame_index)

    def close(self):
        """Close the file handle."""
        if self._handle:
            self._handle.close()
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
