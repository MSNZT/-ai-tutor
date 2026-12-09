"""Bounded CPU time-scale modification for complete TTS chunks.

WSOLA-style overlap/add changes duration without resampling the waveform.
It is not a substitute for authentic fast speech (connected-speech changes).
"""
import math
import numpy as np

MIN_RATE, MAX_RATE = 0.8, 1.3


def speech_rate(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not MIN_RATE <= value <= MAX_RATE:
        raise ValueError('Скорость речи должна быть от 0,8 до 1,3.')
    return float(value)


def stretch(audio, sample_rate, speed=1.0):
    speed = speech_rate(speed)
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if speed == 1.0 or not len(audio):
        return audio
    if not np.all(np.isfinite(audio)):
        raise ValueError('Non-finite audio')
    # 40 ms windows, 50% overlap, search +/- 10 ms. At most one
    # generated chunk and its output are held, not a whole lesson.
    hop = max(1, round(sample_rate * .02))
    window = 2 * hop
    search = max(1, round(sample_rate * .01))
    if len(audio) < window or hop < 4:
        return audio  # tiny boundary fragments: do not distort pitch
    from scipy.signal import correlate
    target = max(1, round(len(audio) / speed))
    out = np.zeros(target + window, dtype=np.float32)
    out[:window] = audio[:window]
    ramp = np.linspace(0, 1, hop, dtype=np.float32)
    # The nominal position is anchored to output time, not the last match;
    # otherwise small alignment errors can accumulate across a sentence.
    last = 0
    for pos in range(hop, target, hop):
        nominal = min(round(pos * speed), len(audio) - window)
        lo = max(last, nominal - search, 0)
        hi = min(len(audio) - window, max(lo, nominal + search))
        region = audio[lo:hi + hop]
        ref = out[pos:pos + hop]
        if np.dot(ref, ref) < 1e-10:
            index = min(max(nominal, lo), hi)
        else:
            scores = correlate(region, ref, mode='valid', method='auto')
            energy = np.concatenate(([0.0], np.cumsum(region.astype(np.float64)**2)))
            scores = scores / np.sqrt(np.maximum(energy[hop:] - energy[:-hop], 1e-12))
            index = lo + int(np.argmax(scores))
        frame = audio[index:index + window]
        out[pos:pos + hop] = ref * (1 - ramp) + frame[:hop] * ramp
        out[pos + hop:pos + window] = frame[hop:]
        last = index
    return out[:target]
