import math

def mix_blocks(blocks: list[list[float]]) -> list[float]:
    """
    Mix multiple audio blocks by summing corresponding samples.
    
    Args:
        blocks: A list of lists, where each inner list is a sequence of float samples.
        
    Returns:
        A list of summed float samples.
        
    Raises:
        ValueError: If blocks have incompatible lengths.
    """
    if not blocks:
        return []
    
    length = len(blocks[0])
    for block in blocks:
        if len(block) != length:
            raise ValueError(f"Incompatible block length: expected {length}, got {len(block)}")
            
    result = [0.0] * length
    for block in blocks:
        for i, sample in enumerate(block):
            result[i] += sample
            
    return result

def apply_gain(samples: list[float], gain: float) -> list[float]:
    """
    Apply linear gain to a list of audio samples.

    Args:
        samples: A list of float samples.
        gain: The linear gain value to apply.

    Returns:
        A list of gain-adjusted float samples.
    """
    return [sample * gain for sample in samples]

def apply_pan(samples: list[float], pan: float) -> list[float]:
    """
    Apply equal-power stereo panning to interleaved stereo samples.

    Args:
        samples: Interleaved stereo samples (L, R, L, R, ...).
        pan: Pan value from -1.0 (left) to 1.0 (right).

    Returns:
        Pan-adjusted interleaved stereo samples.

    Raises:
        ValueError: If pan is outside [-1.0, 1.0] or samples length is odd.
    """
    if not -1.0 <= pan <= 1.0:
        raise ValueError("Pan must be between -1.0 and 1.0")
    if len(samples) % 2 != 0:
        raise ValueError("Samples must be interleaved stereo (even length)")

    # Normalize pan to [0, 1] for calculation
    # 0 = Left, 1 = Right
    pos = (pan + 1.0) / 2.0
    
    # Calculate gains
    left_gain = math.cos(pos * math.pi / 2.0)
    right_gain = math.sin(pos * math.pi / 2.0)
    
    output = []
    for i in range(0, len(samples), 2):
        l_in = samples[i]
        r_in = samples[i + 1]
        output.append(l_in * left_gain)
        output.append(r_in * right_gain)
        
    return output

