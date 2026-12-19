"""Refresh PortAudio only between streams in the serialized desktop worker."""
from threading import enumerate as threads

def refresh_devices():
    # A previous worker may have failed to close. Never terminate PortAudio
    # underneath a still-running stream (including one from a prior visit).
    if any(t.name=='audio-output' and t.is_alive() for t in threads()):
        raise RuntimeError('Audio worker still running; restart the application')
    import sounddevice as sd
    sd._terminate()
    sd._initialize()
    sd.default.device=None
