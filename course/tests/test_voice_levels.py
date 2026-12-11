import sys
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from voice_practice import VoicePractice,FORMATIVE_CAPABILITIES,role_reply
from voice_policy import LEVEL_POLICIES,MIN_CONTINUOUS_SECONDS,MIN_LEARNER_TURNS
from test_formative_voice import IO

class LevelVoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.s=CourseSession(Path(temp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,
            capture_limit_seconds=20,clock=lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    def setUp(self):
        self.s.delete_profile("p")
    def test_level_policies_and_authored_duration_constraints(self):
        self.assertEqual(set(LEVEL_POLICIES),{"A0","A1","A2","B1","B2","C1"})
        for tid,seconds in MIN_CONTINUOUS_SECONDS.items():
            self.assertGreater(seconds,20)
            c=self.s.practice.task_contract(tid)
            self.assertIn("speech_recording",c["requirements"])
            self.assertIn("long_speech_capture",self.s.practice.task_readiness(tid)["missing"])
        for tid,n in MIN_LEARNER_TURNS.items():
            self.assertIn("turn_history",self.s.practice.task_contract(tid)["requirements"])
            self.assertGreater(n,1)
    def test_dialogue_available_across_six_levels_no_acoustic_credit(self):
        ids=("en.a0.speaking.01.o01","en.a1.speaking.02.o01","en.a2.speaking.02.o02",
             "en.b1.speaking.01.o01","en.b2.speaking.02.o01","en.c1.speaking.01.o01")
        for oid in ids:
            with self.subTest(oid=oid):
                self.s.delete_profile("p")
                expected=oid.split(".")[1].upper()
                calls=[]
                def evaluate(system,user,schema):
                    data=json.loads(user)
                    self.assertEqual(data["level"],expected)
                    self.assertIn(expected,system)
                    self.assertNotIn("wav",data)
                    calls.append(data)
                    if "role" in data:
                        self.assertNotIn("criterion",data)
                        return json.dumps({"reply":"Thank you." if data["turns"] else "What do you think?",
                                           "status":"finish" if data["turns"] else "continue"})
                    return json.dumps({d:{"verdict":"uncertain","target":"uncertain","evidence":"",
                                          "feedback_ru":"","correction":""} for d in data["dimensions"]})
                self.assertTrue(self.s.practice.target_ready(oid))
                self.s.practice.mark_taught("p",oid)
                a=self.s.practice.present("p",oid)
                result=VoicePractice(self.s.practice,evaluate).run("p",a["attempt_id"],IO(),
                       reviewer="deepseek:deepseek-flash",formative=True)
                self.assertTrue(result["recorded"])
                self.assertEqual(result["rating"],"ungraded")
                self.assertEqual(result["acoustic_status"],"not_assessed")
                self.assertTrue(calls)
                self.assertFalse(self.s.snapshot("p")["outcomes"][oid]["practice"]["all_initial_complete"])
    def test_long_target_not_routable_with_short_recorder(self):
        oid="en.c1.speaking.02.o01"
        self.assertFalse(self.s.practice.target_ready(oid))
        self.assertEqual(self.s.practice.plan_target("p",oid)["action"],"blocked")
    def test_early_role_finish_rejected_for_authored_turn_requirement(self):
        turns=[{"role":"interlocutor","text":"What do you think?"},{"role":"learner","text":"It's useful."}]
        with self.assertRaisesRegex(ValueError,"before learner"):
            role_reply(lambda *_:'{"reply":"Bye","status":"finish"}',{},{"content":"discussion"},turns,
                       level="B1",min_learner_turns=4,max_learner_turns=8)
