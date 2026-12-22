"""Interactive guided lessons on the existing desktop voice transport.

Only the authored next step can be observed. No LLM-generated assignments,
no translation before modeling, no advance from silence or STT uncertainty.
"""
if __package__:
    from .lesson_planner import input_mode,spoken_equivalent
    from .short_transcript import spelling_task,short_model_phrase,reordered_imitation
    from .guided_tutor import equivalent_model,form_focused,decide,TutorContext,route_turn,plain_help,practice_examples,practice_matches,contextual_support,flexible_response,role_language_intent,explicit_language_question
    from .desktop_protocol import SessionControl
    from .tutor_scope import input_issue,possible_dialogue_request
    from .desktop_lesson import speech_intent,help_kind,russian_turn
    from .guided_boards import load_boards,board_for_step,public_visual,public_assembly,assembly_result
    from .guided_form_errors import classify as classify_form_error, feedback as form_error_feedback
    from .guided_presentation import load_presentation,load_lesson_summaries,lesson_closing,introduction,success_feedback,load_step_presentation,presented_step,spoken_prompt_parts,retry_feedback,board_retry_feedback,requested_negative_feedback
else:
    from lesson_planner import input_mode,spoken_equivalent
    from short_transcript import spelling_task,short_model_phrase,reordered_imitation
    from guided_tutor import equivalent_model,form_focused,decide,TutorContext,route_turn,plain_help,practice_examples,practice_matches,contextual_support,flexible_response,role_language_intent,explicit_language_question
    from desktop_protocol import SessionControl
    from tutor_scope import input_issue,possible_dialogue_request
    from desktop_lesson import speech_intent,help_kind,russian_turn
    from guided_boards import load_boards,board_for_step,public_visual,public_assembly,assembly_result
    from guided_form_errors import classify as classify_form_error, feedback as form_error_feedback
    from guided_presentation import load_presentation,load_lesson_summaries,lesson_closing,introduction,success_feedback,load_step_presentation,presented_step,spoken_prompt_parts,retry_feedback,board_retry_feedback,requested_negative_feedback

