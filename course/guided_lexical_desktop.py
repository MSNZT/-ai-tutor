"""One small optional teaching block, using the existing board and local TTS."""

def hear_a0_reply(runtime,retry_notice):
    host=runtime.host
    sample=runtime.capture({"kind":"conversation"})
    if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str):
        host.emit("notice",text=retry_notice)
        return
    text=sample["text"].strip()
    if sample.get("transcript_reviewed") is not True:
        host.status("confirming")
        action,text=host.port.ask("confirm",("confirm","discard"),text=text)
        if action!="confirm":
            return
    if text.strip():
        host.emit("notice",text="Спасибо. Можно продолжить.")

def repeat_a0(runtime,item):
    """Model an optional echo without scoring pronunciation."""
    host=runtime.host
    example=item["example"]
    host.emit("task",id=host.current_task,prompt="Послушай и повтори за мной.",
              stimulus=example,options=[],oral=True,has_audio=False)
    runtime.say("Сейчас произнесу короткую фразу.")
    runtime.say(example)
    runtime.say("Теперь повтори за мной.")
    hear_a0_reply(runtime,"Можно повторить ещё раз или продолжить.")

def try_speech(runtime,pack):
    """One optional confirmed spoken turn; no score or route advancement."""
    if __package__:
        from .free_talk_a1 import DialogueA1,DialogueA2,DialogueB1,DialogueB2,DialogueC1,Topic
    else:
        from free_talk_a1 import DialogueA1,DialogueA2,DialogueB1,DialogueB2,DialogueC1,Topic
    host=runtime.host
    topic=Topic(id="lexical_turn",title=pack["title"],intro=pack["scene"],
        lessons=(),opening=pack["question"],
        role=("Короткая тренировочная беседа. Ответь естественной реакцией "
              "на последнюю реплику, максимум одно предложение. Не задавай новый вопрос, "
              "не объявляй ответ правильным или неправильным. "
              "На языковой вопрос кратко поясни значение или правило по-русски. "
              "Перечисленные выражения не обязательны: принимай нейтральные варианты, "
              "не проси воспроизводить грубые или рецептивные формы."),
        words=", ".join(item["expression"] for item in pack["items"]))
    dialogue={"A1":DialogueA1,"A2":DialogueA2,"B1":DialogueB1,"B2":DialogueB2,"C1":DialogueC1}[getattr(host,"level","A1")](topic,max_turns=3)
    dialogue.start()
    host.emit("task",id=host.current_task,prompt="Ответь по-английски своими словами.",
              stimulus=pack["question"],options=[],oral=True,has_audio=False)
    runtime.say(pack["question"])
    sample=runtime.capture({"kind":"conversation"})
    if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str):
        host.emit("notice",text="Реплика не подтверждена. Можно продолжить урок.")
        return
    text=sample["text"].strip()
    if sample.get("transcript_reviewed") is not True:
        host.status("confirming")
        action,text=host.port.ask("confirm",("confirm","discard"),text=text)
        if action!="confirm":
            return
        text=text.strip()
    if not text or len(text)>1000:
        return
    # Match the existing optional free-talk provider path; do not make a
    # provider-error dialog interrupt the underlying guided lesson.
    turn=dialogue.respond(text,lambda system,user,schema:
        host.measure("provider",lambda:host.provider.evaluate(system,user,schema)))
    if turn.notice:
        host.emit("notice",text=turn.notice)
        runtime.say(turn.notice)
    for line in turn.spoken:
        runtime.say(line)

