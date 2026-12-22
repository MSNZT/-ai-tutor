"""Optional native A0/A1/A2/B1/B2/C1 conversation and A0/A1/A2/B1/B2/C1 lexical library.

Conversations do not write grades or course completion. Explicit review
requests may use the same local scheduler as guided lessons.
"""
if __package__:
    from .free_talk import Dialogue,AdaptiveDialogueA0,available
    from .desktop_protocol import SessionControl
    from .guided_lexical_packs import LIBRARY_TITLE,library_groups,load_all_packs
    from .guided_lexical_desktop import run_pack
else:
    from free_talk import Dialogue,AdaptiveDialogueA0,available
    from desktop_protocol import SessionControl
    from guided_lexical_packs import LIBRARY_TITLE,library_groups,load_all_packs
    from guided_lexical_desktop import run_pack

class FreeTalkDesktop:
    def __init__(self,host):
        self.host=host
        self.planner=host.session.guided_planner(host.profile,host.level,host.phase)
        self.course_history=None

    def _safe(self,operation):
        # Repeat only the interrupted presentation/capture. Dialogue state is
        # in memory and already accepted turns are not submitted twice.
        while True:
            try:return operation()
            except SessionControl as exc:
                if exc.reason!="paused":raise
                self.host.port.wait_resume()

    def _select(self,title,prompt,options,task_id):
        h=self.host
        h.emit("lesson",title=title,lines=[],details=[])
        h.emit("task",id=task_id,prompt=prompt,stimulus="",options=options,oral=False,has_audio=False)
        h.status("thinking")
        while True:
            action,text=self._safe(lambda:h.port.ask("free_topic",("answer","stop")))
            if action=="stop":
                return None
            if text in options:
                return text
            h.emit("notice",text="Выбери одну из доступных тем.")

    def _choose(self,topics,library=False):
        titles=[t.title for t in topics]
        if library:
            titles.append(LIBRARY_TITLE)
        choice=self._select("Практика" if library else "Разговорная практика",
                            "Выбери тему разговора или дополнительную лексику." if library else "Выбери знакомую тему.",
                            titles,"task.free_talk.topic")
        if choice==LIBRARY_TITLE and library:
            return LIBRARY_TITLE
        return topics[titles.index(choice)] if choice is not None else None

    def say(self,text):
        self.host.speak(text)

    def capture(self,_step):
        h=self.host
        io=h.io
        if hasattr(io,"set_guided_capture"):
            io.set_guided_capture(False,active=True)
        try:
            return h.raw_capture()
        finally:
            if hasattr(io,"set_guided_capture"):
                io.set_guided_capture(False,active=False)

    def vocabulary_library(self,packs):
        # At most six short blocks per visit. Each has a separate explicit
        # presentation acknowledgement; a session may end at any point.
        for _ in range(6):
            groups=library_groups(self.planner,packs)
            if not groups:
                self.host.emit("notice",text="Все доступные слова уже в личном словаре.")
                return
            phase=self._select(LIBRARY_TITLE,"Выбери пройденный этап.",
                               [g[0] for g in groups],"task.lexical.phase")
            if phase is None:
                return
            _,manager,packs=next(g for g in groups if g[0]==phase)
            # Distinct IDs even when two authored packs have the same title.
            labels=[f"{n+1}. {p['title']} ({len(p['items'])})" for n,p in enumerate(packs)]
            title=self._select(LIBRARY_TITLE,"Выбери небольшой тематический блок.",
                               labels,"task.lexical.library")
            if title is None:
                return
            pack=packs[labels.index(title)]
            lesson={"id":pack["lesson"],"title":pack["title"],"goal":pack["scene"]}
            self._safe(lambda:run_pack(self,manager,lesson,library=True))
            choice=self._select(LIBRARY_TITLE,"Продолжим практику?",
                                ["Ещё один блок","Закончить"],"task.lexical.more")
            if choice!="Ещё один блок":
                return

    def _capture(self):
        h=self.host
        io=h.io
        if hasattr(io,"set_guided_capture"):
            io.set_guided_capture(h.level=="A0",active=True)
        try:
            sample=h.raw_capture(allow_text=True)
        finally:
            if hasattr(io,"set_guided_capture"):
                io.set_guided_capture(False,active=False)
        if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str):
            return None
        text=sample["text"].strip()
        # This is ungraded dialogue. Use the ASR hypothesis as conversation,
        # not verified evidence; memory writes still require actual review.
        if not text or len(text)>1000:
            return None
        reviewed=sample.get("input_mode")=="written" or sample.get("transcript_reviewed") is True
        return text,reviewed

    def _deliver(self,turn):
        h=self.host
        if turn.notice:
            h.emit("notice",text=turn.notice)
            self._safe(lambda:h.speak(turn.notice))
        for line in turn.spoken:
            self._safe(lambda line=line:h.speak(line))

    def _evaluate(self,system,user,schema):
        # Optional semantic routing must not interrupt practice with a
        # provider-error dialog. No raw audio; ASR hypotheses are ungraded.
        h=self.host
        import json
        if __package__:
            from .profile_memory import selected_facts,FACT_CONTEXT_RULE
        else:
            from profile_memory import selected_facts,FACT_CONTEXT_RULE
        # A narrow intent classifier must not be personalized. Optional
        # generative dialogue may use relevant consented facts, never scores.
        payload=json.loads(user)
        if isinstance(payload,dict) and "history" in payload and "learner" in payload:
            if self.course_history is None:
                history=self.planner.pedagogical_memory.lesson_history(None)
                self.course_history={k:v for k,v in history.items() if k not in ("review_targets","current_activity")}
            payload["course_history"]=self.course_history
            system+="\nCourse_history содержит только реально предъявленные и выполненные задания. Используй знакомые конструкции и уместные ссылки на прошлые занятия; не приписывай ученику конкретный ответ или уровень на основании прохождения. Не расширяй разрешённый для этой темы материал, не выдавай практику за проверку, не обещай запись в очередь повторения."
            user=json.dumps(payload,ensure_ascii=False)
            facts=selected_facts(getattr(h,"session",None),getattr(h,"profile",None),str(payload.get("topic",""))+" "+str(payload["learner"]),getattr(h.provider,"reviewer",None))
            if facts:
                payload["personal_facts"]=facts
                user=json.dumps(payload,ensure_ascii=False)
                system+="\n"+FACT_CONTEXT_RULE
        return h.measure("provider",lambda:h.provider.evaluate(system,user,schema))

    def practice(self,topic,answers):
        h=self.host
        self.course_history=None
        h.current_task="task.free_talk."+topic.id
        h.emit("lesson",title=topic.title,lines=["Разговорная практика · без оценки"],details=[])
        h.emit("task",id=h.current_task,prompt=topic.intro,stimulus="",options=[],oral=True,has_audio=False)
        self._safe(lambda:h.speak(topic.intro))
        if h.level in ("A1","A2","B1","B2","C1"):
            if __package__:
                from .free_talk_a1 import DialogueA1,DialogueA2,DialogueB1,DialogueB2,DialogueC1
            else:
                from free_talk_a1 import DialogueA1,DialogueA2,DialogueB1,DialogueB2,DialogueC1
            dialogue={"A1":DialogueA1,"A2":DialogueA2,"B1":DialogueB1,"B2":DialogueB2,"C1":DialogueC1}[h.level](topic)
        else:
            dialogue=Dialogue(topic,answers) if topic.id=="greetings" else AdaptiveDialogueA0(topic,answers)
        self._deliver(dialogue.start())
        empty=0
        # Bound silence, repeated help and unrecognized/off-topic turns.
        for _ in range(22 if h.level=="C1" else 20 if h.level=="B2" else 18 if h.level=="B1" else 14):
            captured=self._safe(self._capture)
            if captured is None:
                empty+=1
                if empty>=3:break
                h.emit("notice",text="Не удалось расслышать ответ. Можно повторить или завершить разговор.")
                continue
            empty=0
            text,reviewed=captured
            if __package__:
                from .profile_memory import memory_turn,learning_memory_request
            else:
                from profile_memory import memory_turn,learning_memory_request
            if learning_memory_request(text):
                # No invented personal fact. A separate practice request
                # is grounded in the completed course activities.
                self._safe(lambda:self.remember_review(text,reviewed,topic))
                continue
            # A review request above may still prompt for confirmation;
            # ordinary free conversation consumes the automatic input now.
            if not reviewed:
                h.automatic_learner_turn(text)
            personal_reply=self._safe(lambda:memory_turn(h,text,reviewed=reviewed))
            if personal_reply is not None:
                self._safe(lambda:h.speak(personal_reply))
                continue
            turn=self._safe(lambda:dialogue.respond(text,self._evaluate))
            self._deliver(turn)
            if turn.finished:break

    def remember_review(self,text,reviewed,topic):
        h=self.host
        if __package__:
            from .guided_tutor import TutorContext,contextual_support
        else:
            from guided_tutor import TutorContext,contextual_support
        context=TutorContext()
        context.lesson_history=self.planner.pedagogical_memory.lesson_history(None)
        evaluate=self._evaluate if callable(getattr(h.provider,"evaluate",None)) else None
        support=contextual_support(evaluate,lesson={"title":topic.title,"goal":topic.intro},
            step={"kind":"conversation","instruction":topic.intro},question=text,context=context,
            level=h.level,provisional_speech=not reviewed)
        target=support.get("review_request")
        if not target:
            h.speak(support.get("reply") or "Уточни, какой пройденный материал хочется повторить.")
            return
        if not reviewed:
            h.status("confirming")
            choice,actual=h.port.ask("confirm",("confirm","discard"),text=text)
            if choice!="confirm" or not isinstance(actual,str) or actual.strip()!=text.strip():
                h.speak("Просьба не сохранена. Можешь сформулировать её ещё раз.")
                return
        if self.planner.adaptation.request_review(None,target["route"],target["step"],confirmed=True):
            self.course_history=None
            h.speak("Хорошо, запомнил просьбу о повторении задания из урока «"+target["lesson"]+"».")
        else:
            h.speak("Пока не удалось привязать просьбу к пройденному заданию.")

    def offer_after_lesson(self,lesson_id):
        """One optional conversation after a matching, completed lesson."""
        choices={"meet":"introduction","age":"personal",
                 "thanks_and_sorry":"request","meet_again":"wellbeing",
                 "yesno":"identity_check","bridge_preferences":"preferences","core_when":"meeting_day",
                 "core_room":"room_objects","core_colours":"object_colours","bridge_cafe":"cafe",
                 "core_people":"people","core_help":"repair"}
        target=choices.get(lesson_id)
        if self.host.level=="A0" and target is None:return False
        lesson=next((l for l in self.planner.plan.lessons if l["id"]==lesson_id),None)
        if lesson is None or not {s["id"] for s in lesson["steps"]}<=self.planner.completed():
            return False
        topics,answers=available(self.planner)
        topic=next((t for t in topics if (t.id==target if self.host.level=="A0" else t.lessons[-1]==lesson_id)),None)
        if topic is None:return False
        h=self.host
        h.emit("notice",text="Хочешь попробовать знакомые фразы в новой ситуации: «"+topic.title+"»? Это разговор без оценки.")
        h.status("thinking")
        action,_=self._safe(lambda:h.port.ask("free_followup",("talk","stop")))
        if action!="talk":return False
        previous=h.current_task
        try:self.practice(topic,answers)
        finally:h.current_task=previous
        return True

    def run(self):
        h=self.host
        status="interrupted"
        try:
            h.status("idle")
            self._safe(lambda:h.port.ask("start",("start",)))
            topics,answers=available(self.planner)
            packs=load_all_packs(self.planner.store.course,level=h.level) if h.level in ("A0","A1","A2","B1","B2","C1") else {}
            library=bool(library_groups(self.planner,packs)) if packs else False
            if not topics and not library:
                h.emit("summary",reason="free_talk_unavailable")
                status="completed"
                return
            topic=self._choose(topics,library=library)
            if topic is None:
                h.emit("summary",reason="free_talk_complete")
                status="completed"
                return
            if topic==LIBRARY_TITLE:
                self.vocabulary_library(packs)
            else:
                self.practice(topic,answers)
            h.emit("summary",reason="free_talk_complete")
            status="completed"
        except SessionControl:
            return
        except Exception:
            status="error"
            raise
        finally:
            try:h.io.close()
            finally:
                h.current_task=None
                h.event("session_end",status)
                h.status("finished")
