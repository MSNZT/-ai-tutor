"""Bounded optional listening practice on the existing local hidden TTS path."""
if __package__:
    from .guided_transfer import GuidedTransfer,public_task
    from .guided_speaking_desktop import _safe
else:
    from guided_transfer import GuidedTransfer,public_task
    from guided_speaking_desktop import _safe

MAX_TASKS=2
MAX_INPUT_ATTEMPTS=5
MAX_REPLAYS=2
MAX_JUDGE_FAILURES=2

def _evaluate(host,system,user,schema):
    # The selected authorized provider receives only the current formative
    # script, rubric and answer; no audio recording or other profile history.
    return host.measure("provider",lambda:host.provider.evaluate(system,user,schema,retry=False))

def run_listening(runtime,planner,*,selected=False):
    h=runtime.host
    transfer=GuidedTransfer(planner,bank="extended_listening")
    if not transfer.pending():
        return False
    if not selected:
        h.emit("lesson",title="Аудирование",lines=[],details=[])
        h.emit("task",id="task.listening.offer",
               prompt="Послушаем новую запись?",
               stimulus="Можно ответить по-русски или по-английски. После ответа разберём смысл.",
               options=["Начать","Позже","Пропустить блок"],oral=False,has_audio=False)
        _safe(h,lambda:runtime.say("Послушаем новую запись? Ответить можно по-русски или по-английски."))
        h.status("thinking")
        action,text=_safe(h,lambda:h.port.ask("answer",("answer","skip")))
        if action=="skip" or text=="Позже":
            return True
        if text=="Пропустить блок":
            transfer.skip_all()
            return True
        if text!="Начать":
            return True
    evaluate=lambda system,user,schema:_evaluate(h,system,user,schema)
    try:
        for index in range(MAX_TASKS):
            task=transfer.offer()
            if task is None:
                break
            public=public_task(task)
            h.current_task="task.transfer."+task["id"]
            h.emit("lesson",title="Понимаем речь на слух",lines=[],details=[])
            h.emit("task",id=h.current_task,prompt=public["instruction"],stimulus=public["stimulus"],
                   options=[],oral=False,has_audio=True)
            _safe(h,lambda:runtime.say(public["instruction"]))
            _safe(h,lambda:runtime.play_hidden({"cue":task["audio"]}))
            if not transfer.presented(task["id"]):
                return True
            replays=0; answers=0; judge_failures=0
            for _ in range(MAX_INPUT_ATTEMPTS+MAX_REPLAYS):
                h.status("thinking")
                actions=("answer","skip","replay") if replays<MAX_REPLAYS else ("answer","skip")
                action,text=_safe(h,lambda:h.port.ask("answer",actions))
                if action=="replay":
                    if replays>=MAX_REPLAYS:
                        continue
                    _safe(h,lambda:runtime.play_hidden({"cue":task["audio"]}))
                    if not transfer.presented(task["id"]):
                        return True
                    replays+=1
                    continue
                if action=="skip":
                    result=transfer.resolve(task["id"],skip=True)
                    if result["status"]=="stale":
                        return True
                    break
                if action!="answer":
                    continue
                answers+=1
                result=_safe(h,lambda:transfer.resolve(task["id"],answer=text,evaluate=evaluate))
                status=result["status"]
                if status=="stale":
                    return True
                if status=="invalid_input":
                    if answers>=MAX_INPUT_ATTEMPTS:
                        h.emit("notice",text="Вернёмся к этой записи позже.")
                        return True
                    h.emit("notice",text="Напиши, что удалось понять. Достаточно короткого ответа по-русски или по-английски.")
                    continue
                if status=="unavailable":
                    judge_failures+=1
                    if judge_failures>=MAX_JUDGE_FAILURES or answers>=MAX_INPUT_ATTEMPTS:
                        h.emit("notice",text="Пока не удалось проверить ответ. Можно вернуться к записи позже.")
                        return True
                    h.emit("notice",text="Проверка временно недоступна. Можно отправить тот же ответ ещё раз.")
                    continue
                if status not in ("demonstrated","needs_review"):
                    return True
                # Reveal only authored explanatory paraphrase after successful
                # persistence, never the full private script or judge rubric.
                feedback=("Хорошо! Ты уловил нужные сведения." if status=="demonstrated"
                          else "Давай разберём, что прозвучало в записи.")
                if status=="needs_review" and result["missing"]:
                    feedback+=" Ещё стоит обратить внимание на следующее: "+"; ".join(result["missing"])+"."
                feedback+=" "+task["review_summary"]+" "+task["review_tip"]
                h.emit("feedback",text=feedback)
                _safe(h,lambda:runtime.say(feedback))
                break
            else:
                return True
            if index+1<MAX_TASKS and transfer.pending():
                h.emit("task",id="task.listening.more",prompt="Послушаем ещё одну запись?",
                       stimulus="",options=["Продолжить","Позже"],oral=False,has_audio=False)
                h.status("thinking")
                action,text=_safe(h,lambda:h.port.ask("answer",("answer","skip")))
                if action=="skip" or text!="Продолжить":
                    return True
        return True
    finally:
        h.current_task=None
