"""Language-only ASR recovery for guided short speech. No answer bias."""
def short_english_candidate(recognizer,audio,original,measure):
    if len(audio)>16000*3:
        return original
    if original is not None:
        text=original.text.strip()
        # Preserve recognizable questions, including a one-word Russian
        # request for help. Do not retry English merely because it differs
        # from a course answer (the answer is not an input here).
        if getattr(original,"language",None)=="en" or len(text.split())>1 or "?" in text or text.casefold().strip(".!?") in {"почему","зачем","повтори","непонятно","объясни"}:
            return original
    previous=recognizer.language
    try:
        recognizer.language="en"
        candidate=measure("stt",lambda:recognizer.transcribe(audio))
        return candidate if candidate is not None and candidate.text.strip() else original
    except Exception:
        return original
    finally:
        recognizer.language=previous


def has_pcm_variation(pcm):
    """Reject flat digital input while retaining very small recorded signals."""
    if len(pcm)<2:
        return False
    if hasattr(pcm,"min") and hasattr(pcm,"max"):
        return bool(pcm.min()!=pcm.max())
    return min(pcm)!=max(pcm)


def transcript_policy(result,*,guided_active=False,guided_short=False,confirm_always=False):
    """Defer short accepted English candidates to the authored exact matcher.

    Provisional ASR is not manually reviewed, acoustic evidence or mastery.
    A mismatch/open response still follows the runtime confirmation path.
    An explicit always-confirm preference wins.
    """
    if result is None or not result.text.strip() or confirm_always:
        return False
    if getattr(result,"auto_acceptable",False):
        return True
    return bool(guided_active and guided_short and getattr(result,"language",None)=="en")


def spelling_task(step):
    """Select a modality, not the expected letters or their number."""
    import re
    answers=step.get("accept",())
    return step.get("kind") in ("model","recall","respond") and bool(answers) and all(
        re.fullmatch(r"[a-z](?: [a-z])+",a) for a in answers)


def spelling_candidate(recognizer,audio,original,measure):
    """Decode clearly separated letter sounds independently, without an answer key.

    Only deliberate >=320 ms silence boundaries are used. If any segment
    cannot be recognized as exactly one letter, retain the original result.
    The reconstructed transcript always requires confirmation.
    """
    import re
    import numpy as np
    from dataclasses import replace
    if len(audio)>16000*12:
        return original
    # A regular spoken question or full sentence must not be reinterpreted.
    if original is not None:
        text=original.text.strip()
        if getattr(original,"language",None)=="ru" or "?" in text:
            return original
        if not re.fullmatch(r"[A-Za-z](?:[A-Za-z ,.-]*[A-Za-z])?[.!]?",text):
            return original
        words=re.findall(r"[A-Za-z]+",text)
        if any(len(w)>4 for w in words) or len(words)>12:
            return original
    x=np.asarray(audio,dtype=np.float32)
    if x.ndim!=1 or len(x)<6400:
        return original
    frame=320
    n=len(x)//frame
    rms=np.sqrt(np.mean(x[:n*frame].reshape(n,frame)**2,axis=1))
    peak=float(rms.max())
    if not np.isfinite(peak) or peak<=0:
        return original
    voiced=np.flatnonzero(rms>=peak*.045)
    if not len(voiced):
        return original
    groups=np.split(voiced,np.flatnonzero(np.diff(voiced)>=17)+1)
    if not 2<=len(groups)<=12 or any(g[-1]-g[0]<2 for g in groups):
        return original
    # An equal number of recognized letters and sound groups does not
    # establish correctness. Decode the actual isolated sounds even then.
    names={"ay":"a","bee":"b","cee":"c","see":"c","dee":"d","ee":"e","ef":"f","eff":"f",
           "gee":"g","aitch":"h","eye":"i","jay":"j","kay":"k","el":"l",
           "em":"m","en":"n","oh":"o","pee":"p","cue":"q","ar":"r","ess":"s",
           "tee":"t","you":"u","vee":"v","double u":"w","double you":"w","ex":"x","why":"y",
           "zee":"z","zed":"z"}
    letters=[]; results=[]
    previous=recognizer.language
    try:
        recognizer.language="en"
        for g in groups:
            lo=max(0,int(g[0])*frame-1600)
            hi=min(len(audio),(int(g[-1])+1)*frame+1600)
            # Give isolated short sounds room at both ends; no expected
            # letter, target count or word is supplied to the recognizer.
            segment=np.pad(x[lo:hi],(3200,3200))
            result=measure("stt",lambda:recognizer.transcribe(segment))
            if result is None or getattr(result,"language",None)!="en":
                return original
            value=result.text.casefold().strip(" .,!?:;-")
            letter=value if re.fullmatch(r"[a-z]",value) else names.get(value)
            if letter is None:
                return original
            letters.append(letter);results.append(result)
        base=original or results[0]
        return replace(base,text=" ".join(letters),language="en",auto_acceptable=False,
                       diagnostics={**(getattr(base,"diagnostics",None) or {}),
                                    "spelling_segments":len(letters),
                                    "isolated_transcripts":[r.text for r in results],
                                    "original_transcript":original.text if original else ""})
    except Exception:
        return original
    finally:
        recognizer.language=previous


def short_model_phrase(text):
    """Recognize the shape of a short imitation, without an answer key.

    Do not absorb questions or free conversation into a word drill.
    """
    import re
    word=r"[A-Za-z]+(?:['’-][A-Za-z]+)*"
    value=text.strip()
    return bool(re.fullmatch(word+r"(?:[,;]?\s+"+word+r"){0,2}[.!]?",value))

def reordered_imitation(step,text):
    """Same taught words in a different order, not an acoustic diagnosis.

    Only an imitation with a displayed/spoken model is eligible. A different
    lexical answer, question in an open task or partial phrase is not matched.
    """
    import re
    from collections import Counter
    if step.get("kind")!="model":return False
    def tokens(value):
        return re.findall(r"[a-z]+(?:'[a-z]+)?",value.lower().replace("’","'"))
    heard=tokens(text)
    model=tokens(step.get("cue",""))
    if not 2<=len(heard)<=7 or re.search(r"[а-яё]",text,re.I):return False
    return heard!=model and Counter(heard)==Counter(model)
