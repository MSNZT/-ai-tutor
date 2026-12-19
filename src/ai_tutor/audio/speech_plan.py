"""Speech planning, independent of the inference backend.

Split alphabet changes only at word boundaries; keep contractions and
multiword English examples together. The original board text stays intact.
This is script-based routing for Russian + English, not a language detector.
"""
import re
from dataclasses import dataclass

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_RU = re.compile(r"[А-Яа-яЁё]")
_LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")


@dataclass(frozen=True)
class SpeechPart:
    text: str
    language: str
    pause_before: float = 0.


def speech_parts(text, target='en', *, switch_pause=.32, sentence_pause=.32, vocative_pause=0.):
    if not 0 <= switch_pause <= 1 or not 0 <= sentence_pause <= 1:
        raise ValueError('Speech pauses must be between 0 and 1 seconds')
    runs = []
    language = None
    start = 0
    for word in _WORD.finditer(text):
        value = word.group()
        lang = 'ru' if _RU.search(value) else target if _LATIN.search(value) else None
        if lang is None:
            continue
        if language is not None and lang != language:
            # Leave neutral punctuation on the previous side, then strip
            # separators rather than reading a dash/slash as a word.
            runs.append((text[start:word.start()], language))
            start = word.start()
        language = lang
    runs.append((text[start:], language or target))
    result = []
    previous_sentence_end = False
    for raw, lang in runs:
        clean = raw.strip(' \t\n—–-:;«»"“”()/')
        if not any(c.isalnum() for c in clean):
            continue
        sentence_end = clean[-1] in '.!?…'
        if not sentence_end:
            clean = clean.rstrip(',') + '.'
        pause = (sentence_pause if previous_sentence_end else switch_pause) if result else 0.
        result.append(SpeechPart(clean, lang, pause))
        previous_sentence_end = sentence_end
    if vocative_pause:
        expanded=[]
        for part in result:
            # Only short greeting/farewell vocatives, never split all commas.
            m=re.fullmatch(r"(Hi|Hello|Bye|Goodbye|Thanks|Thank you),\s+([A-Z][A-Za-z'-]{1,30}[.!?])",part.text,re.I)
            if part.language=='en' and m:
                expanded.append(SpeechPart(m.group(1)+',',part.language,part.pause_before))
                expanded.append(SpeechPart(m.group(2),part.language,vocative_pause))
            else:
                expanded.append(part)
        return expanded
    return result
