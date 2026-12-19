"""Conservative local checks for explicit speech-act self-repair.

This is a veto for a clear, contradictory final act, not a greeting
classifier, grammar checker, or replacement for the semantic tutor.
Original ASR text and evidence are never rewritten.
"""
import re
import unicodedata

# Classify only complete, unmistakable formulae; arbitrary paraphrases
# remain semantic. Derive the target act from all authored examples.
ACTS={
    "greeting": re.compile(r"(?:hello|hi|hey|good morning|good afternoon|good evening)(?: there| everyone| all)?"),
    "farewell": re.compile(r"(?:bye|goodbye|good bye|bye bye|see you(?: later| soon| tomorrow)?|good night|take care)(?: for now)?"),
}
# Do not treat 'actually' in a longer statement as a repair on its own.
# Require two independently classifiable complete formulas.
REPAIR=re.compile(r"\b(?:no\s+(?:i mean|i meant)|i mean|i meant|make that|sorry|actually|no)\b")

def normalize_act(text):
    return " ".join(re.sub(r"[,.!?;:—–]+"," ",unicodedata.normalize("NFKC",text).casefold()).split())

def simple_act(text):
    value=normalize_act(text)
    for act,pattern in ACTS.items():
        if pattern.fullmatch(value):
            return act
    return None

def retracted_act_conflict(step,text):
    if step.get("kind") not in ("respond","recall") or not isinstance(text,str):
        return None
    targets={simple_act(a) for a in step.get("accept",())}
    if len(targets)!=1 or None in targets:
        return None
    target=next(iter(targets))
    # Quoted phrases and metalinguistic discussion are not actual acts.
    if "?" in text or '"' in text or "“" in text or "”" in text or "'" in text or "’" in text:
        return None
    parts=[p.strip() for p in REPAIR.split(normalize_act(text)) if p.strip()]
    if len(parts)<2:
        return None
    acts=[simple_act(p) for p in parts]
    if None in acts or acts[-1]==target or target not in acts[:-1]:
        return None
    return target

def repair_feedback(target):
    return {
        "greeting":"Ты поправил себя и в итоге попрощался. Здесь нужно поздороваться. Попробуй ещё раз.",
        "farewell":"Ты поправил себя и в итоге поздоровался. Здесь нужно попрощаться. Попробуй ещё раз.",
    }[target]
