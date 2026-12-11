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
