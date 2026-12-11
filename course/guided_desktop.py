"""Interactive guided lessons on the existing desktop voice transport.

Only the authored next step can be observed. No LLM-generated assignments,
no translation before modeling, no advance from silence or STT uncertainty.
"""
if __package__:
    from .lesson_planner import LessonPlanner
    from .desktop_protocol import SessionControl
    from .desktop_lesson import speech_intent
else:
    from lesson_planner import LessonPlanner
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
        short=step["kind"]!="personal" and all(len(x.split())==1 for x in step["accept"])
        if hasattr(io,"set_guided_capture"):
            io.set_guided_capture(short)
        try:
            return self.host.raw_capture()
        finally:
            if hasattr(io,"set_guided_capture"):
                io.set_guided_capture(False)
    def step(self,lesson,step):
        h=self.host
        h.current_task="task.guided."+step["id"]
        h.assisted=False
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"model":step["cue"] if step["kind"]=="model" else ""}
        # No model or accepted response on the board during retrieval.
        h.emit("lesson",title=lesson["title"],lines=[step["cue"]] if step["kind"]=="model" else [],details=[])
        h.emit("task",id=h.current_task,prompt=step["instruction"],
               stimulus=step["cue"] if step["kind"]=="respond" else "",options=[],oral=True,has_audio=False)
        self.say(step["instruction"])
        if step["cue"]:
            self.say(step["cue"])
        unsuccessful=0
        empty=0
        questions=0
        while True:
            h.port.checkpoint()
            sample=self.capture(step)
            if not sample:
                empty+=1
                if empty>=3:
                    h.emit("notice",text="Не удалось получить ответ. Этот шаг сохранён. Начни занятие снова, когда будешь готов.")
                    return False
                h.emit("notice",text="Не расслышал. Я слушаю ещё раз.")
                continue
            empty=0
            text=sample.get("text","")
            if speech_intent(text)=="skip":
                h.emit("notice",text="Остановимся на этом шаге. Следующий урок не откроется, пока он не пройден.")
                return False
            # Only explicit help markers, not every Cyrillic ASR result.
            # A short word transcribed as «ай» is recognition ambiguity.
            if speech_intent(text)=="help" or "?" in text and any("а"<=c.lower()<="я" for c in text):
                questions+=1
                if questions>=6:
                    self.say("Давай сохраним этот шаг и вернёмся к нему позже.")
                    return False
                h.help(text)
                if step["kind"]=="model":
                    self.say(step["cue"])
                else:
                    # Retrieval assistance is explicitly guided; repeat the
                    # already taught phrase, not an independent test answer.
                    self.say("Вспомним образец: "+step["accept"][0]+". Попробуй сказать его.")
                continue
            if self.planner.observe(step["id"],transcript=text,confirmed=sample.get("confirmed",False)):
                done=self.planner.next()
                h.emit("guided_progress",completed=done["completed_steps"],total=done["total_steps"])
                h.emit("feedback",text="Фраза распознана. Продолжаем.")
                return True
            unsuccessful+=1
            h.emit("notice",text="Распознал другую фразу. Возможно, я неверно расслышал тебя; это не оценка произношения.")
            if unsuccessful>=2:
                self.say("Не будем повторять бесконечно. Вернёмся к этой фразе позже.")
                return False
            if step["kind"]=="personal":
                self.say("Начни с "+step["accept"][0]+", затем скажи своё имя.")
            else:
                self.say("Послушай образец ещё раз: "+step["accept"][0]+". Повтори за мной.")
    def run(self):
        h=self.host
        intro_for=None
        h.status("idle")
        try:
            h.ask("start",("start",))
            while True:
                h.port.checkpoint()
                action=self.planner.next()
                if action["action"]=="guided_route_complete":
                    self.say("Ты прошёл подготовленные уроки знакомства. Это не экзамен; следующие уроки ещё проверяются.")
                    h.emit("summary",reason="guided_route_complete")
                    return
                lesson,step=action["lesson"],action["step"]
                h.emit("guided_progress",completed=action["completed_steps"],total=action["total_steps"],
                       lesson_completed=action["lesson_completed_steps"],lesson_total=action["lesson_total_steps"])
                if intro_for is not None and intro_for!=lesson["id"]:
                    self.say("Отлично, на сегодня закончим. В следующий раз — "+lesson["title"]+".")
                    h.emit("summary",reason="guided_lesson_complete")
                    return
                try:
                    if intro_for is None:
                        intro_for=lesson["id"]
                        h.emit("lesson",title=lesson["title"],lines=[lesson["goal"]],details=[])
                        if action["lesson_completed_steps"]:
                            self.say("Привет! Рад снова видеть тебя. Продолжим: "+lesson["goal"]+".")
                        else:
                            self.say(lesson["intro"])
                    if not self.step(lesson,step):
                        h.emit("summary",reason="guided_step_pending")
                        return
                except SessionControl as exc:
                    if exc.reason=="finished":
                        return
                    h.port.wait_resume()
                    h.status("thinking")
        except SessionControl:
            return
        finally:
            h.io.close()
            h.event("session_end","completed")
            h.status("finished")
