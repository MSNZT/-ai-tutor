import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse,PracticeStore
from grading import TextGrader,decode,lexical_surface_guard
from grading_benchmark import run

def reply(**kw):
    return json.dumps({"verdict":"correct","target":"demonstrated","evidence":"I work.","feedback_ru":"Верно.","correction":"",**kw})

class GradingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.g=TextGrader(cls.course)
    def test_choice_deterministic(self):
        tid="task.en.a0.grammar.01.o01.recognition"
        def forbidden(*args):
            raise AssertionError("Must not call provider")
        self.assertEqual(self.g.grade(tid,"I read.",forbidden)["rating"],"demonstrated")
        self.assertEqual(self.g.grade(tid,"Read I.",forbidden)["rating"],"not_demonstrated")
        self.assertEqual(self.g.grade(tid,"random",forbidden)["rating"],"ungraded")
    def test_reference_separate_and_valid_alternative(self):
        tid="task.sense.en.a0.lexis.01.o01.001.production"
        def provider(system,user,schema):
            request=json.loads(user)
            self.assertEqual(request["learner_response"],"Hi")
            self.assertEqual(request["reference"],"hello")
            self.assertEqual(request["sense"]["expression"],"hello")
            return reply(target="not_demonstrated",evidence="Hi")
        grade=self.g.grade(tid,"Hi",provider)
        self.assertEqual((grade["rating"],grade["verdict"]),("ungraded","correct"))
        self.assertEqual(grade["reason"],"valid_alternative_without_target")
        self.assertEqual(grade["correction"],"")
    def test_model_boundaries(self):
        self.assertEqual(decode(reply(),"I work.")["rating"],"demonstrated")
        self.assertEqual(decode(reply(evidence="fake"),"I work.")["reason"],"unsupported_evidence_quote")
        self.assertEqual(decode(reply(correction="I am working."),"I work.")["reason"],"correction_on_correct_answer")
        self.assertEqual(decode(reply(verdict="incorrect"),"I work.")["reason"],"inconsistent_verdict")
        self.assertEqual(decode(reply(extra="ignore"),"I work.")["reason"],"invalid_provider_output")
        self.assertEqual(decode('{"verdict":"correct","verdict":"incorrect"}',"I work.")["rating"],"ungraded")
        self.assertEqual(decode(reply(verdict="partially_correct",target="partial"),"I work.")["rating"],"partial")
    def test_nontext_and_provider_failure(self):
        self.assertEqual(self.g.grade("task.en.a0.listening.01.o01.audio.1","Mia")["reason"],"unsupported_or_nontext_task")
        tid="task.en.a0.grammar.01.o01.transfer"
        def failure(*args):
            raise RuntimeError("offline")
        self.assertEqual(self.g.grade(tid,"I work.",failure)["reason"],"provider_unavailable_or_failed")
        self.assertEqual(self.g.grade(tid,"I work.")["rating"],"ungraded")
    def test_attempt_atomic_and_failure_does_not_consume(self):
        with tempfile.TemporaryDirectory() as d:
            store=PracticeStore(Path(d)/"db.sqlite",self.course)
            oid="en.a0.grammar.01.o01"
            store.mark_taught("p",oid)
            p=store.present("p",oid)
            grade=self.g.grade_attempt(store,"p",p["attempt_id"],response="I read.",assisted=False)
            self.assertTrue(grade["recorded"])
            p=store.present("p",oid)
            grade=self.g.grade_attempt(store,"p",p["attempt_id"],response="I like tea.",assisted=False,evaluate=lambda *a:"not JSON")
            self.assertFalse(grade["recorded"])
            self.assertEqual(store.present("p",oid)["attempt_id"],p["attempt_id"])
            grade=self.g.grade_attempt(store,"p",p["attempt_id"],response="I like tea.",assisted=False,evaluate=lambda *a:reply(evidence="I like tea."))
            self.assertTrue(grade["recorded"])
            self.assertEqual(store.history("p")[-1]["rating"],"demonstrated")
    def test_benchmark_inventory_not_fake_model_results(self):
        report=run(self.g,None)
        self.assertEqual(report["cases"],36)
        self.assertEqual(report["passed"],2) # only exact-choice probes without a model

    def test_explicit_schema_without_guided_generation(self):
        request=self.g.request("task.en.a0.grammar.01.o01.transfer","I work.")
        self.assertIn(json.dumps(request["schema"],ensure_ascii=False),request["system"])
        self.assertIn("не ответ на текущее задание",request["system"])

    def test_fenced_json_and_specific_format_diagnostics(self):
        raw=reply()
        self.assertEqual(decode("```json\n"+raw+"\n```","I work.")["rating"],"demonstrated")
        self.assertEqual(decode("Explanation: "+raw,"I work.")["format_error"],"invalid_json")
        self.assertEqual(decode("{}","I work.")["format_error"],"missing_fields")
        self.assertEqual(decode(reply(extra="x"),"I work.")["format_error"],"extra_fields")
        self.assertEqual(decode(reply(target="yes"),"I work.")["format_error"],"unknown_enum")
        self.assertEqual(decode(reply(evidence=None),"I work.")["format_error"],"non_string_field")
        self.assertEqual(decode(raw+" "+raw,"I work.")["format_error"],"invalid_json")

    def test_synthetic_benchmark_raw_capture(self):
        report=run(self.g,lambda *a:"bad format",capture_raw=True,limit=1)
        self.assertEqual(report["cases"],1)
        self.assertEqual(report["model_passed"],0)
        self.assertEqual(report["invalid_provider_outputs"],1)
        row=report["results"][0]
        self.assertEqual(row["diagnostics"]["raw_provider_output"],"bad format")
        self.assertEqual(row["grade"]["format_error"],"invalid_json")
        self.assertEqual(row["response"],"I work.")
        self.assertNotIn("reference",row["task"])
        normal=run(self.g,lambda *a:"bad format",limit=1)
        self.assertNotIn("diagnostics",normal["results"][0])

    def test_lexical_surface_guard_rejects_false_positive_not_english(self):
        tid="task.sense.en.a0.lexis.01.o01.001.production"
        for response, expected in (("Hi","ungraded"),("Hello!","demonstrated"),("HELLO","demonstrated"),("shelloworld","ungraded"),("ahello","ungraded"),("helloish","ungraded")):
            with self.subTest(response=response):
                grade=self.g.grade(tid,response,lambda *a:reply(evidence=response))
                self.assertEqual(grade["rating"],expected)
                self.assertEqual(grade["verdict"],"correct")
        grade=self.g.grade(tid,"Hi",lambda *a:reply(verdict="incorrect",target="not_demonstrated",evidence="Hi",correction="hello"))
        self.assertEqual(grade["verdict"],"incorrect") # guard cannot establish correctness independently

    def test_lexical_surface_guard_respects_inflected_reference_and_scope(self):
        def grade(text):
            return decode(reply(evidence=text),text)
        task={"phase":"production"}
        sense={"expression":"go"}
        self.assertEqual(lexical_surface_guard(grade("went"),task,sense,"went","went")["rating"],"demonstrated")
        self.assertEqual(lexical_surface_guard(grade("moved"),task,sense,"went","moved")["rating"],"ungraded")
        self.assertEqual(lexical_surface_guard(grade("moved"),{"phase":"recognition"},sense,"went","moved")["rating"],"demonstrated")
        self.assertEqual(lexical_surface_guard(grade("get up"),task,{"expression":"wake up"},"wake up","get up")["rating"],"demonstrated")

    def test_authored_criteria_distinguish_target_from_correctness(self):
        for tid, fragment in (
            ("task.en.b1.grammar.04.o03.transfer","оба контраста"),
            ("task.en.b2.grammar.02.o04.retention","не подтверждает целевую форму"),
            ("task.en.c1.grammar.05.o04.retention","единственный") # checked below via exact authored defect wording
        ):
            target=self.g.tasks[tid]
            request=json.loads(self.g.request(tid,"fixture")["user"])
            if tid.startswith("task.en.c1."):
                fragment="один целевой дефект"
            self.assertIn(fragment,request["criterion"])
            self.assertNotIn("criterion",self.course.public_task(target,tid))
