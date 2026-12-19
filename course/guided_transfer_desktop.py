"""Reuse the existing lesson board and local TTS for optional phase transfer."""
if __package__:
    from .guided_transfer import GuidedTransfer,public_task,AUDIO_KINDS
    from .guided_option_order import displayed_options
else:
    from guided_transfer import GuidedTransfer,public_task,AUDIO_KINDS
    from guided_option_order import displayed_options

def run_transfer(runtime,planner,*,selected=False):
    host=runtime.host
    transfer=GuidedTransfer(planner)
    if not transfer.pending():
        return False
    if not selected:
        host.emit("lesson",title="Практика после этапа",lines=[],details=[])
        host.emit("task",id="task.transfer.offer",prompt="Хочешь применить изученное в новой ситуации?",
                  stimulus="Дополнительная практика · без оценки уровня",options=["Начать","Позже","Пропустить блок"],oral=False,has_audio=False)
        runtime.say("Хочешь немного попрактиковаться на новом материале? Можно начать сейчас, вернуться позже или пропустить весь блок.")
        host.status("thinking")
        action,text=host.port.ask("answer",("answer","skip"))
        if action=="skip" or text=="Позже":
            return True
        if text=="Пропустить блок":
            transfer.skip_all()
            return True
        if text!="Начать":
            return True
    while True:
        task=transfer.offer()
        if task is None:
            break
        public=public_task(task)
        host.current_task="task.transfer."+task["id"]
        host.emit("lesson",title="Применяем изученное",lines=[],details=[])
        host.emit("task",id=host.current_task,prompt=public["instruction"],stimulus=public["stimulus"],
                  options=displayed_options(planner.plan.level,task["id"],public["options"]),
                  oral=False,has_audio=task["kind"] in AUDIO_KINDS)
        runtime.say(public["instruction"])
        if task["kind"] in AUDIO_KINDS:
            runtime.play_hidden({"cue":task["audio"]})
        if not transfer.presented(task["id"]):
            return True
        actions=("answer","skip","replay") if task["kind"] in AUDIO_KINDS else ("answer","skip")
        for _ in range(10):
            host.status("thinking")
            # Written input must not use the three-second hands-free timeout.
            action,text=host.port.ask("answer",actions)
            if action=="replay" and task["kind"] in AUDIO_KINDS:
                runtime.play_hidden({"cue":task["audio"]})
                if not transfer.presented(task["id"]):
                    return True
                continue
            result=transfer.resolve(task["id"],answer=text if action=="answer" else None,
                                    skip=action=="skip",evaluate=host.evaluate)
            status=result["status"]
            if status=="invalid_input":
                if result.get("reason")=="word_range":
                    notice=(f"Сейчас {result['word_count']} слов. Для этого задания нужно "
                            f"от {result['min_words']} до {result['max_words']} слов. "
                            "Можно дополнить или сократить текст и отправить снова.")
                elif result.get("reason")=="source_copy":
                    notice="Попробуй объяснить смысл своими словами. Короткую цитату можно добавить как подтверждение."
                elif result.get("reason")=="length":
                    notice=f"Текст превышает допустимые {result['max_chars']} символов. Сократи его и отправь снова."
                else:
                    notice=("Ответь коротко по-русски или по-английски." if task["kind"]=="listening_open" else
                            "Введи ответ по-английски или выбери один из вариантов.")
                host.emit("notice",text=notice)
                continue
            if status=="unavailable":
                host.emit("notice",text="Пока не удалось проверить ответ. Можно повторить отправку или пропустить.")
                continue
            if status=="stale":
                return True
            if status=="skipped":
                break
            if task["kind"]=="listening":
                feedback=("Верно! " if status=="demonstrated" else "Не совсем. ")+result["feedback"]
            elif task["kind"]=="listening_open":
                feedback=("Хорошо! Ты передал необходимые сведения из записи." if status=="demonstrated"
                          else "Послушаем внимательнее в следующий раз. "+" ".join(result["missing"])+" "+task["review_tip"])
            elif task["kind"]=="reading":
                feedback=("Хорошо! Ты понял основные мысли текста и обосновал ответ." if status=="demonstrated"
                          else "Давай вернёмся к тексту. "+" ".join(result["missing"])+" "+task["review_tip"])
            else:
                feedback=("Хорошо! Ты передал все нужные сведения." if status=="demonstrated"
                          else "Давай уточним несколько моментов. "+" ".join(result["missing"])+" "+task["review_tip"])
            host.emit("feedback",text=feedback)
            runtime.say(feedback)
            break
        else:
            # Leave the optional task pending; the next phase can continue.
            return True
    host.current_task=None
    return True
