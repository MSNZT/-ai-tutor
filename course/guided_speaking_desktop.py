"""Independent oral transfer on the existing push-to-talk desktop/LAN transport."""
if __package__:
    from .desktop_protocol import SessionControl
    from .guided_transfer import GuidedTransfer
    from .guided_transfer_desktop import run_transfer
    from .guided_speaking_transfer import valid_turn
else:
    from desktop_protocol import SessionControl
    from guided_transfer import GuidedTransfer
    from guided_transfer_desktop import run_transfer
    from guided_speaking_transfer import valid_turn

def _safe(host,operation):
    # Accepted turns stay in memory during pause, not in the database.
    while True:
        try:
            return operation()
        except SessionControl as exc:
            if exc.reason!="paused":
                raise
            host.port.wait_resume()

def _capture(runtime):
    host=runtime.host
    sample=_safe(host,lambda:runtime.capture({"kind":"conversation"}))
    if (not sample or sample.get("confirmed") is not True
            or not isinstance(sample.get("text"),str) or not sample["text"].strip()):
        return None
    text=sample["text"].strip()
    if sample.get("transcript_reviewed") is not True:
        host.emit("notice",text="Проверь, что расшифровка соответствует твоей речи. Исправь только ошибку распознавания.")
        host.status("confirming")
        action,text=_safe(host,lambda:host.port.ask("confirm",("confirm","discard"),text=text))
        if action!="confirm":
            return None
        text=text.strip()
    return {"text":text,"confirmed":True,"transcript_reviewed":True}

def _retry(host):
    host.status("thinking")
    action,_=_safe(host,lambda:host.port.ask("retry",("retry","skip")))
    return action=="retry"

def run_speaking(runtime,planner,*,selected=False):
    host=runtime.host
    transfer=GuidedTransfer(planner,bank="speaking")
    if not transfer.pending():
        return False
    if not selected:
        host.emit("lesson",title="Самостоятельная устная практика",lines=[],details=[])
        host.emit("task",id="task.oral.offer",prompt="Попробуем поговорить в новой ситуации?",
                  stimulus="Без готовых ответов и без оценки уровня.",
                  options=["Начать","Позже","Пропустить блок"],oral=False,has_audio=False)
        _safe(host,lambda:runtime.say("Попробуем поговорить в новой ситуации? Можно начать сейчас или вернуться позже."))
        host.status("thinking")
        action,text=_safe(host,lambda:host.port.ask("answer",("answer","skip")))
        if action=="skip" or text=="Позже":
            return True
        if text=="Пропустить блок":
            transfer.skip_all()
            return True
        if text!="Начать":
            return True
    # At most two scenarios per visit, even if a future package contains more.
    for _ in range(2):
        task=transfer.offer()
        if task is None:
            break
        host.current_task="task.transfer."+task["id"]
        spoken=[]
        try:
            host.emit("lesson",title="Говорим самостоятельно",lines=[],details=[])
            host.emit("task",id=host.current_task,prompt=task["instruction"],
                      stimulus=task["stimulus"],options=[],oral=True,has_audio=False)
            _safe(host,lambda:runtime.say(task["instruction"]))
            if not transfer.presented(task["id"]):
                return True
            skip=False
            for index,cue in enumerate(task["turns"]):
                host.emit("task",id=host.current_task,
                          prompt=f"Реплика {index+1} из {len(task['turns'])}. Ответь по-английски своими словами.",
                          stimulus=task["stimulus"]+"\n\n"+cue,options=[],oral=True,has_audio=False)
                _safe(host,lambda:runtime.say(cue))
                for attempt in range(3):
                    turn=_capture(runtime)
                    if turn and turn["text"].casefold().rstrip(".!") in ("пропусти","пропустить","skip","skip it"):
                        skip=True
                        break
                    if valid_turn(task,index,turn):
                        spoken.append(turn)
                        break
                    host.emit("notice",text="Пока нет подтверждённой английской реплики. Можно повторить или пропустить задание.")
                    if not _retry(host):
                        skip=True
                        break
                else:
                    # No score from silence or repeated ASR failure.
                    return True
                if skip:
                    break
            if skip:
                result=transfer.resolve(task["id"],skip=True)
                if result["status"]=="stale":
                    return True
                continue
            for attempt in range(2):
                host.status("thinking")
                result=_safe(host,lambda:transfer.resolve(task["id"],spoken=spoken,evaluate=host.evaluate))
                status=result["status"]
                if status in ("demonstrated","needs_review"):
                    parts=[]
                    if result["strengths"]:
                        parts.append("Получилось: "+" ".join(result["strengths"]))
                    if result["missing"]:
                        parts.append("Что стоит потренировать: "+" ".join(result["missing"])+" "+task["review_tip"])
                    feedback=" ".join(parts)
                    host.emit("feedback",text=feedback)
                    _safe(host,lambda:runtime.say(feedback))
                    break
                if status=="stale":
                    return True
                host.emit("notice",text="Не удалось уверенно оценить реплики. Можно повторить проверку без новой записи или пропустить.")
                if not _retry(host):
                    transfer.resolve(task["id"],skip=True)
                    break
            else:
                return True
        finally:
            host.current_task=None
    return True

def run_phase_practice(runtime,planner):
    """Offer adaptive, fixed oral and other practice without mixing evidence."""
    if __package__:
        from .guided_adaptive_desktop import run_adaptive
        from .guided_listening_desktop import run_listening
    else:
        from guided_adaptive_desktop import run_adaptive
        from guided_listening_desktop import run_listening
    host=runtime.host
    general=GuidedTransfer(planner)
    oral=GuidedTransfer(planner,bank="speaking")
    adaptive=GuidedTransfer(planner,bank="adaptive_speaking")
    listening=GuidedTransfer(planner,bank="extended_listening")
    # Keep one selected bank per visit. Never silently skip another bank.
    available=[]
    if adaptive.pending():
        available.append(("Адаптивный разговор","Пропустить адаптивный разговор",adaptive,run_adaptive))
    if oral.pending():
        available.append(("Говорение","Пропустить говорение",oral,run_speaking))
    if listening.pending():
        available.append(("Аудирование","Пропустить аудирование",listening,run_listening))
    if general.pending():
        available.append(("Другие навыки","Пропустить другие задания",general,run_transfer))
    if not available:
        return False
    if len(available)==1:
        return available[0][3](runtime,planner)
    host.emit("lesson",title="Практика после этапа",lines=[],details=[])
    host.emit("task",id="task.transfer.select",
              prompt="Какую практику выберем?",
              stimulus="Адаптивный разговор — живой обмен репликами; говорение — подготовленный сценарий; аудирование — новые записи. Все блоки дополнительные.",
              options=[x[0] for x in available]+["Позже"]+[x[1] for x in available],
              oral=False,has_audio=False)
    _safe(host,lambda:runtime.say("Что потренируем сейчас? Можно выбрать один из блоков или вернуться позже."))
    host.status("thinking")
    action,text=_safe(host,lambda:host.port.ask("answer",("answer","skip")))
    if action=="skip" or text=="Позже":
        return True
    for name,skip,bank,runner in available:
        if text==name:
            return runner(runtime,planner,selected=True)
        if text==skip:
            bank.skip_all()
            return True
    return True
