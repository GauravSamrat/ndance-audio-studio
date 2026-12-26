import pytest
import wave
import struct
from pathlib import Path
from app.audio.reader import AudioSourceReader

@pytest.fixture
def wav_file(tmp_path):
    path = tmp_path / "test.wav"
    n_frames = 100
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.setnframes(n_frames)
        # 100 frames of silent audio
        data = struct.pack("<h", 0) * n_frames
        f.writeframes(data)
    return path

def test_reader(wav_file):
    with AudioSourceReader(wav_file) as reader:
        assert reader.sample_rate == 44100
        assert reader.channels == 1
        assert reader.frames == 100
        assert reader.sample_width == 2
        
        # Read 10 frames
        data = reader.read_block(10)
        assert len(data) == 10 * 1 * 2 # 10 frames * 1 channel * 2 bytes/sample
        
        # Seek and read
        reader.seek(50)
        data = reader.read_block(10)
        assert len(data) == 10 * 1 * 2
        
        # Test EOF
        reader.seek(95)
        data = reader.read_block(10)
        # Should only get remaining 5 frames
        assert len(data) == 5 * 1 * 2
