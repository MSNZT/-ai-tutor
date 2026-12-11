import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from lesson_planner import LessonPlanner,LessonPlan,normalize,spoken_normalize,spoken_equivalent,select_guided_phase,input_mode
from guided_desktop import GuidedDesktopLesson
from desktop_lesson import DesktopLesson
from desktop_protocol import DesktopPort
from voice_practice import FORMATIVE_CAPABILITIES

class GuidedPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.session=CourseSession(Path(tmp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,clock=lambda:cls.now)
    def setUp(self):
        self.session.delete_profile("guided")
    def test_exact_route_and_prerequisite_order(self):
        p=LessonPlanner(self.session.practice,"guided")
        self.assertEqual(len(p.plan.lessons),8)
        self.assertEqual(p.next()["step"]["kind"],"model")
        self.assertEqual(p.next()["step"]["accept"],["hello"])
        self.assertIn("Сегодня",p.next()["lesson"]["intro"])
        actions=p.plan.lessons[4]
        self.assertEqual(actions["id"],"actions")
        self.assertEqual([s["kind"] for s in actions["steps"][:4]],["model"]*4)
        self.assertEqual(actions["steps"][4]["kind"],"recall")
        self.assertTrue(all(step["accept"]!=["i"] for _,step in p.plan.steps.values()))
    def test_confirmed_speech_only_and_no_out_of_order(self):
        p=LessonPlanner(self.session.practice,"guided")
        sid=p.next()["step"]["id"]
        self.assertFalse(p.observe(sid,transcript="Hello",confirmed=False))
        self.assertFalse(p.observe(sid,transcript="bye",confirmed=True))
        self.assertFalse(p.observe(sid,transcript="ай",confirmed=True))
        self.assertEqual(p.next()["step"]["id"],sid)
        with self.assertRaises(ValueError):
            p.observe("actions.01",transcript="I read",confirmed=True)
        self.assertTrue(p.observe(sid,transcript="Hello!",confirmed=True))
        self.assertEqual(LessonPlanner(self.session.practice,"guided").next()["step"]["id"],"greetings.02")
        self.assertEqual(self.session.practice.history("guided"),[])
        self.assertIsNone(self.session.snapshot("guided")["level_awarded"])
    def test_every_step_can_complete_in_order_without_mastery_claim(self):
        p=LessonPlanner(self.session.practice,"guided")
        for _ in p.plan.steps:
            a=p.next()
            step=a["step"]
            text=step["accept"][0]+(" Alex" if step["kind"]=="personal" else "")
            self.assertTrue(p.observe(step["id"],transcript=text,confirmed=True))
        self.assertEqual(p.next()["action"],"guided_route_complete")
        self.assertEqual(self.session.practice.history("guided"),[])
        self.session.delete_profile("guided")
        self.assertEqual(p.next()["step"]["id"],"greetings.01")
    def test_desktop_start_has_real_agenda_and_model_before_response(self):
        msgs=[]
        class IO:
            def __init__(self):
                self.spoken=[]
                self.responses=["hello","hi","hi","bye","bye","hello"]
            def speak(self,text):
                self.spoken.append(text)
            def capture(self):
                return {"text":self.responses.pop(0),"confirmed":True}
            def close(self):
                pass
        class Provider:
            reviewer="local:fixture"
        def emit(m):
            msgs.append(m)
            if m["event"]=="request":
                port.receive({"id":m["id"],"action":"start"})
        port=DesktopPort([],emit)
        io=IO()
        host=DesktopLesson(self.session,Provider(),io,port,profile="guided",clock=lambda:self.now,hands_free=True)
        host.run()
        self.assertIn("Сегодня научимся здороваться",io.spoken[0])
        self.assertIn("повтори",io.spoken[1].casefold())
        self.assertEqual(io.spoken[2],"Hello")
        self.assertEqual(len([m for m in msgs if m["event"]=="task"]),6)
        self.assertEqual(len([m for m in msgs if m["event"]=="request"]),1)
        self.assertEqual(LessonPlanner(self.session.practice,"guided").next()["lesson"]["id"],"name")
        self.assertEqual(self.session.practice.history("guided"),[])

    def test_unwritten_phase_never_falls_back_to_old_queue(self):
        with self.assertRaisesRegex(ValueError,"No authored guided route"):
            self.session.guided_planner("guided","A0","a0.phase.03")
        with self.assertRaisesRegex(ValueError,"No authored guided route"):
            self.session.guided_planner("guided","A1","a1.phase.01")

    def test_instruction_question_is_answered_without_new_task_and_silence_never_advances(self):
        class IO:
            def __init__(self):
                self.responses=["А что мне сделать нужно?","hello",None,None,None]
                self.spoken=[]
            def speak(self,text):
                self.spoken.append(text)
            def capture(self):
                text=self.responses.pop(0)
                return {"text":text,"confirmed":True} if text is not None else None
            def close(self):
                pass
        class Provider:
            reviewer="local:fixture"
        io=IO()
        host=DesktopLesson(self.session,Provider(),io,DesktopPort([],lambda _:None),
                           profile="guided",clock=lambda:self.now,hands_free=True)
        run=GuidedDesktopLesson(host)
        a=run.planner.next()
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertTrue(any("Просто повтори фразу" in s for s in io.spoken))
        b=run.planner.next()
        self.assertEqual(b["step"]["id"],"greetings.02")
        self.assertFalse(run.step(b["lesson"],b["step"]))
        self.assertEqual(run.planner.next()["step"]["id"],"greetings.02")

    def test_pause_during_intro_replays_intro_without_advancing(self):
        msgs=[]
        class IO:
            def __init__(self):
                self.spoken=[]
                self.responses=["hello","hi","hi","bye","bye","hello"]
            def speak(self,text):
                self.spoken.append(text)
                if len(self.spoken)==1:
                    port.receive({"action":"pause"})
            def capture(self):
                return {"text":self.responses.pop(0),"confirmed":True}
            def close(self):
                pass
        class Provider:
            reviewer="local:fixture"
        def emit(m):
            msgs.append(m)
            if m["event"]=="request":
                port.receive({"id":m["id"],"action":"start"})
            if m["event"]=="phase" and m["phase"]=="paused":
                port.receive({"action":"resume"})
        port=DesktopPort([],emit)
        io=IO()
        host=DesktopLesson(self.session,Provider(),io,port,profile="guided",clock=lambda:self.now,hands_free=True)
        host.run()
        self.assertEqual(io.spoken[0],io.spoken[1])
        self.assertEqual(LessonPlanner(self.session.practice,"guided").next()["lesson"]["id"],"name")

    @staticmethod
    def positive_judge(system,user,schema):
        import json
        payload=json.loads(user)
        evidence=payload["learner_transcript"].splitlines()[0]
        return json.dumps({d:{"verdict":"correct","target":"demonstrated",
            "evidence":evidence,"feedback_ru":"Цель выполнена.","correction":""}
            for d in schema["required"]},ensure_ascii=False)

    def complete_step_fixture(self,planner,step):
        if step["kind"]=="conversation":
            responses={
                "open_intro.01":["Twenty"],
                "open_intro.02":["Poland","Berlin"],
                "open_intro.03":["I'm Alex. And you?"],
            }[step["id"]]
            turns=[]
            for cue,text in zip(step["cues"],responses):
                turns.extend(({"role":"interlocutor","text":cue},
                              {"role":"learner","text":text,"confirmed":True}))
            self.assertTrue(planner.observe_conversation(step["id"],turns=turns,evaluate=self.positive_judge)["accepted"])
        else:
            answer=step["accept"][0]+(" Alex" if step["kind"]=="personal" else "")
            self.assertTrue(planner.observe(step["id"],transcript=answer,confirmed=True,source=input_mode(step)))

    def complete_plan(self,planner):
        for _ in planner.plan.steps:
            action=planner.next()
            if action["action"]=="guided_route_complete":
                break
            self.complete_step_fixture(planner,action["step"])

    def runtime_at(self,step_id,responses,phase="a0.phase.01"):
        """Use real course data and planner, with deterministic voice transport."""
        if phase=="a0.phase.02":
            self.complete_plan(LessonPlanner(self.session.practice,"guided"))
        planner=LessonPlanner(self.session.practice,"guided",phase=phase)
        while planner.next()["step"]["id"]!=step_id:
            step=planner.next()["step"]
            self.complete_step_fixture(planner,step)
        class IO:
            def __init__(self):
                self.responses=list(responses)
                self.spoken=[]
            def speak(self,text):
                self.spoken.append(text)
            def capture(self):
                text=self.responses.pop(0)
                if text is None or isinstance(text,dict):
                    return text
                return {"text":text,"confirmed":True}
            def close(self):
                pass
        class Provider:
            reviewer="local:fixture"
            def evaluate(self,system,user,schema):
                return '{"reply":"Эта фраза используется при знакомстве."}'
        io=IO()
        events=[]
        host=DesktopLesson(self.session,Provider(),io,DesktopPort([],events.append),
                           profile="guided",phase=phase,clock=lambda:self.now,hands_free=True)
        run=GuidedDesktopLesson(host)
        action=run.planner.next()
        return run,action,io,events

    def test_personal_remediation_reuses_complete_taught_example(self):
        run,a,io,events=self.runtime_at("meet.03",["не знаю","My name is Alex"])
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertTrue(any("My name is Sam." in line and "имя" in line for line in io.spoken))
        self.assertEqual(io.spoken.count("What's your name?"),2)
        task=next(e for e in events if e["event"]=="task")
        self.assertEqual(task["stimulus"],"What's your name?")
        self.assertEqual(run.planner.next()["step"]["id"],"meet.04")

    def test_dialogue_help_restores_question_without_revealing_answer(self):
        run,a,io,_=self.runtime_at("meet.06",["Что значит эта фраза?","Nice to meet you too"])
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(io.spoken.count("I'm Sam. Nice to meet you."),2)
        self.assertFalse(any("nice to meet you too" in line.casefold() for line in io.spoken))

    def test_replay_and_continue_keep_step_pending_until_confirmed(self):
        run,a,io,_=self.runtime_at("yesno.05",["повтори аудио","дальше",{"text":"yes","confirmed":False},"yes"])
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(io.spoken.count("Are you Sam?"),3)
        self.assertEqual(run.planner.next()["step"]["id"],"yesno.06")

    def test_mixed_nonanswers_have_finite_budget(self):
        run,a,io,_=self.runtime_at("greetings.01",["дальше",None]*5)
        self.assertFalse(run.step(a["lesson"],a["step"]))
        self.assertEqual(io.responses,[])
        self.assertEqual(run.planner.next()["step"]["id"],"greetings.01")

    def test_unconfirmed_help_does_not_invoke_provider_or_complete(self):
        run,a,io,_=self.runtime_at("greetings.01",[{"text":"не знаю","confirmed":False}]*3)
        self.assertFalse(run.step(a["lesson"],a["step"]))
        self.assertEqual(len(io.spoken),2)
        self.assertEqual(run.planner.next()["step"]["id"],"greetings.01")

    def test_phase_transition_preserves_foundation_progress_and_no_mastery_award(self):
        import hashlib
        store=self.session.practice
        foundation=LessonPlanner(store,"guided")
        raw=(ROOT/"authoring"/"lessons"/"a0_foundation.json").read_bytes()
        self.assertEqual(foundation.plan.digest,hashlib.sha256(raw).hexdigest())
        self.assertEqual(select_guided_phase(store,"guided"),"a0.phase.01")
        with self.assertRaisesRegex(ValueError,"prerequisite route is incomplete"):
            LessonPlanner(store,"guided",phase="a0.phase.02")
        self.complete_plan(foundation)
        self.assertEqual(foundation.next()["next_phase"],"a0.phase.02")
        self.assertEqual(select_guided_phase(store,"guided"),"a0.phase.02")
        phase2=LessonPlanner(store,"guided",phase="a0.phase.02")
        self.assertEqual(len(phase2.plan.lessons),27)
        self.assertEqual(len(phase2.plan.steps),178)
        self.assertEqual(phase2.next()["step"]["id"],"name_questions.01")
        self.assertTrue(phase2.observe("name_questions.01",transcript="Hi",confirmed=True))
        self.assertEqual(LessonPlanner(store,"guided",phase="a0.phase.02").next()["step"]["id"],"name_questions.02")
        self.complete_plan(phase2)
        self.assertIsNone(phase2.next()["next_phase"])
        self.assertEqual(select_guided_phase(store,"guided"),"a0.phase.02")
        self.assertEqual(self.session.practice.history("guided"),[])
        self.assertIsNone(self.session.snapshot("guided")["level_awarded"])

    def test_phase_two_personal_help_uses_pinned_example_not_last_be_phrase(self):
        run,a,io,_=self.runtime_at("name_questions.02",["не знаю","My name is Alex"],"a0.phase.02")
        self.assertEqual(run.planner.plan.personal_example(a["step"]),"My name is Sam.")
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertTrue(any("My name is Sam." in line and "имя" in line for line in io.spoken))
        self.assertFalse(any("I am tired" in line for line in io.spoken))

    def test_tutor_answers_question_only_after_confirmed_turn(self):
        run,a,io,_=self.runtime_at("name_questions.04",[
            {"text":"What's your name?","confirmed":False},
            "What is your name?"
        ],"a0.phase.02")
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(io.spoken.count("My name is Sam."),1)
        self.assertEqual(io.spoken[-1],"My name is Sam.")
        self.assertEqual(run.planner.next()["step"]["id"],"name_questions.05")

    def test_cardinal_digit_transcripts_are_not_target_biased(self):
        self.assertEqual(spoken_normalize("I'm 20."),"i'm twenty")
        self.assertEqual(spoken_normalize("Number 5"),"number five")
        self.assertEqual(spoken_normalize("Number 100"),"number one hundred")
        self.assertEqual(spoken_normalize("Number 101"),"number 101")
        run,a,io,_=self.runtime_at("numbers_low.03",["Number 2"],"a0.phase.02")
        self.assertFalse(run.planner.plan.matches(a["step"],"Number 3"))
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(run.planner.next()["step"]["id"],"numbers_low.04")
        name=run.planner.plan.steps["name_questions.02"][1]
        for bad in ("I am 20","I am tired","I'm from Poland","I am a student","I am not Sam"):
            self.assertFalse(run.planner.plan.matches(name,bad))
        self.assertTrue(run.planner.plan.matches(name,"I am Alex"))

    def test_equivalent_forms_accepted_but_explicit_form_drill_is_strict(self):
        plan=LessonPlan(self.session.practice.course,"A0","a0.phase.02")
        self.assertEqual(spoken_equivalent("I'm 20"),"i am twenty")
        self.assertTrue(plan.matches(plan.steps["origin.04"][1],"I am from Poland"))
        self.assertTrue(plan.matches(plan.steps["age.05"][1],"I am 20"))
        self.assertFalse(plan.matches(plan.steps["age.05"][1],"I am 30"))
        self.assertFalse(plan.matches(plan.steps["be_negative.07"][1],"She is not here"))
        self.assertTrue(plan.matches(plan.steps["be_negative.07"][1],"She isn't here"))
        self.assertFalse(plan.matches(plan.steps["be_negative.02"][1],"I am not Sam"))

    def test_new_route_rejects_unmodeled_cues_and_replies_and_wrong_dependency(self):
        import json
        from types import SimpleNamespace
        course=self.session.practice.course
        source=ROOT/"authoring"/"lessons"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            dest=root/"authoring"/"lessons"
            dest.mkdir(parents=True)
            for filename in ("index.json","a0_foundation.json","a0_personal.json"):
                (dest/filename).write_bytes((source/filename).read_bytes())
            registry=json.loads((dest/"index.json").read_bytes())
            for row in registry["routes"]:
                row.pop("extension",None)
            (dest/"index.json").write_text(json.dumps(registry),encoding="utf-8")
            fixture=SimpleNamespace(package=SimpleNamespace(root=root),trajectory=course.trajectory,phase_outcomes=course.phase_outcomes)
            valid=json.loads((source/"a0_personal.json").read_bytes())
            for field,value,error in (
                ("cue","What is your telephone number?","Unintroduced dialogue cue"),
                ("reply","I live in London.","Unintroduced dialogue reply")
            ):
                candidate=json.loads(json.dumps(valid))
                candidate["lessons"][0]["steps"][0][field]=value
                (dest/"a0_personal.json").write_text(json.dumps(candidate),encoding="utf-8")
                with self.assertRaisesRegex(ValueError,error):
                    LessonPlan(fixture,"A0","a0.phase.02")
            registry=json.loads((dest/"index.json").read_bytes())
            registry["routes"][1]["requires"]=None
            (dest/"index.json").write_text(json.dumps(registry),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"preceding authored phase"):
                LessonPlan(fixture,"A0","a0.phase.02")

    def test_compiled_extension_preserves_base_progress_and_has_typed_outcomes(self):
        import hashlib
        store=self.session.practice
        self.complete_plan(LessonPlanner(store,"guided"))
        p=LessonPlanner(store,"guided",phase="a0.phase.02")
        raw=(ROOT/"authoring"/"lessons"/"a0_personal.json").read_bytes()
        expected=hashlib.sha256(p.plan.previous.digest.encode("ascii")+b"\\0"+raw).hexdigest()
        self.assertEqual(p.plan.base_digest,expected)
        self.assertNotEqual(p.plan.digest,p.plan.base_digest)
        self.assertEqual(len(p.plan.base_step_ids),79)
        kinds={s["kind"] for _,s in p.plan.steps.values()}
        self.assertTrue({"number","study","listen_choice","read_choice","write","dictation","conversation"}<=kinds)
        for _ in range(79):
            self.complete_step_fixture(p,p.next()["step"])
        self.assertEqual(p.next()["step"]["id"],"teen_first.01")
        self.assertEqual(LessonPlanner(store,"guided",phase="a0.phase.02").next()["step"]["id"],"teen_first.01")
        s=p.next()["step"]
        self.assertFalse(p.observe(s["id"],transcript="continue",confirmed=True,source="speech"))
        self.assertTrue(p.observe(s["id"],transcript="continue",confirmed=True,source="acknowledgement"))
        self.assertEqual(LessonPlanner(store,"guided",phase="a0.phase.02").next()["step"]["id"],"teen_first.02")
        mapped={o for l in p.plan.lessons for o in l["outcomes"]}
        self.assertEqual(len(mapped),19)
        self.assertEqual(self.session.practice.history("guided"),[])

    def test_number_composition_accepts_unmodeled_full_phrase_from_known_parts(self):
        plan=LessonPlan(self.session.practice.course,"A0","a0.phase.02")
        step=next(s for _,s in plan.steps.values() if s["kind"]=="number" and s["value"]==34)
        self.assertTrue(plan.matches(step,"34"))
        self.assertTrue(plan.matches(step,"thirty-four"))
        self.assertTrue(plan.matches(step,"Number thirty four"))
        self.assertFalse(plan.matches(step,"43"))

    def test_board_listening_cue_is_not_published_or_accepted_from_speech(self):
        run,a,io,events=self.runtime_at("hear_questions.01",[],"a0.phase.02")
        step=a["step"]
        port=run.host.port
        original_emit=port.emit
        def emit(m):
            original_emit(m)
            if m["event"]=="request":
                self.assertEqual(m["kind"],"guided_answer")
                port.receive({"id":m["id"],"action":"answer","text":"Страну, откуда ты"})
        port.emit=emit
        self.assertFalse(run.planner.observe(step["id"],transcript="Страну, откуда ты",confirmed=True,source="speech"))
        self.assertTrue(run.step(a["lesson"],step))
        self.assertIn(step["cue"],io.spoken)
        self.assertFalse(any(step["cue"] in str(e) for e in events))
        self.assertEqual(run.planner.next()["step"]["id"],"hear_questions.02")

    def test_open_conversation_uses_rubric_not_an_enumerated_phrase(self):
        run,a,io,_=self.runtime_at("open_intro.01",["Twenty"],"a0.phase.02")
        run.host.provider.evaluate=self.positive_judge
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertIn("How old are you?",io.spoken)
        self.assertEqual(run.planner.next()["step"]["id"],"open_intro.02")
        self.assertEqual(self.session.practice.history("guided"),[])

    def test_conversation_rejects_unconfirmed_and_unsupported_provider_evidence(self):
        run,a,io,_=self.runtime_at("open_intro.01",[],"a0.phase.02")
        step=a["step"]
        turns=[{"role":"interlocutor","text":"How old are you?"},
               {"role":"learner","text":"Twenty","confirmed":False}]
        with self.assertRaisesRegex(ValueError,"Confirmed learner"):
            run.planner.observe_conversation(step["id"],turns=turns,evaluate=self.positive_judge)
        turns[1]["confirmed"]=True
        def unsupported(system,user,schema):
            import json
            data=json.loads(self.positive_judge(system,user,schema))
            for value in data.values():
                value["evidence"]="invented evidence"
            return json.dumps(data)
        self.assertFalse(run.planner.observe_conversation(step["id"],turns=turns,evaluate=unsupported)["accepted"])
        self.assertFalse(run.planner.observe(step["id"],transcript="Twenty",confirmed=True))
        self.assertEqual(run.planner.next()["step"]["id"],step["id"])

    def test_automatic_mismatch_gets_actual_transcript_review(self):
        run,a,io,events=self.runtime_at("greetings.01",[{"text":"yellow","confirmed":True,"transcript_reviewed":False}])
        port=run.host.port
        original_emit=port.emit
        def emit(m):
            original_emit(m)
            if m["event"]=="request":
                self.assertEqual(m["kind"],"confirm")
                self.assertEqual(m["text"],"yellow")
                port.receive({"id":m["id"],"action":"confirm","text":"hello"})
        port.emit=emit
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(run.planner.next()["step"]["id"],"greetings.02")
        self.assertFalse(any("Распознал другую фразу" in str(e) for e in events))

    def test_dynamic_dialogue_contract_reuses_formative_cases_not_transfer_tests(self):
        from guided_conversation import validate_step,confirmed_history
        course=self.session.practice.course
        oid="en.a1.speaking.01.o01"
        lesson={"id":"daily","outcomes":[oid]}
        step={"id":"daily.01","kind":"conversation","instruction":"Расскажи о себе и привычках.",
              "target":oid,"task_id":"task."+oid+".case.1","cues":[],"closing":"",
              "hint":"Вспомни знакомые фразы.","min_turns":2,"max_turns":4}
        validate_step(course,"A1",lesson,step,set(),normalize)
        with self.assertRaisesRegex(ValueError,"conversation history"):
            confirmed_history(step,[{"role":"interlocutor","text":"Hello"},
                                    {"role":"learner","text":"Hi","confirmed":True}])
        step["task_id"]="task."+oid+".case.3"
        with self.assertRaisesRegex(ValueError,"formative dialogue case"):
            validate_step(course,"A1",lesson,step,set(),normalize)

    def test_unintroduced_letter_audio_is_rejected(self):
        lesson={"id":"letters"}
        step={"id":"letters.01","kind":"listen_choice","instruction":"Выбери букву.",
              "cue":"Z","stimulus":"","accept":["Z"],"options":["A","Z"],"hint":"Послушай ещё раз."}
        with self.assertRaisesRegex(ValueError,"Unintroduced guided audio cue"):
            LessonPlan.validate_board_step(step,lesson,set(),{"a"})
        LessonPlan.validate_board_step(step,lesson,set(),{"a","z"})

    def test_deferral_is_explicit_and_never_opens_later_lesson(self):
        p=LessonPlanner(self.session.practice,"guided")
        self.assertFalse(p.next()["can_defer"])
        self.assertFalse(p.defer("greetings.01"))
        self.assertTrue(p.observe("greetings.01",transcript="Hello",confirmed=True))
        self.assertTrue(p.observe("greetings.02",transcript="Hi",confirmed=True))
        self.assertTrue(p.next()["can_defer"])
        self.assertTrue(p.defer("greetings.03"))
        self.assertEqual(p.deferred(),{"greetings.03"})
        self.assertEqual(len(p.completed()),2)
        p=LessonPlanner(self.session.practice,"guided")
        self.assertEqual(p.next()["step"]["id"],"greetings.04")
        self.assertTrue(p.observe("greetings.04",transcript="Bye",confirmed=True))
        self.assertTrue(p.observe("greetings.05",transcript="Bye",confirmed=True))
        self.assertFalse(p.next()["can_defer"])
        self.assertTrue(p.observe("greetings.06",transcript="Hello",confirmed=True))
        a=p.next()
        self.assertEqual(a["step"]["id"],"greetings.03")
        self.assertTrue(a["revisiting_deferred"])
        self.assertFalse(a["can_defer"])
        self.assertFalse(p.defer("greetings.03"))
        with self.assertRaisesRegex(ValueError,"not the next pending step"):
            p.observe("name.01",transcript="Hello",confirmed=True)
        self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True))
        self.assertEqual(p.deferred(),set())
        self.assertEqual(p.next()["lesson"]["id"],"name")
        self.assertEqual(self.session.practice.history("guided"),[])

    def test_deferred_profile_isolation_and_delete(self):
        p=LessonPlanner(self.session.practice,"guided")
        for _ in range(2):
            self.complete_step_fixture(p,p.next()["step"])
        self.assertTrue(p.defer("greetings.03"))
        other=LessonPlanner(self.session.practice,"another-guided")
        self.assertEqual(other.next()["step"]["id"],"greetings.01")
        self.assertEqual(other.deferred(),set())
        self.session.delete_profile("guided")
        self.assertEqual(p.deferred(),set())
        self.assertEqual(p.next()["step"]["id"],"greetings.01")

    def test_native_recovery_defers_only_when_requested(self):
        msgs=[]
        class IO:
            def __init__(self):
                self.responses=["hello","hi",None,None,None,"bye","bye","hello","hi"]
                self.spoken=[]
            def speak(self,text):
                self.spoken.append(text)
            def capture(self):
                text=self.responses.pop(0)
                return {"text":text,"confirmed":True} if text is not None else None
            def close(self):
                pass
        class Provider:
            reviewer="local:fixture"
        def emit(m):
            msgs.append(m)
            if m["event"]=="request":
                action={"start":"start","guided_recovery":"defer"}[m["kind"]]
                port.receive({"id":m["id"],"action":action})
        port=DesktopPort([],emit)
        io=IO()
        host=DesktopLesson(self.session,Provider(),io,port,profile="guided",clock=lambda:self.now,hands_free=True)
        host.run()
        p=LessonPlanner(self.session.practice,"guided")
        self.assertEqual(p.next()["lesson"]["id"],"name")
        self.assertEqual(p.deferred(),set())
        self.assertEqual(len(p.completed()),6)
        self.assertEqual(len(io.responses),0)
        self.assertTrue(any("Вернёмся к заданию, которое отложили" in text for text in io.spoken))
        self.assertEqual(sum(m.get("kind")=="guided_recovery" for m in msgs),1)

    def test_typed_guided_observations_do_not_claim_acoustic_or_independent_evidence(self):
        p=LessonPlanner(self.session.practice,"guided")
        self.assertFalse(p.observe("greetings.01",transcript="Hi",confirmed=True,transcript_reviewed=True))
        self.assertEqual(p.observations(),[])
        self.assertTrue(p.observe("greetings.01",transcript="Hello",confirmed=True,
                                  assisted=True,transcript_reviewed=True))
        row=p.observations()[0]
        self.assertEqual((row["source"],row["observation"],row["assisted"],row["transcript_reviewed"]),
                         ("speech","transcript_match",1,1))
        self.assertNotIn("transcript",row)
        summary=self.session.snapshot("guided")["guided"]["A0"]
        self.assertEqual(summary["typed_observations"],1)
        self.assertEqual(summary["assisted_observations"],1)
        self.assertEqual(summary["human_reviewed_transcripts"],1)
        self.assertEqual(summary["acoustic_evidence"],0)
        self.assertEqual(summary["mastery_status"],"not_validated")
        self.assertEqual(self.session.practice.history("guided"),[])
        self.session.delete_profile("guided")
        self.assertEqual(p.observations(),[])

    def test_legacy_completion_does_not_invent_new_observation(self):
        p=LessonPlanner(self.session.practice,"guided")
        with self.session.practice._transaction() as db:
            db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                       ("guided",p.plan.route_id,p.plan.base_digest,"greetings.01",self.now.isoformat()))
        self.assertEqual(p.progress_snapshot()["legacy_completion_without_observation"],1)
        self.assertEqual(p.progress_snapshot()["typed_observations"],0)
        self.assertEqual(p.next()["step"]["id"],"greetings.02")

    def test_all_guided_steps_have_valid_scheduler_transitions(self):
        # Exhaust the reachable deferral/completion states of each lesson
        # using an independent reference model. No LLM/audio fixture answers.
        from collections import deque
        for phase in ("a0.phase.01","a0.phase.02"):
            plan=LessonPlan(self.session.practice.course,"A0",phase)
            planner=object.__new__(LessonPlanner)
            planner.plan=plan
            earlier=set()
            for lesson in plan.lessons:
                ids=[s["id"] for s in lesson["steps"]]
                queue=deque([(frozenset(),frozenset())])
                seen=set()
                while queue:
                    done,deferred=queue.popleft()
                    if (done,deferred) in seen:
                        continue
                    seen.add((done,deferred))
                    remaining=[sid for sid in ids if sid not in done]
                    if not remaining:
                        continue
                    fresh=[sid for sid in remaining if sid not in deferred]
                    expected=(fresh or remaining)[0]
                    action=planner._next(earlier|done,deferred)
                    self.assertEqual(action["lesson"]["id"],lesson["id"])
                    self.assertEqual(action["step"]["id"],expected)
                    self.assertEqual(action["completed_steps"],len(earlier)+len(done))
                    self.assertEqual(action["revisiting_deferred"],expected in deferred)
                    can_defer=len(fresh)>1 and plan.steps[expected][1]["kind"] not in ("model","study")
                    self.assertEqual(action["can_defer"],can_defer)
                    queue.append((done|{expected},deferred-{expected}))
                    if can_defer:
                        queue.append((done,deferred|{expected}))
                earlier.update(ids)
            self.assertEqual(planner._next(earlier,set())["action"],"guided_route_complete")

    def test_exact_lexical_exposure_is_not_whole_outcome_mastery(self):
        p=LessonPlanner(self.session.practice,"guided")
        self.assertEqual(self.session.snapshot("guided")["guided_lexical_exposure"],[])
        self.assertTrue(p.observe("greetings.01",transcript="Hello",confirmed=True,transcript_reviewed=True))
        items=self.session.snapshot("guided")["guided_lexical_exposure"]
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["target"],"sense.en.a0.lexis.01.o01.001")
        self.assertEqual(items[0]["status"],"modeled_exposure_only")
        self.assertFalse(items[0]["independent_mastery"])
        self.assertEqual(self.session.practice.history("guided"),[])
        self.assertEqual(self.session.snapshot("other-guided")["guided_lexical_exposure"],[])
        self.session.delete_profile("guided")
        self.assertEqual(self.session.snapshot("guided")["guided_lexical_exposure"],[])

    def test_lexical_alignment_is_exact_and_only_on_models(self):
        from guided_alignment import load_alignment,exposure_snapshot
        p=LessonPlanner(self.session.practice,"guided")
        links=load_alignment(self.session.practice.course)
        self.assertEqual(len(links[p.plan.route_id]),11)
        self.assertTrue(all(p.plan.steps[sid][1]["kind"]=="model" for sid in links[p.plan.route_id]))
        self.assertEqual(exposure_snapshot(p.plan,[{"step_id":"greetings.01","source":"written","observation":"written_match"}],links),[])
        self.assertEqual(exposure_snapshot(p.plan,[{"step_id":"greetings.03","source":"speech","observation":"transcript_match"}],links),[])
