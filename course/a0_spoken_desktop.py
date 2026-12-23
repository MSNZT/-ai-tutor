"""Private voice-only execution of one A0 spoken-content check."""
import os
if __package__:
    from . import a0_spoken, a0_spoken_review
    from .a0_diagnostic_runner import grade_spoken
    from .desktop_protocol import SessionControl
    from .unified_diagnostics import validate_spoken_capture
else:
    import a0_spoken, a0_spoken_review
    from a0_diagnostic_runner import grade_spoken
    from desktop_protocol import SessionControl
    from unified_diagnostics import validate_spoken_capture


def run(host,exposure,*,play,summary):
    store=host.session.diagnostics
    task=exposure["task"]
    aid=exposure["attempt_id"]
    tid=task["id"]
    assisted=exposure["resumed"]
    turns=[]
    recordings=[]
    def skip():
        store.skip_standalone(host.profile,aid,assisted=assisted)
        return summary(host,"a0_check_ungraded")
    def pending():
        return summary(host,"a0_check_pending")
    def say_cue(cue):
        # A spoken interlocutor has no public answer key, subtitle or model
        # teaching prompt in the independent check.
        host.port.checkpoint()
        host.io.speak_hidden(cue)
        host.port.checkpoint()
        turns.append({"role":"interlocutor","text":cue})
    if not a0_spoken.supported(task):
        raise ValueError("Unsupported spoken-content check")
    host.emit("notice",text="Отвечай голосом по-английски, используя вымышленные сведения. Оценивается содержание, а не произношение.")
    try:
        if task["clip_id"]:
            play(host,store,aid)
        previous=""
        for index in range(len(a0_spoken.SCRIPTS[tid])):
            cue=a0_spoken.resolve_cue(tid,index,previous)
            if cue is not None:
                say_cue(cue)
            for attempt in range(3):
                host.port.checkpoint()
                sample=host.io.capture_diagnostic()
                valid=False
                if isinstance(sample,dict) and sample.get("confirmed") is False and not sample.get("stt_mask_recovered"):
                    text=sample.get("text")
                    if isinstance(text,str) and 1<=len(text)<=1000 and text.strip() and any(c.isalnum() for c in text):
                        try:
                            validate_spoken_capture(sample.get("wav"))
                            valid=True
                        except ValueError:
                            pass
                host.status("idle")
                if valid:
                    action,_=host.port.ask("diagnostic_transcript",("accept_transcript","retry","skip"),text=text)
                    if action=="accept_transcript":
                        turns.append({"role":"learner","text":text})
                        recordings.append(sample["wav"])
                        previous=text
                        break
                else:
                    # No score from a missing transcript, a masked recovery,
                    # invalid recording or a decoder failure.
                    action,_=host.port.ask("diagnostic_capture_failed",("retry","skip","stop"),
                        text="Не удалось надёжно распознать ответ. Можно повторить запись или завершить без оценки.")
                if action=="skip":return skip()
                if action!="retry":return pending()
                assisted=True  # A second response is not a fresh observation.
            else:
                host.emit("notice",text="Ответ не оценён. Можно вернуться позже или открыть новый вариант, если он доступен.")
                return pending()
        closing=a0_spoken.closing_cue(tid,previous)
        if closing:say_cue(closing)
        def evaluate(system,user,schema):
            return host.measure("provider",lambda:host.provider.evaluate(system,user,schema,retry=False))
        # Owner-approved Flash pilot, server-side opt-out. No review of
        # resumed/recaptured replies, no new requests for other providers.
        enabled=(os.environ.get("AI_TUTOR_A0_FLASH_REVIEW","1")=="1"
                 and host.provider.reviewer==a0_spoken_review.MODEL and not assisted)
        extra_request_used=False
        def review_evaluate(system,user,schema):
            nonlocal extra_request_used
            host.port.checkpoint()
            if extra_request_used or host.provider.reviewer!=a0_spoken_review.MODEL:
                raise RuntimeError("Flash review not available")
            extra_request_used=True
            return evaluate(system,user,schema)
        for attempt in range(2):
            try:
                if enabled:
                    result=a0_spoken_review.grade_with_review(
                        host.session.catalog,tid,turns,evaluate,review_evaluate)
                else:
                    result=grade_spoken(host.session.catalog,tid,turns,evaluate)
                break
            except Exception:
                host.port.checkpoint()
                if attempt:
                    host.emit("notice",text="Проверяющий временно недоступен. Ответ не оценён.")
                    return pending()
                host.status("idle")
                action,_=host.port.ask("provider_error",("retry_request","stop"),
                    text="Проверяющий недоступен. Повторить проверку того же ответа?")
                if action!="retry_request":return pending()
        host.port.checkpoint()
        reviewer=a0_spoken.POLICY+":"+host.provider.reviewer
        review=result.get("criterion_review")
        if review is not None:
            # Persist policy/criterion/status (not text, prompts, or audio) so
            # pilot observations can be audited separately without a migration.
            reviewer+=":"+":".join(review[k] for k in ("policy","dimension","status"))
        recorded=store.record_spoken_content(host.profile,aid,turns=turns,recordings=recordings,
            ratings=result["ratings"],assisted=assisted,reviewer=reviewer)
        if recorded["rating"]=="ungraded":return summary(host,"a0_check_ungraded")
        if recorded["assisted"]:return summary(host,"a0_check_assisted")
        if recorded["rating"]=="demonstrated":return summary(host,"a0_check_positive")
        return summary(host,"a0_check_review")
    except SessionControl:
        return pending()
    except Exception:
        # Audio, capture, or ledger failures must not manufacture a language error.
        host.port.checkpoint()
        host.status("idle")
        action,_=host.port.ask("provider_error",("stop","skip"),
            text="Не удалось завершить устную проверку. Ответ не оценён.")
        return skip() if action=="skip" else pending()
