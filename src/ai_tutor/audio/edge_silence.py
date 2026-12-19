"""Conservative edge-only silence removal for synthesized audio.

Do not use a speech VAD here: quiet consonants may be actual speech.
Only remove nearly silent edge blocks, with extra guard time retained.
"""
from math import ceil, isfinite


def trim_block_bounds(peaks, block, size, rate):
    """Return sample bounds; no dependency on NumPy for the policy itself."""
    if not len(peaks) or size < 1 or rate <= 0:
        return 0, size
    peak = float(max(peaks))
    if not isfinite(peak) or peak < .01:
        return 0, size
    threshold = min(.0005, peak * .002)
    first = next((i for i,p in enumerate(peaks) if p > threshold), None)
    last = next((i for i in range(len(peaks)-1,-1,-1) if peaks[i] > threshold), None)
    if first is None or last is None:
        return 0, size
    # Keep at least 50 ms before and 80 ms after the first/last active
    # block. Bound removal even if the model returns a very long silence.
    start = min(max(0, first*block-ceil(.05*rate)), int(1.5*rate))
    end = max(min(size, (last+1)*block+ceil(.08*rate)), size-int(1.5*rate))
    return (start,end) if end>start else (0,size)


def trim_edges(audio, rate, *, enabled=True):
    import numpy as np
    audio = np.asarray(audio,dtype=np.float32).reshape(-1)
    if not len(audio) or not np.isfinite(audio).all():
        raise ValueError('Empty or non-finite synthesized audio')
    block = max(1,round(rate*.005))
    peaks = np.maximum.reduceat(np.abs(audio),np.arange(0,len(audio),block))
    start,end = trim_block_bounds(peaks,block,len(audio),rate)
    if not enabled:
        start,end = 0,len(audio)
    stats = {'generated_ms':round(len(audio)*1000/rate,1),
             'removed_leading_ms':round(start*1000/rate,1),
             'removed_trailing_ms':round((len(audio)-end)*1000/rate,1),
             'output_ms':round((end-start)*1000/rate,1)}
    return audio[start:end],stats
