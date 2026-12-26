from .reader import AudioSourceReader
from .pcm import decode_pcm

def read_decoded_block(reader: AudioSourceReader, n_frames: int) -> list[float]:
    raw_data = reader.read_block(n_frames)
    return decode_pcm(raw_data, reader.sample_width)
