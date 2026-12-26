import pytest
import wave
import struct
from app.audio.reader import AudioSourceReader
from app.audio.processor import read_decoded_block

@pytest.fixture
def stereo_wav_file(tmp_path):
    path = tmp_path / "stereo_test.wav"
    n_frames = 10
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.setnframes(n_frames)
        # Create silent frames (all zeros)
        data = struct.pack("<h", 0) * (n_frames * 2)
        f.writeframes(data)
    return path

def test_read_decoded_block_stereo(stereo_wav_file):
    with AudioSourceReader(stereo_wav_file) as reader:
        # Read 5 frames (should be 5 * 2 = 10 samples)
        samples = read_decoded_block(reader, 5)
        assert len(samples) == 10
        assert all(s == 0.0 for s in samples)

def test_read_decoded_block_eof(stereo_wav_file):
    with AudioSourceReader(stereo_wav_file) as reader:
        # Read 10 frames (10 * 2 = 20 samples)
        samples = read_decoded_block(reader, 10)
        assert len(samples) == 20
        
        # Read again (eof)
        samples_eof = read_decoded_block(reader, 10)
        assert len(samples_eof) == 0