def run_a0_pack_practice(runtime,manager,pack):
    """One optional round of immediate retrieval; no progress or score writes."""
    if __package__:
        from .a0_pack_practice import A0PackPractice,input_mode,feedback
    else:
        from a0_pack_practice import A0PackPractice,input_mode,feedback
    host=runtime.host
    try:
        practice=A0PackPractice(manager.store.course)
        cards=[(card,input_mode(card,manager.store.capabilities)) for card in practice.cards(pack)]
    except (ValueError,OSError):
        host.emit("notice",text="Эта тренировка временно недоступна. Можно продолжить урок.")
        return
    if not any(mode is not None for _,mode in cards):
        host.emit("notice",text="Для этой тренировки нужен письменный ответ. Можно продолжить.")
        return
    previous=host.current_task
    try:
        for card,mode in cards:
            if mode is None:
                continue
            host.current_task=card.task
            host.emit("lesson",title="Вспоминаем слова",lines=[],details=[])
            instruction=("Назови по-английски слово или выражение вместо пропуска." if mode=="speech" else
                         "Введи по-английски слово или выражение вместо пропуска.")
            host.emit("task",id=card.task,prompt=instruction,stimulus=card.prompt,
                      options=[],oral=mode=="speech",has_audio=False)
            runtime.say(instruction)
            runtime.say(card.prompt.replace("___","пропуск"))
            if mode=="speech":
                sample=runtime.capture({"kind":"conversation"})
                if not sample or sample.get("confirmed") is not True:
                    host.emit("notice",text="Запись не подтверждена. Можно вернуться к примерам.")
                    return
                value=sample.get("text")
                reviewed=sample.get("transcript_reviewed") is True
            else:
                host.status("thinking")
                action,value=host.port.ask("answer",("answer","skip"))
                if action!="answer":
                    return
                reviewed=True
            response=feedback(card,value,source=mode,reviewed=reviewed)
            if response is None:
                host.emit("notice",text="Можно вернуться к примерам и продолжить.")
                return
            host.emit("feedback",text=response)
            runtime.say(response)
        host.emit("notice",text="Можно продолжить.")
    finally:
        host.current_task=previous