class GuidedDesktopLesson:
    replay=False

    def __init__(self,host):
        self.host=host
        self.replay=bool(getattr(host,"replay_lesson",None))
        if self.replay:
            # Bridge uses a new disposable database and profile. Never
            # reset or truncate the student's real learning state.
            if __package__:
                from .lesson_planner import LessonPlanner
            else:
                from lesson_planner import LessonPlanner
            self.planner=LessonPlanner(host.session.practice,host.profile,level=host.level,phase=host.phase,
                                       replay_lesson=host.replay_lesson)
        else:
            self.planner=host.session.guided_planner(host.profile,host.level,host.phase)
        self.presentation=load_presentation(self.planner.store.course.package.root)
        self.lesson_summaries=load_lesson_summaries(self.planner.store.course.package.root)
        self.step_presentation=load_step_presentation(self.planner.store.course.package.root)
        self.boards=load_boards(self.planner.store.course.package.root)
        self.tutor_context=TutorContext()
        self.phonetic_reminders=set()
        self.acoustic_unavailable_notified=False
        self.lexical_packs=None
        self.lexical_catchup=None
        self.lexical_recall=None
        self.opening_review_offered=False
        if not self.replay and host.level in ("A0","A1","A2","B1","B2","C1"):
            if __package__:
                from .guided_lexical_packs import GuidedLexicalPacks
            else:
                from guided_lexical_packs import GuidedLexicalPacks
            self.lexical_packs=GuidedLexicalPacks(self.planner,after_lesson=host.level=="A0")

    def begin_step(self,step_id):
        """Resume the original task, never an old clarification or example."""
        context=self.tutor_context
        context.begin(step_id)
        memory=self.planner.pedagogical_memory
        saved=memory.load(step_id)
        for key,value in saved.items():
            setattr(context,key,max(getattr(context,key),value))
        context.prior_learning={}
        self.learning_loaded=False

    def ensure_learning(self,step_id):
        # Exact answers and navigation do not need a history query.
        memory=self.planner.pedagogical_memory
        if not self.learning_loaded:
            self.tutor_context.prior_learning=memory.relevant_history(step_id)
            history=memory.lesson_history(step_id)
            self.tutor_context.lesson_history=history if isinstance(history,dict) else {}
            if self.replay:
                self.tutor_context.lesson_history.pop("review_targets",None)
            self.learning_loaded=True
        # The student may have made a verified error after the previous
        # question on this same step. Keep that compact evidence fresh.
        errors=memory.form_error_context(step_id)
        if isinstance(errors,list) and errors:
            self.tutor_context.prior_learning["form_errors"]=errors
        else:
            self.tutor_context.prior_learning.pop("form_errors",None)

    def remember_context(self):
        context=self.tutor_context
        self.planner.pedagogical_memory.save(
            context.step_id,assisted=context.assisted,attempts=context.attempts,
            help_turns=context.help_turns,failed_attempts=context.failed_attempts,
            clarification_turns=context.clarification_turns,practice_count=context.practice_count)

    def mark_assisted(self):
        self.host.assisted=self.tutor_context.assisted=True
        # Commit before playing any helpful content, including a replay.
        self.remember_context()

    def say(self,text):
        self.host.speak(text)
        self.tutor_context.add("tutor",text)

    def review_at_opening(self,lesson_id):
        # Recovery first, then the vetted bank, then routine spaced practice.
        # Both schedulers share one persistent opening slot.
        self.opening_review_offered=False
        adaptive=self.planner.adaptation.offer(lesson_id,urgent_only=True)
        if adaptive is not None:
            self.opening_review_offered=True
            return self.adaptive_review(adaptive)
        card=self.planner.review.offer(lesson_id)
        if card is None:
            adaptive=self.planner.adaptation.offer(lesson_id)
            self.opening_review_offered=adaptive is not None
            return True if adaptive is None else self.adaptive_review(adaptive)
        self.opening_review_offered=True
        h=self.host
        h.current_task=card["task"]
        h.emit("task",id=card["task"],prompt=card["instruction"],stimulus=card["prompt"],
               options=card["options"],oral=False,has_audio=False)
        self.say(card["instruction"])
        while True:
            h.status("thinking")
            action,text=h.ask("guided_answer",("answer","skip"))
            if action=="skip":
                result=self.planner.review.resolve(card["lesson"],card["task"],skip=True)
            else:
                result=self.planner.review.resolve(card["lesson"],card["task"],answer=text)
            if result=="invalid_input":
                h.emit("notice",text="Введи выражение или пропусти повторение.")
                continue
            if result in ("recalled","needs_review"):
                feedback=("Верно!" if result=="recalled" else
                          "Вернёмся к этому выражению позже. А сейчас продолжим урок.")
                h.feedback(feedback)
            h.current_task=None
            return result!="stale"
    def adaptive_review(self,card):
        h=self.host
        adaptation=self.planner.adaptation
        review_plan,lesson,authored=adaptation.exercise_context(card)
        step=presented_step(self.step_presentation,authored)
        speech=card["input"]=="speech"
        h.current_task="task."+card["task"]
        h.emit("task",id=card["task"],prompt=step["instruction"],stimulus=card["prompt"],
               options=card["options"],oral=speech,has_audio=card["has_audio"])
        self.say("Короткое повторение знакомого материала. Его можно пропустить.")
        explanation=""
        if speech:
            h.status("thinking")
            action,_=h.port.ask("retry",("retry","skip"))
            if action=="skip":
                result=adaptation.resolve(card,skip=True)
            else:
                self.prompt(step)
                result="unavailable"
                for _ in range(3):
                    sample=self.capture(step)
                    if (not sample or sample.get("confirmed") is not True
                            or not isinstance(sample.get("text"),str) or not sample["text"].strip()):
                        result=adaptation.resolve(card,unavailable=True)
                        break
                    text=self.review_mismatch(step,sample,plan=review_plan,review=True)
                    if text is None:
                        result=adaptation.resolve(card,unavailable=True)
                        break
                    issue=input_issue(text)
                    if issue and not review_plan.matches(step,text):
                        result=adaptation.resolve(card,unavailable=True)
                        explanation=issue
                        break
                    if review_plan.matches(step,text):
                        result=adaptation.resolve(card,answer=text,confirmed=True,
                                                  transcript_reviewed=sample.get("transcript_reviewed"))
                        break
                    if requested_negative_feedback(step,text):
                        result=adaptation.resolve(card,unavailable=True)
                        explanation="По смыслу всё правильно. Проверку именно сокращения isn't пока перенесём."
                        break
                    intent=speech_intent(text)
                    role_answer=role_language_intent(step,text)
                    if intent=="replay" and not role_answer:
                        if not adaptation.mark_assisted(card):
                            result="stale"
                            break
                        self.prompt(step)
                        continue
                    if intent in ("skip","continue"):
                        result=adaptation.resolve(card,skip=True)
                        break
                    if (intent=="help" and not role_answer) or russian_turn(text):
                        # Optional review is retrieval, not a blocking test.
                        # Close it without a negative rating before explaining.
                        result=adaptation.resolve(card,skip=True)
                        if result=="skipped":
                            evaluate=h.evaluate if callable(getattr(h.provider,"evaluate",None)) else None
                            support=contextual_support(evaluate,lesson=lesson,step=step,question=text,
                                                       context=TutorContext(),level=review_plan.level,
                                                       dialogue_cue=step.get("cue",""))
                            explanation=support["reply"]
                            if support["next_action"]=="replay":
                                explanation+=" "+step["cue"]
                        break
                    if flexible_response(step):
                        # A natural alternative may fulfil the communicative
                        # intent without demonstrating the exact scheduled skill.
                        # Do not silently mark it wrong or award recall on LLM alone.
                        decision=None
                        if sample.get("transcript_reviewed") is True and callable(getattr(h.provider,"evaluate",None)):
                            decision=decide(h.evaluate,lesson=lesson,step=step,text=text,history=[],
                                            level=review_plan.level,context=TutorContext())
                        if decision and decision["action"]=="correct":
                            result=adaptation.resolve(card,answer=text,confirmed=True,transcript_reviewed=True)
                            explanation=decision["reply"]
                        else:
                            result=adaptation.resolve(card,unavailable=True)
                            if decision and decision["action"]=="accept":
                                explanation="Так тоже можно сказать. Именно этот навык пока не удалось проверить."
                            elif decision and decision["action"] in ("help","aside","clarify"):
                                explanation=decision["reply"]
                        break
                    result=adaptation.resolve(card,answer=text,confirmed=True,
                                              transcript_reviewed=sample.get("transcript_reviewed"))
                    if result=="needs_review" and sample.get("transcript_reviewed") is True:
                        category=classify_form_error(step,text)
                        explanation=form_error_feedback(category,step) if category else ""
                    break
                else:
                    result=adaptation.resolve(card,unavailable=True)
        else:
            self.say(step["instruction"])
            if card["has_audio"]:
                self.play_hidden(step)
            assisted=False
            result="invalid_input"
            for _ in range(5):
                h.status("thinking")
                actions=("answer","skip")+(("replay",) if card["has_audio"] else ())
                action,text=h.ask("guided_answer",actions)
                if action=="replay":
                    if not adaptation.mark_assisted(card):
                        result="stale"
                        break
                    assisted=True
                    self.play_hidden(step)
                    continue
                result=adaptation.resolve(card,skip=True) if action=="skip" else adaptation.resolve(
                    card,answer=text,confirmed=True,assisted=assisted)
                if result!="invalid_input":
                    break
            if result=="invalid_input":
                result=adaptation.resolve(card,unavailable=True)
        feedback={"recalled":"Верно! Продолжаем урок.",
                  "recalled_assisted":"Хорошо, с подсказкой или повтором получилось.",
                  "needs_review":"Ещё потренируем это позже. Сейчас продолжим.",
                  "unavailable":"Не удалось надёжно проверить ответ. Продолжаем без оценки."}
        if explanation:
            h.feedback(explanation)
        if result in feedback and not (explanation and result in ("unavailable","needs_review")):
            h.feedback(feedback[result])
        h.current_task=None
        return result!="stale"

    def capture(self,step,*,interactive=False):
        io=self.host.io
        # Context selects an STT policy, never inserts the expected answer.
        short=(self.host.level=="A0" if step["kind"]=="conversation" else step["kind"]!="personal" and any(len(x.split())==1 for x in step["accept"]))
        if hasattr(io,"set_guided_capture"):
            io.set_guided_capture(short,active=True)
        if hasattr(io,"set_guided_spelling"):
            io.set_guided_spelling(spelling_task(step))
        try:
            if interactive:
                prefetch=getattr(io,"prefetch",None)
                if prefetch is not None:
                    if __package__:
                        from .guided_presentation import upcoming_speech
                    else:
                        from guided_presentation import upcoming_speech
                    prefetch(upcoming_speech(self.planner.plan,self.step_presentation,step["id"]))
                return self.host.raw_capture(
                    allow_text=self.planner.can_rehearse_in_writing(step) and not self.tutor_context.practice_model,
                    allow_question=True)
            return self.host.raw_capture()
        finally:
            if hasattr(io,"set_guided_spelling"):
                io.set_guided_spelling(False)
            if hasattr(io,"set_guided_capture"):
                io.set_guided_capture(False,active=False)
    def prompt(self,step):
        for part in spoken_prompt_parts(step):
            self.say(part)

    def return_to_task(self,step):
        """The board still shows the instruction; resume a conversation naturally."""
        if step.get("cue_order")=="before_instruction":
            self.prompt(step)
        elif step["kind"] in ("respond","personal") and step["cue"]:
            self.say(step["cue"])
        else:
            self.prompt(step)

    def teaching_move(self,step,decision):
        """Apply one validated pedagogical action without changing task order."""
        move=self.tutor_context.follow_up(decision)
        self.remember_context()
        if move=="resume":
            # Bound clarification detours; return to the original task, not
            # to a new topic, and never award a completion for the detour.
            self.say("Вернёмся к заданию.")
            self.return_to_task(step)
            return
        self.host.emit("notice",text=decision["reply"])
        self.say(decision["reply"])
        if move=="replay":
            if step.get("cue_order")=="before_instruction":
                self.return_to_task(step)
            else:
                self.say(step["cue"])
        elif move=="practice":
            self.say("Послушай и повтори за мной.")
            self.say(self.tutor_context.practice_model)

    def scaffold(self,step,heard=None,*,forgot=False):
        """One concrete corrective turn; don't restart the whole task."""
        correction=retry_feedback(self.planner.plan,step,heard,forgot=forgot)
        self.host.emit("notice",text=correction)
        self.say(correction)
        # Re-establish the question only when it is different from the
        # response just modeled. Never repeat Hello twice in the same turn.
        if step["kind"] in ("respond","personal") and step["cue"] and not self.planner.plan.matches(step,step["cue"]):
            self.return_to_task(step)

    def pending(self,text):
        self.host.emit("notice",text=text)
        self.host.event("guided_step","pending")
        return False

    def play_hidden(self,step):
        # TTS is formative here. Do not send the answer to the tutor
        # transcript, board, provider or local report.
        h=self.host
        h.port.checkpoint()
        play=getattr(h.io,"speak_hidden",None) or h.io.speak
        play(step["cue"])
        h.port.checkpoint()

    def acoustic_feedback(self,step,sample):
        # Independent phone analysis of actual PCM, only after an exact
        # model imitation. Auto-confirmed transcripts in authored phonetic
        # drills may yield a transient cue; never force transcript review.
        if step["kind"]!="model":
            return ""
        if __package__:
            from .guided_acoustics import eligible_sample
        else:
            from guided_acoustics import eligible_sample
        if not eligible_sample(step["cue"],sample):
            return ""
        reviewed=sample["transcript_reviewed"]
        binding=getattr(self.planner,"skill_bindings",{}).get(step["id"])
        if not reviewed and (binding is None or binding.mode!="phonetic_rehearsal"):
            return ""
        check=getattr(self.host.io,"assess_guided_pronunciation",None)
        if check is None:return ""
        try:
            result=check(step["cue"],sample)
        except Exception:
            if not self.acoustic_unavailable_notified:
                self.host.emit("phoneme",text="Акустическая проверка недоступна.")
                self.acoustic_unavailable_notified=True
            return ""
        if result is None or result.status=="unsupported":return ""
        if result.status=="unavailable":
            if not self.acoustic_unavailable_notified:
                self.host.emit("phoneme",text=result.text)
                self.acoustic_unavailable_notified=True
            return ""
        if result.status=="cue" and reviewed:
            self.planner.phonetic_memory.record(step["id"],result)
        self.host.emit("phoneme",text=result.text)
        # One short advisory in the same response, no forced retry or grading.
        return result.text if result.status=="cue" else ""

    def emit_guided_progress(self,action,lesson):
        """Show the active lesson, even if its final answer advanced next()."""
        total=len(lesson["steps"])
        same=action["action"]=="guided_step" and action["lesson"]["id"]==lesson["id"]
        completed=action["lesson_completed_steps"] if same else total
        self.host.emit("guided_progress",completed=action["completed_steps"],total=action["total_steps"],
                       lesson_id=lesson["id"],lesson_title=lesson["title"],
                       lesson_completed=completed,lesson_total=total,
                       deferred=action.get("deferred_steps",0))

    def complete_step(self,step,feedback="Готово. Продолжаем."):
        h=self.host
        original_feedback=feedback
        feedback=self.tutor_context.compact_feedback(feedback)
        h.event("guided_step","completed",assisted=h.assisted)
        done=self.planner.next()
        if __package__:
            from .guided_presentation import transition_feedback
        else:
            from guided_presentation import transition_feedback
        feedback=transition_feedback(self.planner.plan,step,feedback,done)
        lesson=self.planner.plan.steps[step["id"]][0]
        self.emit_guided_progress(done,lesson)
        # Completion is already committed; an authored reply remains queued
        # if speech is interrupted here. Report correctness audibly.
        h.feedback(feedback)
        self.tutor_context.remember_feedback(original_feedback)
        self.tutor_context.add("tutor",feedback)
        self.tutor_context.finish(step)
        self.deliver_reply()
        return True

    def deliver_reply(self):
        reply=self.planner.pending_reply()
        if reply:
            self.say(reply["text"])
            self.planner.acknowledge_reply(reply["step_id"])

    def written_rehearsal(self,step):
        step=presented_step(self.step_presentation,step)
        h=self.host
        h.current_task="task.guided."+step["id"]
        h.emit("task",id=h.current_task,prompt=step["instruction"],
               stimulus=step["cue"] if step["kind"] in ("personal","respond") else "",
               options=[],oral=False,has_audio=False)
        for _ in range(2):
            h.status("thinking")
            action,text=h.ask("guided_answer",("answer","skip"))
            if action=="skip":
                return False
            if self.planner.observe_written_rehearsal(step["id"],text,assisted=h.assisted):
                return self.complete_step(step,success_feedback(self.planner.plan,step,text,assisted=h.assisted,written=True))
            h.emit("notice",text="Попробуй написать знакомую реплику по-английски.")
        return False

    def scope_notice(self,text):
        """Do not add rejected input or refusal to teaching history."""
        self.host.emit("notice",text=text)
        self.host.speak(text)

    def save_review_request(self,step,target,text,*,reviewed):
        """A validated selection from the local history is not a grade."""
        h=self.host
        if self.replay:
            self.scope_notice("В режиме повторения изменения в очередь занятий не сохраняются.")
            return True
        if not reviewed:
            h.emit("notice",text="Уточни, правильно ли я услышал просьбу о повторении.")
            h.status("confirming")
            choice,actual=h.port.ask("confirm",("confirm","discard"),text=text)
            # If the user edits the transcript, the earlier model selection
            # no longer belongs to that request; do not silently reuse it.
            if choice!="confirm" or not isinstance(actual,str) or actual.strip()!=text.strip():
                self.scope_notice("Просьба не сохранена. Можешь сформулировать её ещё раз.")
                return True
        saved=self.planner.adaptation.request_review(step["id"],target["route"],target["step"],confirmed=True)
        if saved:
            self.learning_loaded=False
            self.scope_notice("Хорошо, вернёмся к заданию "+str(target["position"])+" из урока «"+
                              target["lesson"]+"», когда будет подходящее повторение.")
        else:
            self.scope_notice("Пока не могу поставить это упражнение в очередь. Скажи, какой изученный материал нужно повторить.")
        return True

    def support_question(self,lesson,step,text,*,dialogue_cue="",dialogue_turn=None,reviewed_help=False,provisional_speech=False):
        """A separate help turn never counts as a submitted exercise answer.

        None denotes an ambiguous automatic capture, not a help turn. The
        caller retains its ungraded retry budget; confirmed/typed questions
        never require this extra classification.
        """
        h=self.host
        issue=input_issue(text)
        if issue:
            self.scope_notice(issue)
            return False
        if __package__:
            from .profile_memory import memory_turn,selected_facts,learning_memory_request
        else:
            from profile_memory import memory_turn,selected_facts,learning_memory_request
        learning_request=learning_memory_request(text)
        personal_reply=None if learning_request else memory_turn(h,text,reviewed=reviewed_help,personal_aside=True)
        if personal_reply is not None:
            # Do not insert private text or its acknowledgement into grading
            # history; this is a local profile transaction.
            self.scope_notice(personal_reply)
            return True
        # No model call for hidden listening/dictation. A clear request
        # concerning this activity can still be saved locally, without
        # exposing a hidden cue or letting an ASR string change progress.
        if learning_request and step["kind"] in ("listen_choice","dictation"):
            import re
            if re.search(r"с этим|это задание|этот пример|это упражнение|текущ",text,re.I):
                self.ensure_learning(step["id"])
                current=next((target for target in self.tutor_context.lesson_history.get("review_targets",[])
                              if target["current"]),None)
                if current is not None:
                    return self.save_review_request(step,current,text,reviewed=reviewed_help)
            self.scope_notice("Попроси вернуться именно к этому заданию или уточни материал после проверки на слух.")
            return True
        self.tutor_context.help_turns+=1
        # A separate typed help request must work even when the LLM is down.
        # The authored scaffold is allowed for formative speech only, never
        # hidden listening/dictation or an open conversation's rubric.
        if (plain_help(text)=="memory" and self.tutor_context.help_turns<=1 and input_mode(step)=="speech"
                and step["kind"]!="conversation"):
            self.mark_assisted()
            if reviewed_help:
                self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
            self.tutor_context.add("learner",text)
            self.scaffold(step,forgot=True)
            return True
        if step["kind"] not in ("listen_choice","dictation"):
            self.ensure_learning(step["id"])
        if step["kind"]=="conversation" and dialogue_turn is not None:
            # Keep relevant typed form history from the same lesson. The
            # dialogue-specific evidence is supplementary, not a replacement.
            form_errors=self.tutor_context.prior_learning.get("form_errors")
            self.tutor_context.prior_learning=self.planner.pedagogical_memory.dialogue_history(step["id"],dialogue_turn)
            if isinstance(form_errors,list) and form_errors:
                self.tutor_context.prior_learning["form_errors"]=form_errors
        evaluate=h.evaluate if callable(getattr(h.provider,"evaluate",None)) else None
        facts=selected_facts(getattr(h,"session",None),getattr(h,"profile",None),text,getattr(h.provider,"reviewer",None)) \
            if step["kind"] not in ("listen_choice","dictation") and not self.replay else ()
        result=contextual_support(evaluate,lesson=lesson,step=step,question=text,
                                  context=self.tutor_context,level=h.level,dialogue_cue=dialogue_cue,personal_facts=facts,
                                  provisional_speech=provisional_speech)
        if result.get("review_request"):
            self.tutor_context.help_turns-=1
            return self.save_review_request(step,result["review_request"],text,reviewed=reviewed_help)
        if provisional_speech and (result.get("unclear_capture") or result.get("support_unavailable")):
            self.tutor_context.help_turns-=1
            return None
        if result.get("model_hint") and input_mode(step)=="speech" and step["kind"]!="conversation":
            self.mark_assisted()
            if reviewed_help:
                self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
            self.tutor_context.add("learner",text)
            self.scaffold(step,forgot=True)
            return True
        if any(result.get(flag) for flag in ("scope_redirect","scope_defer","support_unavailable","local_instruction","model_hint")):
            self.tutor_context.help_turns-=1
            self.scope_notice(result["reply"])
            return False
        self.mark_assisted()
        if reviewed_help:
            self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
        if facts:
            # Keep personalized examples and their echoes outside durable
            # teaching history, which later grading requests may read.
            self.scope_notice(result["reply"])
        else:
            self.tutor_context.add("learner",text)
            h.emit("notice",text=result["reply"])
            self.say(result["reply"])
        if result["next_action"]=="replay":
            if step["kind"] in ("listen_choice","dictation"):
                self.play_hidden(step)
            elif dialogue_cue:
                self.say(dialogue_cue)
        return True

    def board_step(self,lesson,step):
        if __package__:
            from .guided_option_order import displayed_options
        else:
            from guided_option_order import displayed_options
        h=self.host
        self.begin_step(step["id"])
        kind=step["kind"]
        mode=input_mode(step)
        h.current_task="task.guided."+step["id"]
        h.assisted=self.tutor_context.assisted
        h.event("guided_step","presented")
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":kind,
                   "stimulus":step["stimulus"]}
        board=board_for_step(getattr(self,"boards",{}),self.planner.plan,step)
        self.tutor_context.visible_board=public_visual(board) if board is not None else None
        h.emit("lesson",title=lesson["title"],lines=[step["stimulus"]] if kind=="study" else [],details=[])
        if kind!="study" or board is not None:
            visual={"board":public_visual(board)} if board is not None else {}
            # The plain stimulus remains for clients without a typed board.
            h.emit("task",id=h.current_task,prompt=step["instruction"],
                   stimulus=step["stimulus"],options=displayed_options(self.planner.plan.level,step["id"],step.get("options",[])),
                   oral=False,has_audio=bool(step["cue"]),**visual)
        self.say(step["instruction"])
        if step["cue"]:
            self.play_hidden(step)
        actions=(("continue","question","question_text") if kind=="study" else ("answer","question","question_text","skip")) + (("replay",) if step["cue"] else ())
        assembly=public_assembly(board) if board is not None else None
        assembly_tries=0
        mistakes=0
        for _ in range(10):
            # Do not let hands-free timeouts replace a written response.
            h.status("thinking")
            offered=actions+("board_try",) if assembly is not None else actions
            payload={"assembly":assembly} if assembly is not None else {}
            action,value=h.ask("teaching" if kind=="study" else "guided_answer",offered,**payload)
            if action=="board_try":
                if assembly is None:
                    continue
                result,phrase=assembly_result(board,value)
                if result=="invalid":
                    h.emit("notice",text="Используй каждую карточку один раз.")
                    continue
                assembly_tries+=1
                self.tutor_context.add("learner","Тренировка из карточек: "+phrase)
                # Optional scaffold on a study screen. It is not the next
                # written/spoken exercise, a failure, or independent mastery.
                if result=="correct":
                    feedback=board["practice"]["success"]
                    assembly=None
                elif assembly_tries>=3:
                    feedback=board["practice"]["hint"]+" Можно посмотреть образец на доске и продолжить."
                    assembly=None
                else:
                    feedback=board["practice"]["hint"]+" Попробуй переставить слова."
                self.say(feedback)
                h.emit("notice",text=feedback)
                continue
            if action in ("question","question_text"):
                if action=="question_text":
                    # Explicit typed help is not an exercise response and
                    # never enters speech recognition or answer scoring.
                    if not isinstance(value,str) or not value.strip() or len(value)>1000:
                        h.emit("notice",text="Напиши вопрос длиной до 1000 символов.")
                        continue
                    self.support_question(lesson,step,value.strip(),reviewed_help=True)
                else:
                    sample=h.raw_capture()
                    if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str) or not sample["text"].strip():
                        h.emit("notice",text="Не удалось получить подтверждённый вопрос.")
                        continue
                    self.support_question(lesson,step,sample["text"],
                                          reviewed_help=sample.get("transcript_reviewed") is not False)
                continue
            if action=="replay":
                self.mark_assisted()
                self.play_hidden(step)
                continue
            if action=="skip":
                return self.pending("Этот шаг сохранён. Продолжим с него в следующий раз.")
            answer="continue" if action=="continue" else value
            if action=="answer" and (not isinstance(answer,str) or not answer.strip() or len(answer)>1000
                    or (step.get("options") and answer not in step["options"])):
                h.emit("notice",text="Выбери один из вариантов." if step.get("options") else "Введи ответ в поле.")
                continue
            if action in ("answer","continue") and self.planner.observe(step["id"],transcript=answer,confirmed=True,source=mode,assisted=h.assisted):
                if kind not in ("listen_choice","dictation","study"):
                    self.tutor_context.add("learner",answer)
                return self.complete_step(step,success_feedback(self.planner.plan,step,answer,assisted=h.assisted))
            issue=input_issue(answer) if action=="answer" else None
            if issue:
                self.scope_notice(issue)
                continue
            self.mark_assisted()
            if action=="answer":
                self.planner.adaptation.note(step["id"],"board_mismatch",confirmed=True,response=answer)
            mistakes+=1
            correction=board_retry_feedback(step,attempts=mistakes)
            h.emit("notice",text=correction)
            self.say(correction)
            if kind in ("listen_choice","dictation"):
                self.play_hidden(step)
        return self.pending("Сделаем паузу. Этот шаг сохранён.")

    def unreviewed_imitation_retry(self,step,sample):
        """A provisional short imitation is not a verified learner error.

        This is a pedagogical decision, never an ASR confidence estimate.
        Keep real questions, navigation, exact matches and form variants
        on their existing routes. No expected text reaches the recognizer.
        """
        if (sample.get("transcript_reviewed") is not False or step["kind"]!="model"
                or spelling_task(step) or self.tutor_context.practice_model
                or self.tutor_context.clarifying_question):
            return False
        text=sample["text"]
        if (self.planner.plan.matches(step,text) or equivalent_model(step,text)
                or input_issue(text) or russian_turn(text) or plain_help(text)
                or explicit_language_question(text) or speech_intent(text)!="answer"):
            return False
        return (reordered_imitation(step,text) or
                (short_model_phrase(step["cue"]) and short_model_phrase(text)))

    def recover_capture(self,misses,*,imitation=False):
        """Bound consecutive capture failures without grading or replaying a model.

        Speak outside TutorContext: a transport/ASR problem is not an
        explanation, mistake, help request, or turn about course material.
        """
        if imitation:
            self.host.event("short_model_asr","ungraded",repeated=misses>1)
        if misses>=3:
            return self.pending("Не удалось надёжно распознать ответ. Эта запись не оценена.")
        message=("Не удалось расслышать. Повтори, пожалуйста." if misses==1 else
                 "Можешь попробовать ещё раз или спросить меня об этой фразе.")
        if imitation:
            self.host.speak(message)
        else:
            # Empty input can also be cancellation at the existing transport
            # boundary. Do not start unsolicited audio in that case.
            self.host.emit("notice",text="Не удалось распознать ответ. Можно повторить или задать вопрос.")
        return True

    def review_mismatch(self,step,sample,*,plan=None,review=False):
        """Review the actual ASR output, never suggest an expected transcript."""
        plan=self.planner.plan if plan is None else plan
        if sample.get("transcript_reviewed") is not False or plan.matches(step,sample["text"]) or (not review and practice_matches(self.tutor_context.practice_model,sample["text"])):
            return sample["text"]
        # A clearly recognized Russian request for help may get low-risk
        # assistance without another tap. It is not a reviewed transcript,
        # a verified difficulty signal, or a valid answer.
        if equivalent_model(step,sample["text"]) and not form_focused(step):
            return sample["text"]
        if (requested_negative_feedback(step,sample["text"])
                and (review or not (self.tutor_context.clarifying_question or self.tutor_context.practice_model))):
            # Это грамматически допустимый вариант, который не засчитываем.
            # Для непроверенной расшифровки не нужна отдельная кнопка подтверждения.
            return sample["text"]
        if russian_turn(sample["text"]):
            # Questions/control in Russian are non-grading turns. Do not
            # force confirmation simply because the student used Russian.
            return sample["text"]
        if not review and reordered_imitation(step,sample["text"]):
            return sample["text"]
        if (not review and step["kind"]=="model" and not spelling_task(step)
                and short_model_phrase(step["cue"]) and short_model_phrase(sample["text"])
                and speech_intent(sample["text"])=="answer"):
            # A short unmatched imitation is handled as ungraded STT
            # uncertainty below, not as a verified wrong answer.
            return sample["text"]
        h=self.host
        h.emit("notice",text="Проверь расшифровку. Если в ней есть ошибка, исправь только текст записи.")
        h.status("confirming")
        action,text=h.port.ask("confirm",("confirm","discard"),text=sample["text"])
        if action=="confirm" and text.strip():
            sample["transcript_reviewed"]=True
            return text.strip()
        return None

    def conversation_step(self,lesson,step):
        if __package__:
            from .guided_conversation import public_turns,conversation_stimulus,clear_turn_conflict,confusion_statement,repeat_request
            from .voice_practice import role_reply
        else:
            from guided_conversation import public_turns,conversation_stimulus,clear_turn_conflict,confusion_statement,repeat_request
            from voice_practice import role_reply
        h=self.host
        self.begin_step(step["id"])
        h.current_task="task.guided."+step["id"]
        h.assisted=self.tutor_context.assisted
        h.event("guided_step","presented")
        task=h.store.course.public_task(step["target"],step["task_id"])
        stimulus=conversation_stimulus(step,task)
        task={**task,"guided_goal":step["instruction"],"stimulus":stimulus}
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":"conversation","stimulus":stimulus}
        h.emit("lesson",title=lesson["title"],lines=[],details=[])
        h.emit("task",id=h.current_task,prompt=step["instruction"],stimulus=stimulus,options=[],oral=True,has_audio=False)
        fixed=step["cues"]
        resumable=bool(fixed and step["id"] in self.planner.conversation_bindings)
        saved=self.planner.dialogue_draft(step["id"]) if resumable else {"turns":[],"reviews":[],"assisted":False}
        turns=saved["turns"]
        reviews=saved["reviews"]
        h.assisted=saved["assisted"] or self.tutor_context.assisted
        if h.assisted:
            self.mark_assisted()
        if turns:
            if len(reviews)==step["max_turns"]:
                self.say("Ответы сохранены. Продолжим проверку диалога.")
            else:
                self.say("Предыдущие реплики сохранены. Продолжим разговор.")
        else:
            self.say(step["instruction"])
        role=None if fixed else h.store.role_for_task(step["task_id"])
        # Teacher supplies the context, never a new random assignment.
        for index in range(len(reviews),step["max_turns"]):
            if fixed:
                cue=fixed[index]
            else:
                try:
                    reply=role_reply(h.evaluate,task,role,public_turns(turns),level=h.level,
                                    min_learner_turns=step["min_turns"],max_learner_turns=step["max_turns"])
                except SessionControl:
                    raise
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
                sample=self.capture(step,interactive=True)
                if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str) or not sample["text"].strip():
                    h.emit("notice",text="Не удалось распознать ответ. Попробуй ещё раз.")
                    continue
                if sample.get("input_mode")=="question":
                    self.support_question(lesson,step,sample["text"],dialogue_cue=cue,dialogue_turn=index+1,reviewed_help=True)
                    continue
                # At higher levels this may itself be the practiced speech act
                # (e.g. a2_repair_words.03). Use explicit question mode there.
                if h.level=="A0" and explicit_language_question(sample["text"]):
                    self.support_question(lesson,step,sample["text"],dialogue_cue=cue,dialogue_turn=index+1,
                                          reviewed_help=sample.get("transcript_reviewed") is True)
                    continue
                # Open responses have no exact matcher; review any automatic
                # transcript before submitting it to the rubric judge.
                text=self.review_mismatch(step,sample)
                if text is None:
                    continue
                issue=input_issue(text)
                if issue:
                    self.scope_notice(issue)
                    continue
                intent=speech_intent(text)
                russian=any("а"<=c.lower()<="я" or c.lower()=="ё" for c in text)
                if intent=="skip":
                    return self.pending("Диалог пока не завершён. Подтверждённые реплики сохранены." if resumable else
                                        "Диалог пока не завершён. В следующий раз начнём его сначала.")
                # English repair belongs to the interlocutor only when the
                # current authored role explicitly expects that act. The
                # question-mode button, Russian help and audio-control
                # commands are still handled outside the dialogue history.
                binding=self.planner.conversation_bindings.get(step["id"])
                checks={c.check for c in binding.components if c.turn==index+1} if binding and h.level=="A0" else set()
                role_answer=not russian and (("confusion_statement" in checks and confusion_statement(text))
                    or ("repeat_request" in checks and repeat_request(text)))
                if intent=="replay" and not role_answer:
                    self.mark_assisted()
                    self.say(cue)
                    continue
                if not role_answer and (russian or (intent=="help" and h.level=="A0") or possible_dialogue_request(text)):
                    # A Cyrillic ASR hypothesis may be an English answer in
                    # transliteration. Ask the same support provider to
                    # distinguish unclear input from an actual question.
                    provisional=(sample.get("transcript_reviewed") is False
                                 and russian and intent=="answer")
                    answer=self.support_question(lesson,step,text,dialogue_cue=cue,dialogue_turn=index+1,
                        reviewed_help=sample.get("transcript_reviewed") is True,
                        provisional_speech=provisional)
                    if answer is None:
                        h.emit("notice",text="Не удалось понять реплику. Повтори или задай вопрос текстом.")
                    continue
                conflict=clear_turn_conflict(step,binding.components if binding else (),index,text,h.level)
                if conflict is not None:
                    # Do not let a fixed interlocutor "answer" an unrelated
                    # utterance. This is a targeted hint, not a scored error.
                    self.mark_assisted()
                    self.say(conflict.retry_ru)
                    self.say(cue)
                    continue
                if resumable:
                    self.planner.save_dialogue_turn(step["id"],index,cue=cue,text=text,confirmed=True,
                                                    assisted=h.assisted,transcript_reviewed=sample.get("transcript_reviewed"))
                self.tutor_context.add("learner",text)
                reviews.append(sample.get("transcript_reviewed"))
                turns.extend(({"role":"interlocutor","text":cue},
                              {"role":"learner","text":text,"confirmed":True}))
                break
            else:
                return self.pending("Не удалось получить реплику. Диалог пока не завершён.")
        try:
            reviewed=True if reviews and all(v is True for v in reviews) else False if any(v is False for v in reviews) else None
            result=self.planner.observe_conversation(step["id"],turns=turns,evaluate=h.evaluate,
                                                     assisted=h.assisted,transcript_reviewed=reviewed,
                                                     queue_reply=True)
        except (ValueError,KeyError):
            return self.pending("Не удалось проверить результат диалога. Шаг не засчитан.")
        feedback=result["feedback_ru"]
        if result["accepted"]:
            return self.complete_step(step,"Верно! "+feedback if feedback else "Верно! Ты справился с диалогом.")
        # A targeted remedial instruction is real assistance. A pause or
        # retry after unavailable grading, on the other hand, is not.
        if result.get("resume_turn") is not None and result.get("evaluation_status")=="evaluated":
            self.mark_assisted()
        h.emit("feedback",text=feedback)
        self.say(feedback)
        if result.get("resume_turn") is not None:
            return self.pending("Продолжим с реплики "+str(result["resume_turn"])+". Подтверждённые реплики до неё сохранены.")
        if resumable and result.get("evaluation_status") in ("unavailable","invalid_output"):
            return self.pending("Ответы сохранены. Проверим их в следующий раз, повторять разговор не нужно.")
        return self.pending("Цель диалога пока не подтверждена. Вернёмся к этой ситуации позже.")

    def step(self,lesson,step):
        step=presented_step(self.step_presentation,step)
        if step["kind"]=="conversation":
            return self.conversation_step(lesson,step)
        if input_mode(step)!="speech":
            return self.board_step(lesson,step)
        h=self.host
        self.begin_step(step["id"])
        h.current_task="task.guided."+step["id"]
        h.assisted=self.tutor_context.assisted
        h.event("guided_step","presented")
        h.context={"title":lesson["title"],"goal":lesson["goal"],
                   "prompt":step["instruction"],"mode":"guided","step_kind":step["kind"],
                   "model":step["cue"] if step["kind"]=="model" else "",
                   "dialogue_cue":step["cue"] if step["kind"] in ("respond","personal") else ""}
        # No model or accepted response on the board during retrieval.
        h.emit("lesson",title=lesson["title"],lines=[step["cue"]] if step["kind"]=="model" else [],details=[])
        board=board_for_step(getattr(self,"boards",{}),self.planner.plan,step)
        self.tutor_context.visible_board=public_visual(board) if board is not None else None
        visual={"board":public_visual(board)} if board is not None else {}
        h.emit("task",id=h.current_task,prompt=step["instruction"],
               stimulus=step["cue"] if board is not None or step["kind"] in ("respond","personal") else "",
               options=[],oral=True,has_audio=False,**visual)
        if not h.assisted:
            reminder=self.planner.phonetic_memory.reminder(step["id"],already_reminded=self.phonetic_reminders)
            if reminder:
                phone,advice=reminder
                self.mark_assisted()
                self.phonetic_reminders.add(phone)
                self.say("Перед повторением — короткая подсказка по звуку. "+advice)
        self.prompt(step)
        # Historical counters guide explanation; retry budgets are per visit.
        unsuccessful=0
        capture_misses=0
        questions=0
        spelling_misses=0
        form_variant_misses=0
        short_model_misses=0
        # Reach the explicit recovery UI before the beta harness capture cap,
        # even when help, scope redirects and missing ASR alternate.
        for _ in range(6 if step["kind"]=="model" else 10):
            h.port.checkpoint()
            sample=self.capture(step,interactive=True)
            if not sample or sample.get("confirmed") is not True or not isinstance(sample.get("text"),str) or not sample["text"].strip():
                capture_misses+=1
                if not self.recover_capture(capture_misses):
                    return False
                continue
            if sample.get("input_mode")=="question":
                capture_misses=0
                self.support_question(lesson,step,sample["text"],
                                      dialogue_cue=step["cue"] if step["kind"] in ("respond","personal") else "",
                                      reviewed_help=True)
                continue
            if (h.level=="A0" and explicit_language_question(sample["text"]) and not self.planner.plan.matches(step,sample["text"])
                    and not role_language_intent(step,sample["text"])):
                capture_misses=0
                self.support_question(lesson,step,sample["text"],
                    dialogue_cue=step["cue"] if step["kind"] in ("model","respond","personal") else "",
                    reviewed_help=sample.get("input_mode")=="written" or sample.get("transcript_reviewed") is True)
                continue
            if sample.get("input_mode")=="written":
                capture_misses=0
                text=sample["text"]
                issue=input_issue(text)
                if issue and not self.planner.plan.matches(step,text):
                    self.scope_notice(issue)
                    continue
                if (plain_help(text) or russian_turn(text)) and not self.planner.plan.matches(step,text):
                    self.support_question(lesson,step,text,
                                          dialogue_cue=step["cue"] if step["kind"] in ("respond","personal") else "",
                                          reviewed_help=True)
                    continue
                if self.planner.observe_written_rehearsal(step["id"],text,assisted=self.tutor_context.assisted):
                    self.tutor_context.add("learner",text)
                    return self.complete_step(step,success_feedback(self.planner.plan,step,text,assisted=self.tutor_context.assisted,written=True))
                alternative=(requested_negative_feedback(step,text)
                             if not self.tutor_context.clarifying_question else None)
                if alternative:
                    self.tutor_context.add("learner",text)
                    self.mark_assisted()
                    form_variant_misses+=1
                    h.emit("notice",text=alternative)
                    self.say(alternative)
                    if form_variant_misses>=2:
                        return self.pending("Смысл фразы верный. Вернёмся к сокращению позже.")
                    continue
                category=classify_form_error(step,text)
                if category and self.planner.adaptation.note_written_form(step["id"],text,confirmed=True):
                    self.tutor_context.add("learner",text)
                    self.tutor_context.failed_attempts+=1
                    self.mark_assisted()
                    correction=form_error_feedback(category,step,again=self.tutor_context.failed_attempts>1)
                    h.emit("notice",text=correction)
                    self.say(correction)
                    if self.tutor_context.failed_attempts>=3:
                        return self.pending("Шаг сохранён. Вернёмся к этой конструкции позже.")
                    continue
                # Unmatched text can be a question, a request for help, a
                # valid alternative or an error. Interpret it semantically,
                # just as speech, without manufacturing oral evidence.
                self.ensure_learning(step["id"])
                decision=decide(h.evaluate,lesson=lesson,step=step,text=text,
                                history=self.tutor_context.turns,level=h.level,
                                context=self.tutor_context,response_mode="written") if callable(getattr(h.provider,"evaluate",None)) else None
                if decision and (decision.get("scope_redirect") or decision.get("scope_defer")):
                    self.scope_notice(decision["reply"])
                    continue
                if decision and decision["action"] in ("help","correct","clarify","aside"):
                    self.tutor_context.add("learner",text)
                    if decision["action"] in ("help","correct"):
                        self.mark_assisted()
                        if decision["action"]=="help":
                            self.tutor_context.help_turns+=1
                            self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
                    h.emit("notice",text=decision["reply"])
                    self.say(decision["reply"])
                    if decision["next_action"]=="replay" and step["cue"]:
                        self.say(step["cue"])
                    continue
                # The written fallback currently commits only a known form.
                # A plausible alternative is not an error and must not
                # become speech credit through a provider verdict.
                h.emit("notice",text="Этот вариант пока не подтверждён. Попробуй знакомую формулировку, ответь голосом или объясни своими словами, что вызывает трудность.")
                continue
            # Handle known ambiguous imitation shapes before counters,
            # history, semantic evaluation or transcript confirmation.
            if self.unreviewed_imitation_retry(step,sample):
                capture_misses+=1
                if not self.recover_capture(capture_misses,imitation=True):
                    return False
                continue
            text=self.review_mismatch(step,sample)
            if text is None:
                # The learner explicitly discarded a displayed transcript.
                # This is not a failed answer or a reason to interrupt them.
                capture_misses=0
                continue
            issue=input_issue(text)
            if issue and not self.planner.plan.matches(step,text):
                capture_misses=0
                self.scope_notice(issue)
                continue
            # For RU/EN study, Russian off-task speech is a tutor turn,
            # not a candidate English answer. Exact answers and explicit
            # navigation retain precedence. This also handles questions
            # during the optional practice model rather than discarding it.
            if (russian_turn(text) and not self.planner.plan.matches(step,text)
                    and speech_intent(text) not in ("skip","replay","continue")
                    and not plain_help(text)):
                provisional=(sample.get("transcript_reviewed") is False and speech_intent(text)=="answer")
                answer=self.support_question(lesson,step,text,
                    dialogue_cue=step["cue"] if step["kind"] in ("model","respond","personal") else "",
                    reviewed_help=sample.get("transcript_reviewed") is not False,
                    provisional_speech=provisional)
                if answer is None:
                    capture_misses+=1
                    if not self.recover_capture(capture_misses,imitation=step["kind"]=="model"):
                        return False
                else:
                    capture_misses=0
                continue
            capture_misses=0
            self.tutor_context.attempts+=1
            route=route_turn(self.planner.plan,step,text,self.tutor_context)
            if route in ("local_help","semantic","practice_semantic"):
                self.ensure_learning(step["id"])
                if route=="local_help":
                    route=route_turn(self.planner.plan,step,text,self.tutor_context)
            h.event("tutor_route","recorded",route=route)
            if self.tutor_context.practice_model:
                self.mark_assisted()
                if route=="skip":
                    self.tutor_context.practice_model=""
                    return self.pending("Шаг сохранён.")
                if route=="replay":
                    self.say(self.tutor_context.practice_model)
                    continue
                if route=="practice_match":
                    self.tutor_context.add("learner",text)
                    self.say("Хорошо, теперь попробуем в разговоре." if step["kind"]=="respond" else "Хорошо, теперь попробуй самостоятельно.")
                elif route=="practice_semantic":
                    decision=decide(h.evaluate,lesson=lesson,step=step,text=text,history=self.tutor_context.turns,
                                    level=h.level,context=self.tutor_context) if callable(getattr(h.provider,"evaluate",None)) else None
                    if decision and (decision.get("scope_redirect") or decision.get("scope_defer")):
                        self.tutor_context.attempts-=1
                        self.scope_notice(decision["reply"])
                        continue
                    self.tutor_context.add("learner",text)
                    h.event("tutor_decision","recorded",decision=decision["action"] if decision else "unavailable")
                    if decision:
                        h.emit("notice",text=decision["reply"])
                        self.say(decision["reply"])
                    else:
                        self.say("Вернёмся к исходному заданию.")
                self.tutor_context.practice_model=""
                self.return_to_task(step)
                continue
            # Exact taught answers take precedence over command words.
            # E.g. Yes and Okay are legitimate course responses.
            if route=="exact" and self.planner.observe(step["id"],transcript=text,confirmed=True,assisted=h.assisted,
                                                                        transcript_reviewed=sample.get("transcript_reviewed"),
                                                                        queue_reply=True):
                self.tutor_context.add("learner",text)
                feedback=success_feedback(self.planner.plan,step,text,assisted=h.assisted)
                acoustic=self.acoustic_feedback(step,sample)
                return self.complete_step(step,feedback+(" "+acoustic if acoustic else ""))
            # Legitimate contractions are not wrong answers. In a model
            # imitation they count as provisional practice, not exact-form
            # or acoustic evidence. Explicit form drills still teach the form.
            if route in ("equivalent","form_focus"):
                self.tutor_context.add("learner",text)
                if route=="equivalent" and self.planner.observe_flexible(step["id"],transcript=text,confirmed=True,
                        assisted=h.assisted,transcript_reviewed=sample.get("transcript_reviewed"),decision="form_equivalent"):
                    return self.complete_step(step,"Верно! Это другой вариант той же фразы.")
                if route=="form_focus":
                    self.mark_assisted()
                    self.say("Так тоже правильно. Сейчас потренируем именно эту форму: "+step["cue"]+" Повтори за мной.")
                    continue
            alternative=(requested_negative_feedback(step,text)
                         if route=="semantic" and not self.tutor_context.clarifying_question else None)
            if alternative:
                self.tutor_context.add("learner",text)
                self.mark_assisted()
                form_variant_misses+=1
                h.emit("notice",text=alternative)
                self.say(alternative)
                if form_variant_misses>=2:
                    return self.pending("Смысл фразы верный. Вернёмся к сокращению позже.")
                continue
            intent=speech_intent(text)
            if route=="skip":
                return self.pending("Остановимся на этом шаге. В следующий раз продолжим с него.")
            if route=="replay":
                self.mark_assisted()
                self.tutor_context.clarifying_question=""
                self.prompt(step)
                continue
            # Explicit navigation precedes the Russian clarification path.
            if route=="continue" and not self.tutor_context.clarifying_question and step["kind"]=="model" and text.strip().casefold().rstrip(".!") in ("дальше","продолжим","продолжай"):
                self.planner.acknowledge_model(step["id"])
                return self.complete_step(step,"Хорошо, идём дальше.")
            if route=="continue":
                self.tutor_context.clarifying_question=""
                self.say("Сначала выполни это задание или попроси меня помочь.")
                self.prompt(step)
                continue
            if route=="local_help":
                request_kind=plain_help(text)
                self.tutor_context.add("learner",text)
                self.tutor_context.help_turns+=1
                questions+=1
                self.mark_assisted()
                if sample.get("transcript_reviewed") is not False:
                    self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
                if request_kind=="instruction" and step["kind"]!="model":
                    # Clarify what to do, not what the correct answer is.
                    # Keep the authored role and repeat the original prompt
                    # in its approved cue order. Memory requests still get
                    # an example; a second difficulty can use semantic help.
                    guidance={
                        "respond":"Я говорю за собеседника, а ты отвечаешь ему по-английски.",
                        "personal":"Ответь по-английски о себе или о выбранном персонаже.",
                        "recall":"Нужно вспомнить фразу и сказать её по-английски без образца.",
                        "number":"Назови нужное число по-английски.",
                    }.get(step["kind"],"Сейчас нужно ответить по-английски.")
                    h.emit("notice",text=guidance)
                    self.say(guidance)
                    self.prompt(step)
                else:
                    self.scaffold(step,forgot=request_kind=="memory")
                continue
            # Only a genuinely reviewed, exact grammatical contrast takes
            # this deterministic path. No guessing a word from an ASR error.
            category=(classify_form_error(step,text) if route=="semantic" and intent=="answer"
                      and not self.tutor_context.clarifying_question and sample.get("transcript_reviewed") is True
                      else None)
            if category:
                unsuccessful+=1
                self.tutor_context.failed_attempts+=1
                self.planner.adaptation.note(step["id"],"verified_mismatch",confirmed=True,
                                             response=text,transcript_reviewed=True)
                self.mark_assisted()
                self.tutor_context.add("learner",text)
                self.ensure_learning(step["id"])
                correction=form_error_feedback(category,step,again=self.tutor_context.failed_attempts>1)
                # First contrast has a precise local correction. When it
                # recurs, DeepSeek can explain differently using actual
                # observations; it cannot change the form check.
                if (self.tutor_context.failed_attempts>1 and callable(getattr(h.provider,"evaluate",None))):
                    try:
                        decision=decide(h.evaluate,lesson=lesson,step=step,text=text,
                                        history=self.tutor_context.turns,level=h.level,context=self.tutor_context,
                                        examples=practice_examples(self.planner.plan,step))
                        if (decision and decision["action"] in ("correct","help")
                                and not decision.get("scope_redirect") and not decision.get("scope_defer")):
                            self.teaching_move(step,decision)
                            if unsuccessful>=3 and not self.tutor_context.practice_model:
                                return self.pending("Шаг сохранён. Вернёмся к этой конструкции позже.")
                            continue
                    except SessionControl:
                        raise
                    except Exception:
                        pass
                h.emit("notice",text=correction)
                self.say(correction)
                if unsuccessful>=3:
                    return self.pending("Шаг сохранён. Вернёмся к этой конструкции позже.")
                continue
            # Spelling is a closed form task. A transcript mismatch may
            # be an ASR failure; do not treat it as a language deficit.
            if spelling_task(step) and intent!="help" and not russian_turn(text) and not self.tutor_context.clarifying_question:
                import re
                words=re.findall(r"[A-Za-z]+",text)
                if (re.fullmatch(r"[A-Za-z][A-Za-z ,.-]{0,40}[.!]?",text.strip())
                        and 1<=len(words)<=12 and all(len(w)<=4 for w in words)
                        and (len(words)==1 or all(len(w)==1 for w in words))):
                    spelling_misses+=1
                    self.mark_assisted()
                    if spelling_misses>=4:
                        return self.pending("Не удалось надёжно распознать буквы. Сохраним этот шаг и вернёмся к нему позже.")
                    if spelling_misses==1:
                        self.say("Не удалось уверенно разобрать все буквы. Произнеси каждую отдельно, с короткой паузой между ними.")
                    else:
                        letters=step["accept"][0].upper().split()
                        self.say("Послушай буквы по отдельности.")
                        for letter in letters:
                            self.say(letter+".")
                        self.say("Теперь произнеси их по порядку, делая паузу после каждой буквы.")
                    continue
            # A short imitation mismatch is not acoustic evidence. Keep
            # questions, navigation and help above; never turn a transcript
            # into an alleged mispronounced sound. Word pairs are included.
            if (route=="semantic" and not self.tutor_context.clarifying_question
                    and reordered_imitation(step,text)):
                # The model is already presented. Explain the difference in
                # word order without converting an ASR guess into a grade.
                short_model_misses+=1
                if sample.get("transcript_reviewed") is True:
                    self.tutor_context.failed_attempts+=1
                    self.planner.adaptation.note(step["id"],"verified_mismatch",confirmed=True,
                                                 response=text,transcript_reviewed=True)
                self.mark_assisted()
                if sample.get("transcript_reviewed") is not True:
                    h.event("short_model_asr","ungraded",repeated=short_model_misses>1)
                if short_model_misses>=3:
                    return self.pending("Можно повторить образец ещё раз или продолжить позже без оценки этой записи.")
                guidance="В этой фразе важен порядок слов. Послушай образец ещё раз."
                if callable(getattr(h.provider,"evaluate",None)):
                    try:
                        decision=decide(h.evaluate,lesson=lesson,step=step,text=text,
                                        history=self.tutor_context.turns,level=h.level,context=self.tutor_context)
                        if (decision and decision["action"] in ("correct","help")
                                and not decision.get("scope_redirect") and not decision.get("scope_defer")):
                            guidance=decision["reply"]
                    except SessionControl:
                        raise
                    except Exception:
                        pass
                self.say(("Если я правильно расслышал: " if sample.get("transcript_reviewed") is False else "")+guidance)
                # The provider may already include the spoken model.
                if step["cue"].strip(" .!?").casefold() not in guidance.casefold():
                    self.say(step["cue"])
                continue
            if (step["kind"]=="model" and route=="semantic" and intent=="answer"
                    and not russian_turn(text) and not self.tutor_context.clarifying_question
                    and short_model_phrase(step["cue"]) and short_model_phrase(text)):
                short_model_misses+=1
                if sample.get("transcript_reviewed") is True:
                    self.tutor_context.failed_attempts+=1
                    self.planner.adaptation.note(step["id"],"verified_mismatch",confirmed=True,
                                                 response=text,transcript_reviewed=True)
                else:
                    h.event("short_model_asr","ungraded",repeated=short_model_misses>1)
                self.mark_assisted()
                if short_model_misses>=3:
                    return self.pending("Можно ещё раз послушать образец или продолжить без проверки произношения.")
                self.say("Сейчас повторим именно эту фразу." if sample.get("transcript_reviewed") is True else
                         "Не удалось уверенно сверить повторение. Послушай пример ещё раз.")
                self.say(step["cue"])
                continue
            # One semantic tutor decision for nonmatching answers and
            # questions. Never let it modify task order or the raw transcript.
            was_clarifying=bool(self.tutor_context.clarifying_question)
            decision=decide(h.evaluate,lesson=lesson,step=step,text=text,
                            history=self.tutor_context.turns,level=h.level,context=self.tutor_context,
                            examples=practice_examples(self.planner.plan,step)) if callable(getattr(h.provider,"evaluate",None)) else None
            if decision and (decision.get("scope_redirect") or decision.get("scope_defer")):
                self.tutor_context.attempts-=1
                self.scope_notice(decision["reply"])
                continue
            self.tutor_context.add("learner",text)
            h.event("tutor_decision","recorded",decision=decision["action"] if decision else "unavailable")
            if was_clarifying:
                self.mark_assisted()
                if decision:
                    self.teaching_move(step,decision)
                else:
                    self.tutor_context.clarifying_question=""
                    self.say("Вернёмся к заданию.")
                    self.return_to_task(step)
                continue
            if decision and decision["action"]=="accept":
                if self.planner.observe_flexible(step["id"],transcript=text,confirmed=True,
                        assisted=h.assisted,transcript_reviewed=sample.get("transcript_reviewed"),
                        decision="provider_alternative",reviewer=h.provider.reviewer,verdict=decision):
                    return self.complete_step(step,decision["reply"])
                # Unreviewed input cannot authorize a semantic completion.
                self.mark_assisted()
                self.say("Ответ может подходить. Давай попробуем ещё раз, чтобы уточнить.")
                continue
            if intent=="help" or russian_turn(text) or decision and decision["action"] in ("help","clarify","aside"):
                request_kind=help_kind(text)
                if decision is None and request_kind not in ("memory","instruction"):
                    # Technical failure is not actual teaching assistance.
                    # Do not expose a cue/answer or persist a false difficulty.
                    self.scope_notice("Не удалось получить пояснение. Попробуй переформулировать вопрос или ответить на задание.")
                    # Re-establish the original interlocutor's question, not
                    # the answer; the technical retry isn't remedial teaching.
                    if step["kind"] in ("respond","personal") and step["cue"]:
                        self.say(step["cue"])
                    continue
                questions+=1
                self.tutor_context.help_turns+=1
                self.mark_assisted()
                if questions>=6:
                    self.say("Давай сохраним этот шаг и вернёмся к нему позже.")
                    return self.pending("Шаг сохранён.")
                if intent=="help" and sample.get("transcript_reviewed") is not False:
                    self.planner.adaptation.note(step["id"],"help_requested",confirmed=True)
                if decision and decision["action"] in ("help","clarify","aside"):
                    self.teaching_move(step,decision)
                elif request_kind in ("memory","instruction"):
                    self.scaffold(step,forgot=request_kind=="memory")
                else:
                    self.say("Не удалось получить пояснение. Попробуй переформулировать вопрос, или вернёмся к заданию.")
                    self.return_to_task(step)
                continue
            if decision and decision["action"]=="correct":
                unsuccessful+=1
                self.tutor_context.failed_attempts+=1
                self.planner.adaptation.note(step["id"],"verified_mismatch",confirmed=True,
                                             response=text,transcript_reviewed=sample.get("transcript_reviewed"))
                self.mark_assisted()
                self.teaching_move(step,decision)
                if unsuccessful>=3 and not self.tutor_context.practice_model:
                    return self.pending("Шаг сохранён.")
                continue
            # A missing/invalid semantic decision is not evidence that the
            # learner is wrong. In particular, do not persist a mismatch.
            self.scope_notice("Не получается уверенно оценить этот ответ. Давай попробуем ещё раз.")
        return self.pending("Сделаем паузу. В следующий раз продолжим с этого шага.")

    def conversation_after_lesson(self,lesson):
        if not getattr(self.host,"free_followup",False):return
        if __package__:
            from .free_talk_desktop import FreeTalkDesktop
        else:
            from free_talk_desktop import FreeTalkDesktop
        FreeTalkDesktop(self.host).offer_after_lesson(lesson["id"])

    def lexical_after_lesson(self,lesson):
        if self.host.level!="A0" or self.lexical_packs is None:
            return
        if __package__:
            from .guided_lexical_desktop import run_pack
        else:
            from guided_lexical_desktop import run_pack
        run_pack(self,self.lexical_packs,lesson,closing=True)

    def lexical_catchup_at_opening(self,lesson,*,allow_pack=True):
        if self.planner.plan.level not in ("A0","A1","A2","B1","B2","C1"):
            return
        if __package__:
            from .guided_lexical_catchup import LexicalCatchup
            from .guided_contextual_recall import ContextualRecall
            from .guided_lexical_desktop import run_pack,run_contextual_recall
        else:
            from guided_lexical_catchup import LexicalCatchup
            from guided_contextual_recall import ContextualRecall
            from guided_lexical_desktop import run_pack,run_contextual_recall
        if self.lexical_catchup is None:
            self.lexical_catchup=LexicalCatchup(self.planner)
        if self.lexical_recall is None:
            self.lexical_recall=ContextualRecall(self.lexical_catchup)
        lesson_id=lesson["id"] if lesson else None
        # A0: short due retrieval at every eligible opening, including when
        # a bank/form review was offered or a closing pack is planned. Keep
        # catch-up conditional so the learner sees at most two extras here.
        if self.planner.plan.level=="A0":
            card=self.lexical_recall.offer(lesson_id)
            chosen=self.lexical_catchup.claim(lesson_id) if not card and allow_pack else None
            if not card and not chosen:
                return
            try:
                if card:
                    status=run_contextual_recall(self,self.lexical_recall,lesson_id,card)
                    if allow_pack and status in ("recalled","not_confirmed"):
                        chosen=self.lexical_catchup.claim(lesson_id)
                if chosen:
                    manager,pack=chosen
                    run_pack(self,manager,{"id":pack["lesson"]},library=True,catchup=True)
            finally:
                self._restore_lexical_opening(lesson)
            return
        # Other levels retain the shared extra slot. Prefer recall every third opening,
        # otherwise introduction; either may fill an unused slot.
        index=(next(i for i,row in enumerate(self.planner.plan.lessons)
                    if row["id"]==lesson_id) if lesson else
               self.planner.store._now().date().toordinal())
        prefer_recall=index%3==0
        card=self.lexical_recall.offer(lesson_id) if prefer_recall else None
        chosen=None if card else self.lexical_catchup.claim(lesson_id)
        if not card and not chosen and not prefer_recall:
            card=self.lexical_recall.offer(lesson_id)
        if not card and not chosen:
            return
        try:
            if card:
                run_contextual_recall(self,self.lexical_recall,lesson_id,card)
            else:
                manager,pack=chosen
                run_pack(self,manager,{"id":pack["lesson"]},library=True,catchup=True)
        finally:
            self._restore_lexical_opening(lesson)

    def _restore_lexical_opening(self,lesson):
        self.host.current_task=None
        if lesson:
            self.host.emit("lesson",title=lesson["title"],lines=[lesson["goal"]],details=[])
        else:
            self.host.emit("lesson",title="Повторение",lines=[],details=[])

    def phase_transfer(self,planner):
        if planner.plan.level not in ("A1","A2","B1","B2","C1"):
            return False
        if __package__:
            from .guided_speaking_desktop import run_phase_practice
        else:
            from guided_speaking_desktop import run_phase_practice
        while True:
            try:
                return run_phase_practice(self,planner)
            except SessionControl as exc:
                if exc.reason!="paused":
                    raise
                self.host.port.wait_resume()
            finally:
                self.host.current_task=None

    def run(self):
        h=self.host
        intro_for=None
        opening_done_for=None
        current_step_id=None
        final_status="interrupted"
        previous_transfer_checked=False
        h.status("idle")
        try:
            while True:
                try:
                    h.ask("start",("start",))
                    break
                except SessionControl as exc:
                    if exc.reason!="paused":
                        raise
                    h.port.wait_resume()
            while True:
                try:
                    h.port.checkpoint()
                    self.deliver_reply()
                    action=self.planner.next()
                    # Resume an interrupted optional transfer from a completed phase.
                    if not previous_transfer_checked and h.level in ("A1","A2","B1","B2","C1") and self.planner.plan.previous:
                        # Do not interrupt an already started lesson or dialogue.
                        previous=self.planner.plan.previous if (
                            action["action"]=="guided_route_complete" or
                            (not action["lesson_completed_steps"] and not action["deferred_steps"])
                        ) else None
                        # At most one earlier optional block per launch; an
                        # older postponed phase is still reachable later.
                        while previous is not None and previous.level==h.level:
                            if self.phase_transfer(h.session.guided_planner(h.profile,h.level,previous.phase)):
                                break
                            previous=previous.previous
                        previous_transfer_checked=True
                    if action["action"]=="guided_route_complete":
                        current_step_id=None
                        h.current_task=None
                        if self.replay:
                            self.say("Повторение урока закончено. Основной прогресс не изменился.")
                            h.emit("summary",reason="guided_replay_complete")
                            final_status="completed"
                            return
                        if intro_for is not None:
                            previous=next(l for l in self.planner.plan.lessons if l["id"]==intro_for)
                            self.conversation_after_lesson(previous)
                            self.lexical_after_lesson(previous)
                            self.say(lesson_closing(self.lesson_summaries,self.planner.plan,previous))
                        elif not action.get("next_phase_title"):
                            h.emit("lesson",title="Повторение",lines=[],details=[])
                            if not self.review_at_opening(None):
                                continue
                            self.lexical_catchup_at_opening(None,allow_pack=(h.level!="A0" or not self.opening_review_offered))
                        self.phase_transfer(self.planner)
                        if action.get("next_phase_title"):
                            self.say("Этот этап закончен. В следующий раз — "+action["next_phase_title"]+".")
                        elif h.level=="A0":
                            self.say("Ты прошёл учебный маршрут A0. Теперь важно проверить, что ты можешь делать самостоятельно и что запомнил через время. Результаты независимых проверок отделены от уроков в разделе прогресса. Само прохождение не подтверждает уровень.")
                        else:
                            self.say("Ты прошёл подготовленный учебный маршрут. Это не экзамен и не подтверждение уровня; следующие уроки ещё проверяются.")
                        h.emit("summary",reason="guided_route_complete",next_phase_title=action.get("next_phase_title"))
                        final_status="completed"
                        return
                    lesson,step=action["lesson"],action["step"]
                    current_step_id=step["id"]
                    if intro_for is not None and intro_for!=lesson["id"]:
                        h.current_task=None
                        previous=next(l for l in self.planner.plan.lessons if l["id"]==intro_for)
                        self.conversation_after_lesson(previous)
                        self.lexical_after_lesson(previous)
                        self.say(lesson_closing(self.lesson_summaries,self.planner.plan,previous,next_lesson=lesson))
                        h.emit("summary",reason="guided_lesson_complete",next_lesson_title=lesson["title"])
                        final_status="completed"
                        return
                    self.emit_guided_progress(action,lesson)
                    if intro_for is None:
                        h.current_task=None
                        h.emit("lesson",title=lesson["title"],lines=[lesson["goal"]],details=[])
                        if __package__:
                            from .ui_profiles import preferred_name
                        else:
                            from ui_profiles import preferred_name
                        name=preferred_name(h.session,h.profile)
                        self.say(introduction(self.presentation,self.planner.plan,lesson,
                            resuming=bool(action["lesson_completed_steps"]),progress=action,name=name))
                        intro_for=lesson["id"]
                    if (not self.replay and opening_done_for!=lesson["id"] and not action["lesson_completed_steps"]
                            and not action["deferred_steps"]):
                        if self.lexical_packs is not None and h.level!="A0":
                            if __package__:
                                from .guided_lexical_desktop import run_pack
                            else:
                                from guided_lexical_desktop import run_pack
                            run_pack(self,self.lexical_packs,lesson)
                        if not self.review_at_opening(lesson["id"]):
                            continue
                        # A0 retrieval has its own short slot. A recovery/bank
                        # review or a planned closing pack still replaces catch-up.
                        allow_pack=(h.level!="A0" or (not self.opening_review_offered
                            and not (self.lexical_packs is not None
                                     and lesson["id"] in self.lexical_packs.packs)))
                        self.lexical_catchup_at_opening(lesson,allow_pack=allow_pack)
                        opening_done_for=lesson["id"]
                    if not self.replay and self.planner.reduction.reduce(step["id"]):
                        h.current_task="task.guided."+step["id"]
                        h.event("guided_step","skipped")
                        self.emit_guided_progress(self.planner.next(),lesson)
                        h.emit("notice",text="Знакомый повтор пропущен: ты уже самостоятельно справился с этим материалом.")
                        h.current_task=None
                        continue
                    if action.get("revisiting_deferred"):
                        self.say("Вернёмся к заданию, которое отложили.")
                    if not self.step(lesson,step):
                        # Only an explicit learner choice may postpone practice.
                        # Teaching steps and the final recovery queue remain
                        # required before opening the next lesson.
                        pending=self.planner.next()
                        same=pending["action"]=="guided_step" and pending["step"]["id"]==step["id"]
                        if same and step["kind"]=="model":
                            h.emit("notice",text="Если услышал или прочитал пример, можешь продолжить без повтора.")
                            h.status("thinking")
                            choice,_=h.ask("guided_recovery",("retry","accept_model","stop"))
                            if choice=="retry":
                                continue
                            if choice=="accept_model":
                                self.planner.acknowledge_model(step["id"])
                                self.complete_step(step,"Продолжаем без проверки произношения этой фразы.")
                                continue
                        elif same:
                            recovery=["retry"]
                            if self.planner.can_rehearse_in_writing(step):
                                recovery.append("written_rehearsal")
                            if pending.get("can_defer"):
                                recovery.append("defer")
                            while True:
                                h.status("thinking")
                                choice,_=h.ask("guided_recovery",(*recovery,"stop"))
                                if choice!="written_rehearsal":
                                    break
                                if self.written_rehearsal(step):
                                    choice="completed"
                                    break
                                # Cancelling or failing the written alternative is
                                # not a request to end the whole session.
                                h.emit("notice",text="Можно ещё раз ответить голосом, попробовать текст или закончить занятие.")
                            if choice in ("retry","completed"):
                                continue
                            if choice=="defer" and self.planner.defer(step["id"]):
                                self.say("Отложим это задание до конца текущего урока. Пока продолжим.")
                                self.emit_guided_progress(self.planner.next(),lesson)
                                continue
                        h.emit("summary",reason="guided_step_pending")
                        final_status="pending"
                        return
                except SessionControl as exc:
                    if exc.reason!="paused":
                        raise
                    h.port.wait_resume()
                    h.status("thinking")
        except SessionControl as exc:
            if exc.reason in ("provider_failed","context_unavailable"):
                if current_step_id is not None:
                    self.planner.remember_provider_failure(current_step_id)
                final_status=exc.reason
                h.emit("summary",reason=exc.reason)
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
