"""Bounded local dictionary references. No acoustic inference or grades."""
import re
from functools import lru_cache

WORDS=re.compile(r"[a-z]+(?:'[a-z]+)*")
ALLOWED=re.compile(r"[a-z'\s,.!?;:—-]+")
MAX_WORDS=24
MAX_VARIANTS=64

@lru_cache(maxsize=1)
def dictionary():
    try:
        import cmudict
        return cmudict.dict()
    except ImportError:
        return {}

def reference_sequences(text, lexicon=None):
    """Return all bounded stress-less variants, or none if unsupported.

    No spelling-to-sound guessing, arbitrary variant truncation, or foreign
    text deletion: that would bias the comparison against the learner.
    """
    text=text.strip().lower().replace('’',"'")
    if not text or not ALLOWED.fullmatch(text):
        return ()
    words=WORDS.findall(text)
    if not 1<=len(words)<=MAX_WORDS:
        return ()
    lexicon=dictionary() if lexicon is None else lexicon
    variants=[()]
    for word in words:
        entries=lexicon.get(word,())
        choices=tuple(dict.fromkeys(tuple(re.sub(r'[012]$','',p) for p in entry) for entry in entries if entry))
        if not choices or len(variants)*len(choices)>MAX_VARIANTS:
            return ()
        variants=[a+b for a in variants for b in choices]
        if max(map(len,variants))>160:
            return ()
    return tuple(variants)
