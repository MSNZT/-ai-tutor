"""Blocking PortAudio writer in a bounded worker queue; no GPU in the audio thread."""
from queue import Queue, Full, Empty
from threading import Event, Thread
from time import perf_counter
from .interruption import interrupted,check
from .processing import pcm16, save_wav
import numpy as np


class AudioPlayer:
    def __init__(self, enabled=True, save_path=None):
        self.enabled, self.save_path = enabled, save_path
        self.queue = Queue(maxsize=3)
        self.cancel = Event()
        self.worker = None
        self.error = None
        self.rate = None
        self.first_write_at = None
        self.underflows = 0
        self.queue_wait = 0.0
        self.frames = 0
        self.saved = []

    @property
    def duration(self):
        return self.frames / self.rate if self.rate else 0.0

    def _run(self):
        try:
            import sounddevice as sd
            with sd.OutputStream(samplerate=self.rate, channels=1, dtype='int16',
                                 blocksize=2048, latency='high') as stream:
                while not self.cancel.is_set() and not interrupted():
                    start = perf_counter()
                    try:
                        data = self.queue.get(timeout=0.1)
                    except Empty:
                        if self.first_write_at is not None:
                            self.queue_wait += perf_counter() - start
                        continue
                    if data is None:
                        break
                    if self.first_write_at is not None:
                        self.queue_wait += perf_counter() - start
                    for i in range(0, len(data), 2048):
                        if self.cancel.is_set() or interrupted():
                            break
                        if self.first_write_at is None:
                            self.first_write_at = perf_counter()
                        self.underflows += int(stream.write(data[i:i+2048].reshape(-1, 1)))
                if self.cancel.is_set() or interrupted():
                    stream.abort()
        except Exception as exc:
            self.error = exc

    def _put(self, item):
        while True:
            check()
            if self.error is not None:
                raise RuntimeError('Audio playback failed') from self.error
            if self.cancel.is_set() or (self.worker is not None and not self.worker.is_alive()):
                raise RuntimeError('Audio worker stopped')
            try:
                self.queue.put(item, timeout=0.1)
                return
            except Full:
                pass

    def push(self, audio, rate):
        check()
        data = pcm16(audio)
        if not len(data):
            return
        if self.rate is not None and self.rate != rate:
            raise ValueError('Inconsistent sample rates')
        self.rate = rate
        self.frames += len(data)
        if self.save_path:
            self.saved.append(data)
        if self.enabled:
            if self.worker is None:
                self.worker = Thread(target=self._run, daemon=True, name='audio-output')
                self.worker.start()
            self._put(data)

    def finish(self):
        if self.save_path and self.saved:
            save_wav(self.save_path, np.concatenate(self.saved), self.rate)
        if self.worker:
            self._put(None)
            deadline=perf_counter()+self.duration+10
            while self.worker.is_alive() and perf_counter()<deadline:
                check()
                self.worker.join(timeout=.1)
            check()
            if self.worker.is_alive():
                raise RuntimeError('Audio playback timed out')
            if self.error:
                raise RuntimeError('Audio playback failed') from self.error

    def close(self):
        self.cancel.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=3)
