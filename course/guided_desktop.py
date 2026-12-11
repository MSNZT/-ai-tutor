"""Interactive guided lessons on the existing desktop voice transport.

Only the authored next step can be observed. No LLM-generated assignments,
no translation before modeling, no advance from silence or STT uncertainty.
"""
if __package__:
    from .lesson_planner import LessonPlanner,input_mode
    from .desktop_protocol import SessionControl
    from .desktop_lesson import speech_intent
else:
    from lesson_planner import LessonPlanner,input_mode
    from desktop_protocol import SessionControl
    from desktop_lesson import speech_intent

class GuidedDesktopLesson:
    def __init__(self,host):
        self.host=host
        self.planner=host.session.guided_planner(host.profile,host.level,host.phase)
    def say(self,text):
        self.host.speak(text)
    def capture(self,step):
        io=self.host.io
        # Context selects an STT policy, never inserts the expected answer.
        short=(self.host.level=="A0" if step["kind"]=="conversation" else step["kind"]!="personal" and any(len(x.split())==1 for x in step["accept"]))
        if hasattr(io,"set_guided_capture"):
            io.set_guided_capture(short,active=True)
        try:
            return self.host.raw_capture()
        finally:
            if hasattr(io,"set_guided_capture"):
                io.set_guided_capture(False,active=False)
    def prompt(self,step):
        self.say(step["instruction"])
        if step["cue"]:
            self.say(step["cue"])

    def scaffold(self,step):
        """Re-teach a known expression, then restore the original situation.

        A personal slot is not a complete utterance; use a previously taught
        full example, never invent a learner name or ask for an empty prefix.
        """
        if step["kind"]=="personal":
            example=self.planner.plan.personal_example(step)
            self.say("Вспомни пример: "+example+" Вместо имени в примере скажи своё имя.")
        elif step["kind"]=="model":
            self.say("Послушай и повтори за мной.")
            self.say(step["cue"])
            return
        else:
            self.say("Вспомним знакомую фразу.")
            self.say(step["accept"][0])
        self.prompt(step)

    def pending(self,text):
        self.host.emit("notice",text=text)
        self.host.event("guided_step","pending")
        return False

    def play_hidden(self,step):
        # TTS is formative here. Do not send the answer to the tutor
        # transcript, board, provider or local report.
        h=self.host
        h.port.checkpoint()
        h.io.speak(step["cue"])
        h.port.checkpoint()

    def complete_step(self,step,feedback="Готово. Продолжаем."):
        h=self.host
        h.event("guided_step","completed",assisted=h.assisted)
        done=self.planner.next()
        h.emit("guided_progress",completed=done["completed_steps"],total=done["total_steps"],deferred=done.get("deferred_steps",0))
        h.emit("feedback",text=feedback)
        if step.get("reply"):
            self.say(step["reply"])
        return True

    def board_step(self,lesson,step):
        h=self.host
        kind=step["kind"]
        mode=input_mode(step)
        h.current_task="task.guided."+step["id"]
        h.assisted=False
        h.event("guided_step","presented")
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":kind,
                   "stimulus":step["stimulus"]}
        h.emit("lesson",title=lesson["title"],lines=[step["stimulus"]] if kind=="study" else [],details=[])
        if kind!="study":
            h.emit("task",id=h.current_task,prompt=step["instruction"],
                   stimulus=step["stimulus"],options=step.get("options",[]),
                   oral=False,has_audio=bool(step["cue"]))
        self.say(step["instruction"])
        if step["cue"]:
            self.play_hidden(step)
        actions=(("continue","question") if kind=="study" else ("answer","question","skip")) + (("replay",) if step["cue"] else ())
        for _ in range(10):
            # Do not let hands-free timeouts replace a written response.
            h.status("thinking")
            action,value=h.ask("teaching" if kind=="study" else "guided_answer",actions)
            if action=="question":
                h.assisted=True
                h.question()
                continue
            if action=="replay":
                self.play_hidden(step)
                continue
            if action=="skip":
                return self.pending("Этот шаг сохранён. Продолжим с него в следующий раз.")
            answer="continue" if action=="continue" else value
            if action in ("answer","continue") and self.planner.observe(step["id"],transcript=answer,confirmed=True,source=mode,assisted=h.assisted):
                return self.complete_step(step)
            h.assisted=True
            h.emit("notice",text=step["hint"])
            self.say(step["hint"])
        return self.pending("Сделаем паузу. Этот шаг сохранён.")

    def review_mismatch(self,step,sample):
        """Review the actual ASR output, never suggest an expected transcript."""
        if sample.get("transcript_reviewed") is not False or self.planner.plan.matches(step,sample["text"]):
            return sample["text"]
        h=self.host
        h.emit("notice",text="Проверь, правильно ли я расслышал твою реплику. Исправь только расшифровку, если нужно.")
        h.status("confirming")
        action,text=h.port.ask("confirm",("confirm","discard"),text=sample["text"])
        if action=="confirm" and text.strip():
            sample["transcript_reviewed"]=True
            return text.strip()
        return None

    def conversation_step(self,lesson,step):
        if __package__:
            from .guided_conversation import public_turns
            from .voice_practice import role_reply
        else:
            from guided_conversation import public_turns
            from voice_practice import role_reply
        h=self.host
        h.current_task="task.guided."+step["id"]
        h.assisted=False
        h.event("guided_step","presented")
        task=h.store.course.public_task(step["target"],step["task_id"])
        task={**task,"guided_goal":step["instruction"]}
        stimulus=task.get("stimulus","")
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":"conversation","stimulus":stimulus}
        h.emit("lesson",title=lesson["title"],lines=[],details=[])
        h.emit("task",id=h.current_task,prompt=step["instruction"],stimulus=stimulus,options=[],oral=True,has_audio=False)
        self.say(step["instruction"])
        turns=[]
        reviews=[]
        fixed=step["cues"]
        role=None if fixed else h.store.role_for_task(step["task_id"])
        # Teacher supplies the context, never a new random assignment.
        for index in range(step["max_turns"]):
            if fixed:
                cue=fixed[index]
            else:
                try:
                    reply=role_reply(h.evaluate,task,role,public_turns(turns),level=h.level,
                                    min_learner_turns=step["min_turns"],max_learner_turns=step["max_turns"])
                except Exception:
                    return self.pending("Не удалось продолжить диалог. Попробуем позже.")
                if reply["status"]=="finish":
                    if reply["reply"].strip():
                        self.say(reply["reply"])
                    break
                cue=reply["reply"]
            h.context["dialogue_cue"]=cue
            self.say(cue)
            for _ in range(5):
                h.port.checkpoint()
                sample=self.capture(step)
                if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str) or not sample["text"].strip():
                    h.emit("notice",text="Не получил подтверждённую реплику. Попробуй ещё раз.")
                    continue
                # Open responses have no exact matcher; review any automatic
                # transcript before submitting it to the rubric judge.
                text=self.review_mismatch(step,sample)
                if text is None:
                    continue
                if len(text)>1000:
                    h.emit("notice",text="Реплика слишком длинная для одного хода. Раздели её на части.")
                    continue
                intent=speech_intent(text)
                russian=any("а"<=c.lower()<="я" or c.lower()=="ё" for c in text)
                if intent=="skip":
                    return self.pending("Диалог сохранён как незавершённый. В следующий раз начнём его сначала.")
                if intent=="replay":
                    self.say(cue)
                    continue
                if intent=="help" and (russian or h.level=="A0"):
                    h.assisted=True
                    h.help(text)
                    self.say(step["hint"])
                    self.say(cue)
                    continue
                reviews.append(sample.get("transcript_reviewed"))
                turns.extend(({"role":"interlocutor","text":cue},
                              {"role":"learner","text":text,"confirmed":True}))
                break
            else:
                return self.pending("Не удалось получить реплику. Диалог пока не завершён.")
        try:
            reviewed=True if reviews and all(v is True for v in reviews) else False if any(v is False for v in reviews) else None
            result=self.planner.observe_conversation(step["id"],turns=turns,evaluate=h.evaluate,
                                                     assisted=h.assisted,transcript_reviewed=reviewed)
        except (ValueError,KeyError):
            return self.pending("Не удалось проверить результат диалога. Шаг не засчитан.")
        feedback=result["feedback_ru"]
        if result["accepted"]:
            if step["closing"]:
                self.say(step["closing"])
            return self.complete_step(step,feedback)
        h.emit("feedback",text=feedback)
        self.say(feedback)
        return self.pending("Цель диалога пока не подтверждена. Вернёмся к этой ситуации позже.")

    def step(self,lesson,step):
        if step["kind"]=="conversation":
            return self.conversation_step(lesson,step)
        if input_mode(step)!="speech":
            return self.board_step(lesson,step)
        h=self.host
        h.current_task="task.guided."+step["id"]
        h.assisted=False
        h.event("guided_step","presented")
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":step["kind"],
                   "model":step["cue"] if step["kind"]=="model" else "",
                   "dialogue_cue":step["cue"] if step["kind"] in ("respond","personal") else ""}
        # No model or accepted response on the board during retrieval.
        h.emit("lesson",title=lesson["title"],lines=[step["cue"]] if step["kind"]=="model" else [],details=[])
        h.emit("task",id=h.current_task,prompt=step["instruction"],
               stimulus=step["cue"] if step["kind"] in ("respond","personal") else "",options=[],oral=True,has_audio=False)
        self.prompt(step)
        unsuccessful=0
        empty=0
        questions=0
        for _ in range(10):
            h.port.checkpoint()
            sample=self.capture(step)
            if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str) or not sample["text"].strip():
                empty+=1
                if empty>=3:
                    return self.pending("Не удалось получить подтверждённый ответ. Этот шаг сохранён. Начни занятие снова, когда будешь готов.")
                h.emit("notice",text="Не получил подтверждённую реплику. Я слушаю ещё раз.")
                continue
            empty=0
            text=self.review_mismatch(step,sample)
            if text is None:
                continue
            # Exact taught answers take precedence over command words.
            # E.g. Yes and Okay are legitimate course responses.
            if self.planner.plan.matches(step,text) and self.planner.observe(step["id"],transcript=text,confirmed=True,assisted=h.assisted,
                                                                        transcript_reviewed=sample.get("transcript_reviewed")):
                h.event("guided_step","completed",assisted=h.assisted)
                done=self.planner.next()
                h.emit("guided_progress",completed=done["completed_steps"],total=done["total_steps"],deferred=done.get("deferred_steps",0))
                h.emit("feedback",text="Фраза распознана. Продолжаем.")
                if step.get("reply"):
                    self.say(step["reply"])
                return True
            intent=speech_intent(text)
            if intent=="skip":
                return self.pending("Остановимся на этом шаге. В следующий раз продолжим с него.")
            if intent=="replay":
                self.prompt(step)
                continue
            if intent=="help" or "?" in text and any("а"<=c.lower()<="я" for c in text):
                questions+=1
                if questions>=6:
                    self.say("Давай сохраним этот шаг и вернёмся к нему позже.")
                    return self.pending("Шаг сохранён.")
                h.assisted=True
                lowered=text.casefold()
                instruction_question=any(marker in lowered for marker in (
                    "что мне","что нужно","что делать","не знаю","не понял","не понима","повтори",
                    "i don't know","i do not know","i don't understand"))
                if instruction_question:
                    if step["kind"]=="model":
                        self.say("Просто повтори фразу за мной. Ничего придумывать или переводить не нужно.")
                        self.say(step["cue"])
                    else:
                        self.scaffold(step)
                else:
                    # An actual grammar/meaning question deserves an answer,
                    # not an unsolicited reveal of the target response.
                    h.help(text)
                    self.prompt(step)
                continue
            if intent=="continue":
                self.say("Сначала попробуй ответить на этот вопрос или повторить фразу.")
                self.prompt(step)
                continue
            unsuccessful+=1
            h.emit("notice",text="Распознал другую фразу. Возможно, я неверно расслышал тебя; это не оценка произношения.")
            if unsuccessful>=2:
                self.say("Не будем повторять бесконечно. Вернёмся к этой фразе позже.")
                return self.pending("Шаг сохранён.")
            h.assisted=True
            self.scaffold(step)
        return self.pending("Сделаем паузу. В следующий раз продолжим с этого шага.")

    def run(self):
        h=self.host
        intro_for=None
        final_status="interrupted"
        h.status("idle")
        try:
            while True:
                try:
                    h.ask("start",("start",))
                    break
                except SessionControl as exc:
                    if exc.reason=="finished":
                        return
                    h.port.wait_resume()
            while True:
                try:
                    h.port.checkpoint()
                    action=self.planner.next()
                    if action["action"]=="guided_route_complete":
                        h.current_task=None
                        if intro_for is not None:
                            previous=next(l for l in self.planner.plan.lessons if l["id"]==intro_for)
                            self.say("На сегодня закончим. Мы потренировали: "+previous["goal"]+".")
                        if action.get("next_phase_title"):
                            self.say("Этот этап закончен. В следующий раз — "+action["next_phase_title"]+".")
                        else:
                            self.say("Ты прошёл подготовленный учебный маршрут. Это не экзамен и не подтверждение уровня; следующие уроки ещё проверяются.")
                        h.emit("summary",reason="guided_route_complete")
                        final_status="completed"
                        return
                    lesson,step=action["lesson"],action["step"]
                    h.emit("guided_progress",completed=action["completed_steps"],total=action["total_steps"],
                           lesson_completed=action["lesson_completed_steps"],lesson_total=action["lesson_total_steps"],
                           deferred=action.get("deferred_steps",0))
                    if intro_for is not None and intro_for!=lesson["id"]:
                        h.current_task=None
                        previous=next(l for l in self.planner.plan.lessons if l["id"]==intro_for)
                        self.say("На сегодня закончим. Мы потренировали: "+previous["goal"]+". В следующий раз — "+lesson["title"]+".")
                        h.emit("summary",reason="guided_lesson_complete")
                        final_status="completed"
                        return
                    if intro_for is None:
                        h.current_task=None
                        h.emit("lesson",title=lesson["title"],lines=[lesson["goal"]],details=[])
                        if action["lesson_completed_steps"]:
                            self.say("Привет! Рад снова видеть тебя. Продолжим: "+lesson["goal"]+".")
                        else:
                            self.say(lesson["intro"])
                        intro_for=lesson["id"]
                    if action.get("revisiting_deferred"):
                        self.say("Вернёмся к заданию, которое отложили.")
                    if not self.step(lesson,step):
                        # Only an explicit learner choice may postpone practice.
                        # Teaching steps and the final recovery queue remain
                        # required before opening the next lesson.
                        pending=self.planner.next()
                        if pending["action"]=="guided_step" and pending["step"]["id"]==step["id"] and pending.get("can_defer"):
                            h.status("thinking")
                            choice,_=h.ask("guided_recovery",("defer","stop"))
                            if choice=="defer" and self.planner.defer(step["id"]):
                                self.say("Отложим это задание до конца текущего урока. Пока продолжим.")
                                h.emit("guided_progress",completed=pending["completed_steps"],total=pending["total_steps"],
                                       deferred=len(self.planner.deferred()))
                                continue
                        h.emit("summary",reason="guided_step_pending")
                        final_status="pending"
                        return
                except SessionControl as exc:
                    if exc.reason=="finished":
                        return
                    h.port.wait_resume()
                    h.status("thinking")
        except SessionControl:
            return
        except Exception:
            final_status="error"
            raise
        finally:
            try:
                h.io.close()
            finally:
                h.current_task=None
                h.event("session_end",final_status)
                h.status("finished")
