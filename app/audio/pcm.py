import struct

def decode_pcm(data: bytes, sample_width: int) -> list[float]:
    """
    Decodes raw PCM bytes into a list of normalized floating-point values [-1.0, 1.0].
    Only supports signed 16-bit PCM (sample_width=2).
    """
    if sample_width != 2:
        raise ValueError(f"Unsupported sample width: {sample_width}. Only 16-bit (2 bytes) supported.")
    
    if len(data) % sample_width != 0:
        raise ValueError(f"Malformed data: byte length {len(data)} is not a multiple of sample width {sample_width}.")
    
    # 16-bit signed PCM uses little-endian (<h)
    num_samples = len(data) // sample_width
    fmt = f"<{num_samples}h"
    
    try:
        samples = struct.unpack(fmt, data)
    except struct.error as e:
        raise ValueError(f"Failed to unpack PCM data: {e}")
        
    # Normalize: -32768 to 32767 mapping to -1.0 to 1.0
    # Note: -32768 / 32768 = -1.0. 32767 / 32768 = 0.999969
    return [s / 32768.0 for s in samples]
