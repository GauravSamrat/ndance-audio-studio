import pytest
import struct
from app.audio.pcm import decode_pcm

def test_decode_pcm_16bit_signed():
    # Test silence
    data = struct.pack("<hh", 0, 0)
    samples = decode_pcm(data, 2)
    assert samples == [0.0, 0.0]
    
    # Test full scale
    data = struct.pack("<hh", -32768, 32767)
    samples = decode_pcm(data, 2)
    assert samples[0] == -1.0
    assert pytest.approx(samples[1], abs=0.0001) == 0.9999
    
    # Test mixed
    data = struct.pack("<h", 16384)
    samples = decode_pcm(data, 2)
    assert samples[0] == 0.5

def test_decode_pcm_unsupported_width():
    with pytest.raises(ValueError, match="Unsupported sample width"):
        decode_pcm(b"\x00\x00", 1)

def test_decode_pcm_malformed_length():
    with pytest.raises(ValueError, match="Malformed data"):
        decode_pcm(b"\x00\x00\x00", 2) # 3 bytes, expecting 2-byte aligned
