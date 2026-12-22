"""One independent A0 check through the existing desktop/LAN protocol.

No guided lesson completion, hints, editable voice response, acoustic scoring
or automatic promotion. A stopped exposure may resume but is not fresh.
"""
if __package__:
    from .a0_diagnostic_runner import ACTION_OPTIONS,grade
    from .desktop_protocol import SessionControl
    from . import a0_spoken, a0_spoken_desktop
else:
    from a0_diagnostic_runner import ACTION_OPTIONS,grade
    from desktop_protocol import SessionControl
    import a0_spoken, a0_spoken_desktop


def _play(host,store,attempt_id):
    profile=host.profile
    store.interrupt_playback(profile,attempt_id)
    play=store.begin_playback(profile,attempt_id)
    pid=play["playback_id"]
    try:
        host.measure("audio_playback",lambda:host.play(play["wav"]))
        store.finish_playback(profile,attempt_id,pid,completed=True)
    except BaseException:
        store.interrupt_playback(profile,attempt_id)
        raise


def _summary(host,reason):
    host.emit("summary",reason=reason)
    host.status("finished")


def _audio_failed(host,store,attempt_id,assisted):
    host.port.checkpoint()
    host.status("idle")
    choice,_=host.port.ask("provider_error",("stop","skip"),
        text="Запись недоступна или прервана. Можно вернуться позже или завершить без ответа.")
    if choice=="skip":
        store.skip_standalone(host.profile,attempt_id,assisted=assisted)
        return _summary(host,"a0_check_ungraded")
    return _summary(host,"a0_check_pending")


def run(host,*,expected_modality=None,expected_task_id=None):
    if host.level!="A0":
        raise ValueError("Mobile diagnostics currently support A0 only")
    session=host.session
    store=session.diagnostics
    options={"expected_modality":expected_modality}
    if expected_task_id is not None:
        options["expected_task_id"]=expected_task_id
    exposure=session.begin_mobile_a0_check(host.profile,**options)
    if exposure is None:
        return _summary(host,"a0_check_unavailable")
    task=exposure["task"]
    tid=task["id"]
    aid=exposure["attempt_id"]
    assisted=exposure["resumed"]
    host.current_task=tid
    options=ACTION_OPTIONS[tid][0] if task["modality"]=="hear_action" else ()
    has_audio=bool(task["clip_id"])
    host.emit("lesson",title="Независимая проверка A0",lines=[
        "Ответь самостоятельно. Здесь нет подсказок или образца ответа.",
        "Повтор записи или возврат к уже открытому заданию не считается новой самостоятельной попыткой.",
        "Если завершить без ответа, позже понадобится другой вариант проверки."])
    host.emit("task",id="task.diagnostic."+tid,prompt=task["prompt"],stimulus=task["stimulus"],
              options=list(options),oral=a0_spoken.supported(task),has_audio=has_audio)
    if a0_spoken.supported(task):
        return a0_spoken_desktop.run(host,exposure,play=_play,summary=_summary)
    try:
        if has_audio:
            try:
                _play(host,store,aid)
            except Exception:
                return _audio_failed(host,store,aid,assisted)
        replays=0
        while True:
            host.status("idle")
            actions=("answer","skip","replay") if has_audio and replays<2 else ("answer","skip")
            action,response=host.port.ask("answer",actions)
            if action=="skip":
                store.skip_standalone(host.profile,aid,assisted=assisted)
                return _summary(host,"a0_check_ungraded")
            if action=="replay":
                assisted=True
                replays+=1
                try:
                    _play(host,store,aid)
                except Exception:
                    return _audio_failed(host,store,aid,assisted)
                continue
            if options:
                if response not in options:
                    host.emit("notice",text="Выбери один из предложенных вариантов.")
                    continue
                response=options.index(response)
            elif not response.strip() or len(response)>2000:
                host.emit("notice",text="Введи непустой ответ до 2000 символов.")
                continue
            break
        def evaluate(system,user,schema):
            return host.measure("provider",lambda:host.provider.evaluate(system,user,schema,retry=False))
        for attempt in range(2):
            try:
                result=grade(session.catalog,tid,response,evaluate)
                break
            except Exception:
                host.port.checkpoint()
                if attempt:
                    host.emit("notice",text="Проверяющий временно недоступен. Ответ не оценён.")
                    return _summary(host,"a0_check_pending")
                host.status("idle")
                choice,_=host.port.ask("provider_error",("retry_request","stop"),
                    text="Проверяющий временно недоступен. Повторить проверку того же ответа?")
                if choice!="retry_request":
                    return _summary(host,"a0_check_pending")
        reviewer=("a0_model_uncalibrated:"+host.provider.reviewer
                  if result["method"]=="model_uncalibrated" else "a0_"+result["method"]+":v1")
        args={"ratings":result["ratings"],"assisted":assisted,"reviewer":reviewer}
        host.port.checkpoint()
        if task["modality"]=="text":
            recorded=store.record_text_evidence(host.profile,aid,response=response,**args)
        else:
            field="action_response" if options else "written_response"
            recorded=store.record_evidence(host.profile,aid,artifacts={field:response},**args)
        if recorded["rating"]=="ungraded":
            return _summary(host,"a0_check_ungraded")
        if recorded["assisted"]:
            return _summary(host,"a0_check_assisted")
        if recorded["rating"]=="demonstrated":
            return _summary(host,"a0_check_positive")
        return _summary(host,"a0_check_review")
    except SessionControl:
        # Keep the active item. On the next launch its resume is assisted;
        # never manufacture a wrong answer from an interrupted session.
        return _summary(host,"a0_check_pending")
