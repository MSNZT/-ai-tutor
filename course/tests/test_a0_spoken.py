"""Model-free regression fixtures for the spoken-content contract, not learner evidence."""
import io
import json
import struct
import sys
import tempfile
import unittest
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import a0_spoken as spoken
import a0_spoken_desktop
from a0_assessment import report
from a0_diagnostic_runner import grade_spoken
from course_session import CourseSession
from unified_diagnostics import UnifiedDiagnostic, UnifiedExposureStore, validate_spoken_capture


def pcm(seed=0,frames=3200,flat=False):
    data=io.BytesIO()
    with wave.open(data,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",400 if flat else (i*37+seed)%1200-600)
                              for i in range(frames)))
    return data.getvalue()


def learner(text):
    return {"role":"learner","text":text}


def interlocutor(text):
    return {"role":"interlocutor","text":text}


class SpokenContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=UnifiedDiagnostic(ROOT,allow_draft=True)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.store=UnifiedExposureStore(Path(tmp.name)/"learner.sqlite",self.catalog,
            clock=lambda:self.now,capabilities=(spoken.CAPABILITY,"written_response"))
        self.intro="en.a0.speaking.01.o01"
        self.question="en.a0.speaking.01.o03"
        self.reviewer=spoken.POLICY+":synthetic-fixture"

    def ratings(self,tid,value="demonstrated"):
        return dict.fromkeys(spoken.dimensions(self.catalog.scorer_reference(tid)),value)

    def test_scope_and_audio_gate(self):
        ids=set()
        for oid in spoken.OUTCOMES:
            for stage in ("initial","delayed"):
                variants=self.catalog.stage_task_ids(oid,stage)
                self.assertEqual(len(variants),2)
                for tid in variants:
                    ids.add(tid)
                    task=self.catalog.public_task(tid)
                    self.assertTrue(spoken.supported(task))
                    self.assertNotIn("acoustic_or_human_review",spoken.requirements(task))
                    self.assertNotIn("intelligibility",self.ratings(tid))
                    self.assertNotIn("modality_evidence",self.ratings(tid))
                    readiness=self.store.readiness(oid,stage,task_id=tid)
                    self.assertEqual(readiness["ready"],task["modality"]!="hear_say")
                self.assertFalse(self.store.readiness(oid,stage,form=True)["ready"])
        self.assertEqual(ids,set(spoken.SCRIPTS))
        self.assertEqual(len(ids),32)
        tid=self.catalog.task_id("en.a0.phonology.02.o02","initial")
        self.assertFalse(spoken.supported(self.catalog.public_task(tid)))
        with self.assertRaises(ValueError):
            self.store.present("p","en.a0.phonology.02.o02","initial")

    def test_ledger_requires_pcm_and_only_content_dimensions(self):
        attempt=self.store.present("p",self.intro,"initial")
        aid=attempt["attempt_id"]
        args={"turns":[learner("Hello, I'm FixtureName.")],"recordings":[pcm()],
              "ratings":self.ratings(attempt["task"]["id"]),"assisted":False,"reviewer":self.reviewer}
        for change in ({"recordings":[]},{"recordings":[b"not a wav"]},
                       {"recordings":[pcm(flat=True)]},{"recordings":[pcm(frames=1)]},
                       {"ratings":{**args["ratings"],"intelligibility":"demonstrated"}}):
            with self.assertRaises(ValueError):
                self.store.record_spoken_content("p",aid,**{**args,**change})
        with self.assertRaises(ValueError):
            self.store.record_spoken_content("other",aid,**args)
        with self.assertRaises(ValueError):
            self.store.record("p",aid,response="Hello, I'm FixtureName.",rating="demonstrated",assisted=False,reviewer="fixture")
        result=self.store.record_spoken_content("p",aid,**args)
        self.assertEqual(result["rating"],"demonstrated")
        self.assertEqual(result["mastery_status"],"not_validated")
        history=self.store.evidence_history("p",self.intro)
        self.assertNotIn("FixtureName",str(history))
        self.assertNotIn("intelligibility",str(history))
        self.assertIn("spoken_recordings",history[0]["artifact_hashes"])
        self.assertEqual(history[0]["artifact_hashes"]["evidence_policy"],spoken.POLICY)
        with self.assertRaises(ValueError):
            self.store.record_spoken_content("p",aid,**args)
        with self.assertRaisesRegex(ValueError,"not due"):
            self.store.present("p",self.intro,"delayed")
        self.now+=timedelta(days=7)
        self.assertTrue(self.store.present("p",self.intro,"delayed")["fresh_within_ledger"])

    def test_failed_or_assisted_first_does_not_spend_retention(self):
        for profile,rating,assisted in (("bad","not_demonstrated",False),("retry","demonstrated",True)):
            attempt=self.store.present(profile,self.intro,"initial")
            self.store.record_spoken_content(profile,attempt["attempt_id"],
                turns=[learner("Hello, I'm Alex.")],recordings=[pcm()],
                ratings=self.ratings(attempt["task"]["id"],rating),assisted=assisted,reviewer=self.reviewer)
            self.now+=timedelta(days=8)
            with self.assertRaisesRegex(ValueError,"independent positive"):
                self.store.present(profile,self.intro,"delayed")
            self.assertEqual(len(self.store.evidence_history(profile,self.intro)),1)

    def test_fictional_interlocutor_answers_taught_questions(self):
        profile={"name":"Maya","country":"Poland","city":"Warsaw",
                 "reciprocal":"I'm in Warsaw."}
        cases={
            "What's your name?":"I'm Maya.",
            "What is your first name?":"I'm Maya.",
            "What's your last name?":"My last name is Hill.",
            "Where are you from?":"I'm from Poland.",
            "What country are you from?":"I'm from Poland.",
            "Where are you?":"I'm in Warsaw.",
            "What city are you in?":"I'm in Warsaw.",
            "Where do you live?":"I live in Warsaw.",
            "How are you?":"I'm fine, thanks.",
            "How old are you?":"I'm twenty.",
            "Are you a student?":"Yes, I am.",
            "Are you a teacher?":"No, I'm a student.",
            "Are you tired?":"No, I am not.",
            "Are you cold?":"No, I am not.",
            "Are you here?":"Yes, I am.",
            "Do you work?":"Yes, I do.",
            "Do you read?":"Yes, I do.",
            "Do you like tea?":"Yes, I do.",
            "Do you like water?":"Yes, I do.",
            "Do you like bread?":"Yes, I do.",
            "Do you like coffee?":"Yes, I do.",
            "And you?":"I'm in Warsaw.",
            "What about you?":"I'm in Warsaw.",
        }
        for question,expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(spoken.answer_question(question,**profile),expected)
        self.assertEqual(spoken.answer_question("Can you play chess?",**profile),"Thanks for asking.")
        tid="delayed.en.a0.integration.01.o01.v1"
        self.assertEqual(spoken.resolve_cue(tid,1,""),"Where are you?")
        self.assertEqual(spoken.resolve_cue(tid,2,"I'm in Berlin. And you?"),
                         "I'm in Warsaw. See you later!")
        self.assertEqual(spoken.resolve_cue(tid,2,"Do you like water?"),
                         "Yes, I do. See you later!")

    def test_role_sequence_and_reused_audio(self):
        oid="en.a0.speaking.02.o03"
        a=self.store.present("p",oid,"initial")
        task=a["task"]
        turns=[]
        for i,say in enumerate(("Hello!","Fine, thanks.","I'm in Warsaw.","Bye!")):
            turns.extend((interlocutor(spoken.resolve_cue(task["id"],i,"")),learner(say)))
        self.assertEqual(len(spoken.validate_turns(task,turns)),4)
        for bad in (turns[:-1],turns+[learner("extra")],[interlocutor("fake")]+turns[1:]):
            with self.assertRaises(ValueError):
                spoken.validate_turns(task,bad)
        args={"turns":turns,"ratings":self.ratings(task["id"]),"assisted":False,"reviewer":self.reviewer}
        with self.assertRaisesRegex(ValueError,"reuse"):
            self.store.record_spoken_content("p",a["attempt_id"],recordings=[pcm()]*4,**args)
        self.assertEqual(self.store.record_spoken_content("p",a["attempt_id"],
            recordings=[pcm(i) for i in range(4)],**args)["rating"],"demonstrated")

    def test_immutable_learner_quotes_and_no_faked_acoustic_rating(self):
        tid=self.catalog.task_id(self.question,"initial")
        response="I'm Alex. And you?"
        turns=[interlocutor("What's your name?"),learner(response),interlocutor("I'm Alex.")]
        self.assertEqual(spoken.validate_turns(self.catalog.public_task(tid),turns),[response])
        def fixture(system,user,schema):
            self.assertIn("не оценивай произношение",system.casefold())
            self.assertEqual(json.loads(user)["turns"],turns)
            row={"verdict":"correct","target":"demonstrated","evidence":response,
                "feedback_ru":"Верно.","correction":""}
            return json.dumps(dict.fromkeys(schema["required"],row))
        self.assertEqual(set(grade_spoken(self.catalog,tid,turns,fixture)["ratings"].values()),{"demonstrated"})
        def fake_quote(*args):
            row=json.loads(fixture(*args))
            for value in row.values():value["evidence"]="What's your name?"
            return json.dumps(row)
        def acoustic(*args):
            row=json.loads(fixture(*args))
            row["intelligibility"]=next(iter(row.values()))
            return json.dumps(row)
        for bad in (fake_quote,acoustic,lambda *_:"{}",lambda *_:"not json"):
            self.assertEqual(set(grade_spoken(self.catalog,tid,turns,bad)["ratings"].values()),{"ungraded"})

    def test_report_and_selection_do_not_guess_modality(self):
        session=CourseSession(self.store.path,ROOT,allow_draft=True,
            clock=lambda:self.now,capabilities=(spoken.CAPABILITY,"written_response"))
        phases=session.practice.course.trajectory["A0"]
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in phases}
        r=report(session.diagnostics,"p",phases,progress)
        self.assertEqual(r["exit_gate"]["required_pairs"],53)
        self.assertFalse(r["exit_gate"]["pronunciation_assessed"])
        spoken_rows=[x for x in r["outcomes"] if x["outcome_id"] in spoken.OUTCOMES]
        self.assertEqual(sum(not x["runtime_blocked"] for x in spoken_rows),7)
        with patch.object(session,"a0_assessment",return_value=r):
            self.assertIsNone(session.begin_mobile_a0_check("p",expected_modality="dialogue"))
        self.assertEqual(session.diagnostics.observation_snapshot("p"),[])


