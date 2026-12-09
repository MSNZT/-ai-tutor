import re
import wave
from math import gcd
from pathlib import Path
import numpy as np


def resample(audio, source, target=16000):
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if source == target:
        return audio
    from scipy.signal import resample_poly
    divisor = gcd(source, target)
    return resample_poly(audio, target // divisor, source // divisor).astype(np.float32)


def pcm16(audio):
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not np.all(np.isfinite(audio)):
        raise ValueError("Non-finite audio")
    return (np.clip(audio, -1, 1) * 32767).astype('<i2')


def save_wav(path, pcm, rate):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(np.asarray(pcm, dtype='<i2').tobytes())


def prepare_text(text):
    # Remove formatting, not arbitrary slash-delimited text (URLs, alternatives).
    # IPA remains visible and is not reliably pronounceable by TTS.
    text = re.sub(r'(?m)^\s{0,3}#{1,6}\s+', '', text)
    text = text.replace('**', '').replace('__', '').replace('`', '')
    return ' '.join(text.split())


def speech_language(text, target):
    ru = bool(re.search(r'[А-Яа-яЁё]', text))
    latin = bool(re.search(r'[A-Za-zÀ-ÖØ-öø-ÿ]', text))
    return 'auto' if ru and latin else 'ru' if ru else target if latin else 'auto'


class SpeechBuffer:
    """One segmentation pass: sentence boundaries, no splitting inside parentheses."""
    ABBR = re.compile(r'(?:\b(?:mr|mrs|ms|dr|prof|etc|vs|e\.g|i\.e)\.|\b[A-ZА-ЯЁ]\.)$', re.I)
    def __init__(self, first=24, subsequent=65, maximum=150):
        self.first, self.subsequent, self.maximum = first, subsequent, maximum
        self.buffer = ''
        self.emitted = False

    def feed(self, chunk):
        self.buffer += chunk
        result = []
        while True:
            cut = self._cut()
            if cut is None:
                break
            result.append(self.buffer[:cut].strip())
            self.buffer = self.buffer[cut:].lstrip()
            self.emitted = True
        return result

    def _cut(self):
        threshold = self.subsequent if self.emitted else self.first
        depth = 0
        fallback = None
        for i, char in enumerate(self.buffer):
            if char in '([':
                depth += 1
            elif char in ')]':
                depth = max(0, depth - 1)
            if depth or i + 1 >= len(self.buffer):
                continue
            if char.isspace() and i <= self.maximum:
                fallback = i
            if char in '.!?…' and self.buffer[i+1].isspace():
                prefix = self.buffer[:i+1].strip()
                if len(prefix) >= threshold and not self.ABBR.search(prefix):
                    # Wait for an attached parenthetical translation.
                    rest = self.buffer[i+1:].lstrip()
                    if rest and not rest.startswith('('):
                        return i+1
            if i >= self.maximum and fallback and fallback >= threshold:
                return fallback
        return None

    def flush(self):
        tail = self.buffer.strip()
        self.buffer = ''
        return [tail] if tail else []