def run_pack(runtime,manager,lesson,*,library=False,catchup=False,closing=False):
    pack=manager.offer(lesson["id"])
    if pack is None:
        return
    host=runtime.host
    a0=getattr(host,"level","A1")=="A0"
    core=False
    if a0:
        if __package__:
            from .a0_lexical_core import pack_ids
        else:
            from a0_lexical_core import pack_ids
        core=pack["id"] in (pack_ids(manager.store.course) or ())
    capabilities=getattr(getattr(manager,"store",None),"capabilities",())
    practice_available=a0 and bool({"speech_recording","written_response"}&set(capabilities))
    start_label="Изучить и потренироваться" if core and practice_available else "Послушать пример"
    host.current_task="task.lexical."+pack["id"]
    try:
        # Offer before teaching, so a learner who knows these words can
        # bypass the presentation entirely (no exposure recorded).
        host.emit("lesson",title=pack["title"],lines=[],details=[])
        host.emit("task",id=host.current_task,
                  prompt=("Основные слова A0 по этой теме." if core else
                          "Урок завершён. Дополнительные слова по его теме." if closing else
                          "Полезные слова из пройденных тем." if catchup else "Несколько полезных слов по теме урока."),
                  stimulus=("Короткое объяснение и тренировка. Можно отложить; слова останутся в плане A0." if core and practice_available else
                            "Короткое объяснение. Можно отложить; слова останутся в плане A0." if core else
                            "Можно познакомиться с ними сейчас или закончить занятие. Это необязательно." if closing else
                            "Можно познакомиться с ними сейчас или вернуться к уроку." if catchup else
                            "Можно познакомиться с ними сейчас или выбрать другую тему." if library else
                            "Можно познакомиться с ними сейчас или сразу перейти к уроку."),
                  options=[start_label,"Пропустить"],oral=False,has_audio=False)
        host.status("thinking")
        action,text=host.port.ask("answer",("answer","skip"))
        if action=="skip" or text=="Пропустить":
            manager.resolve(lesson["id"],"skipped")
            return
        if text!=start_label:
            return
        lines=[]
        for item in pack["items"]:
            expression=item["expression"]+(" → "+item["past"] if "past" in item else "")
            lines.append(expression+" — "+item["meaning_ru"]+"\n"+item["example"])
        speech_label="Повторить за репетитором" if a0 else "Ответить вслух"
        speaking_prompt=pack.get("speaking_prompt_ru") if a0 else None
        def board(remaining=2):
            options=["Понятно, продолжим","Повторить пример"]
            if remaining:
                options.insert(1,speech_label)
            if speaking_prompt:
                options.insert(1,"Ответить самому")
            if practice_available:
                options.insert(1,"Проверить себя")
            options.append("Пропустить")
            host.emit("lesson",title=pack["title"],lines=lines,details=[])
            host.emit("task",id=host.current_task,
                      prompt=("Послушай слова, их значения и пример. Можно повторить за мной." if a0 else
                              "Послушай пример. Значения и другие примеры на доске."),
                      stimulus=pack["context"]+("\n\nПример для повторения: " if a0 else "\n\nВопрос для беседы: ")+pack["question"],
                      options=options,oral=False,has_audio=True)
        repeat_limit=min(2,len(pack["items"]))
        remaining=repeat_limit
        board(remaining)
        def say_example(*,replay=False):
            if not replay:
                if a0:
                    runtime.say("Достаточно понять новые слова. Не нужно запоминать все фразы целиком.")
                runtime.say(pack["scene"])
            if a0:
                # Replay must also restore meanings for learners who rely on audio.
                for item in pack["items"]:
                    runtime.say(item["expression"]+" — "+item["meaning_ru"]+".")
                    runtime.say(item["example"])
            runtime.say(pack["context"])
        say_example()
        if not manager.presented(lesson["id"]):
            return
        if core and practice_available:
            # The learner explicitly chose the explanation + retrieval.
            # No immediate practice result is persisted as delayed evidence.
            practice_available=False
            run_a0_pack_practice(runtime,manager,pack)
            board(remaining)
        while True:
            host.status("thinking")
            action,text=host.port.ask("answer",("answer","skip","replay"))
            if action=="replay" or text=="Повторить пример":
                say_example(replay=True)
                continue
            if text=="Проверить себя" and practice_available and action=="answer":
                practice_available=False
                run_a0_pack_practice(runtime,manager,pack)
                board(remaining)
                continue
            if text=="Ответить самому" and speaking_prompt and action=="answer":
                host.emit("lesson",title=pack["title"],lines=[],details=[])
                host.emit("task",id=host.current_task,prompt="Ответь по-английски своими словами.",
                          stimulus=speaking_prompt,options=[],oral=True,has_audio=False)
                runtime.say(speaking_prompt)
                speaking_prompt=None
                hear_a0_reply(runtime,"Реплику можно пропустить и продолжить.")
                board(remaining)
                continue
            if text==speech_label and remaining:
                index=repeat_limit-remaining
                remaining-=1
                if a0:
                    repeat_a0(runtime,pack["items"][index])
                else:
                    try_speech(runtime,pack)
                board(remaining)
                continue
            if action=="skip" or text=="Пропустить":
                manager.resolve(lesson["id"],"skipped")
                return
            if text=="Понятно, продолжим":
                manager.resolve(lesson["id"],"acknowledged")
                return
    finally:
        host.current_task=None
        if not library:
            host.emit("lesson",title=lesson["title"],lines=[lesson["goal"]],details=[])

def run_contextual_recall(runtime,manager,lesson_id,card):
    """One written gap response; reveal reference only after a response."""
    host=runtime.host
    host.current_task=card["task"]
    host.emit("lesson",title="Вспоминаем слово в контексте",lines=[],details=[])
    host.emit("task",id=card["task"],prompt="Введи английское слово или выражение вместо пропуска.",
              stimulus=card["prompt"],options=[],oral=False,has_audio=False)
    runtime.say("Короткое повторение. Вспомни нужное английское выражение. Если не помнишь, можно пропустить.")
    for _ in range(3):
        host.status("thinking")
        action,text=host.port.ask("answer",("answer","skip"))
        result=manager.resolve(lesson_id,card["task"],answer=text if action=="answer" else None,
                               skip=action=="skip")
        status=result["status"]
        if status=="invalid_input":
            host.emit("notice",text="Введи слово или выражение по-английски, либо пропусти.")
            continue
        if status=="unavailable":
            host.emit("notice",text="Не удалось сохранить повторение. Можно продолжить урок.")
            return status
        if status in ("stale","skipped"):
            return status
        reference=result["reference"]
        feedback=("Верно! "+reference+"." if status=="recalled" else
                  "В этом задании вспоминаем "+reference+". Другой вариант может быть уместным; целевое выражение пока не подтверждено.")
        host.emit("feedback",text=feedback)
        runtime.say(feedback)
        return status
    return "unavailable"