class SpokenExecutorTests(unittest.TestCase):
    def run_fixture(self,samples,actions):
        store=Mock()
        store.record_spoken_content.return_value={"rating":"demonstrated","assisted":len(samples)>1}
        host=Mock()
        host.profile="p"
        host.session=SimpleNamespace(diagnostics=store,catalog=object())
        host.provider.reviewer="fixture"
        host.io.capture_diagnostic.side_effect=list(samples)
        host.port.ask.side_effect=list(actions)
        exposure={"task":{"id":"exam.a0a.speaking","outcome_id":"en.a0.speaking.01.o01",
                          "modality":"say","clip_id":None},"attempt_id":"a","resumed":False}
        summary=Mock(side_effect=lambda _,reason:reason)
        with patch.object(a0_spoken_desktop,"grade_spoken",return_value={"ratings":{"task_fulfilment":"demonstrated"}}) as grade:
            reason=a0_spoken_desktop.run(host,exposure,play=Mock(),summary=summary)
        return host,store,grade,reason

    def test_recapture_is_assisted_and_client_cannot_replace_text(self):
        host,store,grade,reason=self.run_fixture(
            [None,{"text":"Hi, I'm Sam.","wav":pcm(),"confirmed":False}],
            [("retry",""),("accept_transcript","fabricated replacement")])
        self.assertEqual(reason,"a0_check_assisted")
        self.assertTrue(store.record_spoken_content.call_args.kwargs["assisted"])
        self.assertEqual(store.record_spoken_content.call_args.kwargs["turns"],[learner("Hi, I'm Sam.")])
        self.assertEqual(grade.call_args.args[2],[learner("Hi, I'm Sam.")])

    def test_mask_recovery_cannot_be_confirmed_and_skip_is_not_error(self):
        host,store,grade,reason=self.run_fixture(
            [{"text":"Hi","wav":pcm(),"confirmed":False,"stt_mask_recovered":True}],[("skip","")])
        self.assertEqual(reason,"a0_check_ungraded")
        self.assertEqual(host.port.ask.call_args.args[0],"diagnostic_capture_failed")
        grade.assert_not_called()
        store.record_spoken_content.assert_not_called()
        store.skip_standalone.assert_called_once_with("p","a",assisted=False)


if __name__=="__main__":
    unittest.main()
