"""Adaptive oral role-play on the existing confirmed push-to-talk transport."""
if __package__:
    from .guided_adaptive_speaking import AdaptiveDialogue
    from .guided_transfer import GuidedTransfer
    from .guided_speaking_desktop import _safe,_capture,_retry
else:
    from guided_adaptive_speaking import AdaptiveDialogue
    from guided_transfer import GuidedTransfer
    from guided_speaking_desktop import _safe,_capture,_retry

def _evaluate(host,system,user,schema):
    # Like optional free talk, an unavailable provider must not abort study.
    # Measure/checkpoint still applies; no new model or transport is needed.
    return host.measure("provider",lambda:host.provider.evaluate(system,user,schema,retry=False))

def _show(runtime,task,cue):
    h=runtime.host
    h.emit("task",id=h.current_task,prompt=task["instruction"],
           stimulus=task["stimulus"]+"\n\n"+cue,options=[],oral=True,has_audio=False)
    _safe(h,lambda:runtime.say(cue))

def _feedback(runtime,result):
    h=runtime.host
    parts=[]
    if result["strengths"]:
        parts.append("Получилось: "+"; ".join(result["strengths"])+".")
    if result["missing"]:
        parts.append("Что ещё стоит потренировать: "+"; ".join(result["missing"])+".")
    if result["unobserved"]:
        parts.append("Пока не удалось проверить: "+"; ".join(result["unobserved"])+
                     ". Это не означает, что ты не знаешь материал.")
    correction=result.get("correction")
    if correction:
        parts.append("В твоей реплике «"+correction["original"]+"» можно сказать иначе: «"+
                     correction["better"]+"». "+correction["reason_ru"])
    if parts:
        feedback=" ".join(parts)
        h.emit("feedback",text=feedback)
        _safe(h,lambda:runtime.say(feedback))

def run_adaptive(runtime,planner,*,selected=False):
    """One optional adaptive conversation per visit; no raw transcript storage."""
    h=runtime.host
    transfer=GuidedTransfer(planner,bank="adaptive_speaking")
    if not transfer.pending():
        return False
    if not selected:
        h.emit("lesson",title="Адаптивный разговор",lines=[],details=[])
        h.emit("task",id="task.adaptive_oral.offer",prompt="Поговорим в новой ситуации?",
               stimulus="Собеседник реагирует на твои ответы. Обратная связь — после разговора.",
               options=["Начать","Позже","Пропустить блок"],oral=False,has_audio=False)
        _safe(h,lambda:runtime.say("Поговорим в новой ситуации? Собеседник будет отвечать на то, что ты скажешь."))
        h.status("thinking")
        action,text=_safe(h,lambda:h.port.ask("answer",("answer","skip")))
        if action=="skip" or text=="Позже":
            return True
        if text=="Пропустить блок":
            transfer.skip_all()
            return True
        if text!="Начать":
            return True
    task=transfer.offer()
    if task is None:
        return True
    h.current_task="task.transfer."+task["id"]
    dialogue=AdaptiveDialogue(task)
    evaluate=lambda system,user,schema:_evaluate(h,system,user,schema)
    try:
        h.emit("lesson",title=task["title"],lines=["Адаптивная разговорная практика"],details=[])
        h.emit("task",id=h.current_task,prompt=task["instruction"],stimulus=task["stimulus"],
               options=[],oral=True,has_audio=False)
        _safe(h,lambda:runtime.say(task["instruction"]))
        _show(runtime,task,dialogue.cue)
        if not transfer.presented(task["id"]):
            return True
        # The outer cap also bounds repeated silence, help and local commands.
        for _ in range(18):
            turn=_capture(runtime)
            if turn is None:
                h.emit("notice",text="Не удалось расслышать реплику. Можно повторить или пропустить.")
                if not _retry(h):
                    transfer.resolve(task["id"],skip=True)
                    return True
                continue
            h.status("thinking")
            decision=_safe(h,lambda:dialogue.respond(turn,evaluate))
            if decision["status"]=="recapture":
                h.emit("notice",text=decision["notice"])
                if not _retry(h):
                    transfer.resolve(task["id"],skip=True)
                    return True
                continue
            if decision["status"]=="retry":
                h.emit("notice",text=decision["notice"])
                if not _retry(h):
                    # An optional model failure is not a failed answer or a
                    # completed task. Keep the scenario available for later.
                    return True
                decision=_safe(h,lambda:dialogue.respond(turn,evaluate))
                if decision["status"]=="retry":
                    h.emit("notice",text="Ответ собеседника пока недоступен. Вернёмся к разговору позже.")
                    return True
            status=decision["status"]
            if status=="recapture":
                h.emit("notice",text=decision["notice"])
                continue
            if status=="skip":
                transfer.resolve(task["id"],skip=True)
                return True
            if status=="stop":
                return True
            if status=="unavailable":
                h.emit("notice",text=decision["notice"])
                return True
            if decision["notice"]:
                h.emit("notice",text=decision["notice"])
                _safe(h,lambda:runtime.say(decision["notice"]))
            if status=="redirect":
                continue
            if status=="finished":
                _safe(h,lambda:runtime.say(decision["reply"]))
                break
            if decision["reply"]:
                _show(runtime,task,decision["reply"])
        if not dialogue.finished:
            h.emit("notice",text="На этом остановимся. Этот разговор можно пройти позже.")
            return True
        # No score from partner responses, premature stop, or a failed judge.
        for attempt in range(2):
            h.status("thinking")
            result=_safe(h,lambda:transfer.resolve(task["id"],spoken=dialogue.turns,evaluate=evaluate))
            if result["status"] in ("demonstrated","needs_review"):
                _feedback(runtime,result)
                return True
            if result["status"]=="stale":
                return True
            h.emit("notice",text="Не удалось уверенно проверить разговор. Можно повторить проверку без новой записи или вернуться позже.")
            if attempt==0 and _retry(h):
                continue
            return True
        return True
    finally:
        h.current_task=None
