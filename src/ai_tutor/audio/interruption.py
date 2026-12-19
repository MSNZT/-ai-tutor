"""Cooperative desktop cancellation; the signal handler never touches DB or I/O.

The serialized worker owns the active operation. A signal merely requests
audio cancellation. Swift sends the actual pause/save command after the
worker returns a state. No exception is injected into model or DB code.
"""
_active=False
_requested=False

class AudioInterrupted(RuntimeError):
    pass

def begin():
    global _active,_requested
    _requested=False
    _active=True

def end():
    global _active,_requested
    _active=False
    _requested=False

def request(*_):
    global _requested
    if _active:
        _requested=True

def interrupted():
    return _active and _requested

def check():
    if interrupted():
        raise AudioInterrupted('Audio interrupted by user')
