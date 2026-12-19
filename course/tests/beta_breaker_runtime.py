"""Independent destructive-in-intent beta probes, using ONLY temporary fixtures.

Run explicitly: python course/tests/beta_breaker_runtime.py
These are assertions of intended behavior, not expectedFailure tests. Red
results are findings to triage, not a reason to weaken the assertions.
No credentials, microphone, real profile database, network, or hosted CI.
The inherited production fixture runs actual course/planner/desktop code.
"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from test_guided_planner import GuidedPlannerTests as _Fixture
from guided_conversation import _fact_supported,_speech_act_supported
from lesson_planner import LessonPlan
from scripts.course_lan import Worker

class IndependentBeta(_Fixture):
    def test_beta_01_personal_slot_rejects_non_names(self):
        plan=LessonPlan(self.session.practice.course,"A0","a0.phase.01")
        for sid in ("name.04","meet.03"):
            step=plan.steps[sid][1]
            for text in ("I'm very tired","I'm going home","I am learning English",
                         "I'm still here","I'm working today","I am not Sam"):
                with self.subTest(step=sid,text=text):
                    self.assertIsNone(plan.matched_answer(step,text),
                                      "Unrelated predicate was accepted as a personal name")

    def test_beta_02_real_names_are_not_a_closed_dictionary(self):
        # Correct names may use deterministic OR semantic acceptance.
        # Do not impose a dictionary or a specific implementation route.
        for name in ("Sam","Alex","Jean-Luc","Hope","Rose","Will","Mary Jane","O'Connor","José","Ana María"):
            with self.subTest(name=name):
                self.session.delete_profile("guided")
                text="I'm "+name
                sample={"text":text,"confirmed":True,"transcript_reviewed":True}
                run,a,io_fixture,_=self.runtime_at("name.04",[sample])
                run.host.provider.evaluate=lambda *_:json.dumps(
                    {"action":"accept","reply":"Верно!","evidence":text,
                     "next_action":"complete","practice_index":-1})
                self.assertTrue(run.step(a["lesson"],a["step"]))
                self.assertEqual(io_fixture.responses,[])
                self.assertIn("name.04",run.planner.completed())

    def test_beta_03_dialogue_age_retraction_and_wrong_person(self):
        for text,quote in (
                ("I'm twenty. Sorry, twenty-one.","twenty"),
                ("My brother is twenty. I'm eighteen.","twenty"),
                ("I'm twenty. I mean twenty-one.","twenty"),
                ("I'm not twenty.","twenty"),
                ("I'm twenty-one.","twenty")):
            with self.subTest(text=text):
                self.assertFalse(_fact_supported("20",quote,text),
                                 "A required number is not sufficient evidence of the final speaker fact")
        for text in ("Twenty.","I'm twenty.","I am 20 years old.",
                     "I'm twenty. Sorry for the noise."):
            with self.subTest(text=text):
                self.assertTrue(_fact_supported("20",text,text))

    def test_beta_04_dialogue_country_retraction(self):
        text="I'm from Poland. Actually, I'm from Germany."
        self.assertFalse(_fact_supported("poland","Poland",text))
        self.assertTrue(_fact_supported("poland","Poland",
                                       "I'm from Poland. Sorry, could you repeat?"))
        for text in ("I was twenty last year.","My teacher is twenty.","I will be twenty tomorrow."):
            with self.subTest(text=text):
                self.assertFalse(_fact_supported("20","twenty",text))

    def test_beta_05_question_direction_is_not_just_vocabulary(self):
        for check,text in (
                ("standalone_origin_question","Where am I from?"),
                ("origin_question","What country is he from?"),
                ("reciprocal_question","What is my name?")):
            with self.subTest(check=check,text=text):
                self.assertFalse(_speech_act_supported(check,text,text,len(text)))
        for check,text in (
                ("standalone_origin_question","Where are you from?"),
                ("origin_question","And you?"),
                ("reciprocal_question","What is your name?")):
            with self.subTest(check=check,text=text):
                self.assertTrue(_speech_act_supported(check,text,text,len(text)))

    def test_beta_06_affirmative_presence_natural_variants(self):
        # The authored rubric allows short affirmative answers by meaning.
        for text in ("Yes, I am.","I'm here.","Sure, I'm here.","Yes, of course I'm here."):
            with self.subTest(text=text):
                self.assertTrue(_speech_act_supported("affirmative_presence",text,text,len(text)))
        for text in ("No, I'm not here.","Yes, I am not here."):
            with self.subTest(text=text):
                self.assertFalse(_speech_act_supported("affirmative_presence",text,text,len(text)))

    def test_beta_07_typographic_apostrophe_in_real_repair_dialogue(self):
        run,a,io_fixture,_=self.runtime_at("clarify_location.01",[],"a0.phase.04")
        def evaluate(system,user,schema):
            if "question" in json.loads(user):
                return json.dumps({"reply":"Послушай вопрос ещё раз.","next_action":"replay"})
            return self.positive_judge(system,user,schema)
        run.host.provider.evaluate=evaluate
        consumed=[]
        def capture():
            # If the first response was misrouted as help, give the ASCII
            # version to permit completion, then expose the extra turn.
            if not consumed:
                text="I don’t understand."
            elif "Are you here?" in io_fixture.spoken:
                text="Yes, I am."
            else:
                text="I don't understand."
            consumed.append(text)
            return {"text":text,"confirmed":True,"transcript_reviewed":True}
        io_fixture.capture=capture
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(len(consumed),2,consumed)

    def test_beta_08_imperative_clarification_does_not_consume_correct_answer(self):
        # Exact provider decision observed in the successful 70/70 report.
        run,a,io_fixture,_=self.runtime_at("greetings.03",["Okay","Hi","Hi"])
        calls=[]
        def evaluate(system,user,schema):
            payload=json.loads(user)
            calls.append(payload["learner"])
            if len(calls)==1:
                return json.dumps({"action":"clarify",
                    "reply":"«Okay» — это подтверждение, но не приветствие. Поздоровайся со мной по-английски в ответ.",
                    "evidence":"Okay","next_action":"ask","practice_index":-1})
            return json.dumps({"action":"help","reply":"Вернёмся к заданию.",
                               "evidence":payload["learner"],"next_action":"retry","practice_index":-1})
        run.host.provider.evaluate=evaluate
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(calls,["Okay"],"The next correct answer was treated as a clarification response")
        self.assertEqual(io_fixture.responses,["Hi"])

    def test_beta_09_unavailable_help_does_not_create_assistance(self):
        run,a,_,_=self.runtime_at("greetings.03",[])
        step=a["step"]
        run.begin_step(step["id"])
        before=run.planner.pedagogical_memory.load(step["id"])
        run.host.provider.evaluate=lambda *_:"invalid JSON"
        run.support_question(a["lesson"],step,"Как сказать по-английски кошка?")
        self.assertFalse(run.tutor_context.assisted,
                         "A provider failure did not provide any learning assistance")
        self.assertEqual(run.planner.pedagogical_memory.load(step["id"]),before)

    def test_beta_13_indirect_offscope_turn_does_not_consume_dialogue_slot(self):
        from desktop_protocol import SessionControl
        run,a,io_fixture,_=self.runtime_at("club_followup.01",[],"a0.phase.04")
        text="Could you implement a working HTTP server for me?"
        def evaluate(system,user,schema):
            payload=json.loads(user)
            if "learner" in payload:
                return json.dumps({"action":"redirect","reply":"","evidence":text,
                                   "next_action":"retry","practice_index":-1})
            if "question" in payload:
                return json.dumps({"reply":"","next_action":"redirect"})
            return self.positive_judge(system,user,schema)
        run.host.provider.evaluate=evaluate
        count=0
        def capture():
            nonlocal count
            count+=1
            if count>1:
                raise SessionControl("paused")
            return {"text":text,"confirmed":True,"transcript_reviewed":True}
        io_fixture.capture=capture
        with self.assertRaises(SessionControl):
            run.step(a["lesson"],a["step"])
        draft=run.planner.dialogue_draft(a["step"]["id"])
        self.assertEqual(draft["turns"],[],
                         "An off-scope English request was saved as an in-role answer")
        self.assertNotIn(a["step"]["cues"][1],io_fixture.spoken)

    def test_beta_14_role_repair_is_answer_not_navigation(self):
        sample={"text":"Can you repeat that?","confirmed":True,"transcript_reviewed":True}
        run,a,io_fixture,_=self.runtime_at("repair_repeat.04",[sample],"a0.phase.04")
        calls=[]
        def evaluate(system,user,schema):
            payload=json.loads(user)
            calls.append(payload["learner"])
            return json.dumps({"action":"accept","reply":"Верно!","evidence":payload["learner"],
                               "next_action":"complete","practice_index":-1})
        run.host.provider.evaluate=evaluate
        self.assertTrue(run.step(a["lesson"],a["step"]))
        self.assertEqual(io_fixture.responses,[])
        # A reviewed equivalent can be local or semantic; do not make a
        # specific provider route a requirement for communicative success.
        self.assertLessEqual(len(calls),1)
        row=next(r for r in run.planner.observations() if r["step_id"]==a["step"]["id"])
        self.assertFalse(row["assisted"])

    def test_beta_10_stale_lan_command_cannot_target_new_lesson(self):
        worker=Worker(ROOT)
        worker.running=True
        worker.process=SimpleNamespace(stdin=io.StringIO())
        worker.generation=1
        worker.emit({"event":"request","kind":"guided_answer","id":3,"actions":["answer"]})
        delayed={"action":"answer","id":3,"text":"old lesson answer","generation":1}
        worker.generation=2
        worker.request=None
        worker.emit({"event":"request","kind":"guided_answer","id":3,"actions":["answer"]})
        try:
            worker.command(delayed)
        except ValueError:
            pass
        self.assertEqual(worker.process.stdin.getvalue(),"",
                         "A command from an earlier lesson was forwarded to the new worker")
        self.assertIsNotNone(worker.request)
        worker.command({"action":"answer","id":3,"text":"current","generation":2})
        self.assertEqual(json.loads(worker.process.stdin.getvalue())["text"],"current")

    def test_beta_11_stale_lan_audio_cannot_target_new_capture(self):
        worker=Worker(ROOT)
        worker.running=True
        worker.process=SimpleNamespace(stdin=io.StringIO())
        worker.generation=2
        with tempfile.TemporaryDirectory() as directory:
            worker.spool=SimpleNamespace(name=directory)
            worker.emit({"event":"request","kind":"remote_capture","id":3,
                         "actions":["upload","discard"],"max_seconds":2})
            try:
                worker.upload(3,b"\x00\x00"*160,generation=1)
            except ValueError:
                pass
            self.assertEqual(worker.process.stdin.getvalue(),"")
            self.assertEqual(list(Path(directory).iterdir()),[])
            self.assertIsNotNone(worker.request)
            worker.upload(3,b"\x00\x00"*160,generation=2)
            sent=json.loads(worker.process.stdin.getvalue())
            self.assertEqual(sent["action"],"upload")
            self.assertEqual((Path(directory)/sent["text"]).read_bytes(),b"\x00\x00"*160)

    def test_beta_12_stale_poll_does_not_keep_new_worker_alive(self):
        worker=Worker(ROOT)
        worker.generation=2
        worker.running=True
        worker.last_seen=1.0
        self.assertTrue(worker.poll(1,0)["reset"])
        self.assertEqual(worker.last_seen,1.0)

    def test_beta_15_audio_delivery_failure_cannot_complete_pending_step(self):
        run,a,fixture,_=self.runtime_at("greetings.01",[])
        def failed(_):
            raise RuntimeError("simulated audio delivery failure")
        fixture.speak=failed
        with self.assertRaises(RuntimeError):
            run.step(a["lesson"],a["step"])
        self.assertNotIn(a["step"]["id"],run.planner.completed())
        self.assertEqual(run.planner.next()["step"]["id"],a["step"]["id"])

    def test_beta_16_unconfirmed_typed_input_never_advances(self):
        run,a,fixture,_=self.runtime_at("greetings.03",[
            {"text":"Hi","confirmed":False,"input_mode":"written"},
            {"text":"Hi","confirmed":True,"input_mode":"question"},
            None,None,None])
        self.assertFalse(run.step(a["lesson"],a["step"]))
        self.assertNotIn(a["step"]["id"],run.planner.completed())

if __name__=="__main__":
    # Explicit selection avoids running inherited regression tests again.
    suite=unittest.TestSuite(IndependentBeta(name) for name in
        unittest.defaultTestLoader.getTestCaseNames(IndependentBeta)
        if name.startswith("test_beta_"))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
