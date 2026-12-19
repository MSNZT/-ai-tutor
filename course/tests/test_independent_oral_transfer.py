"""Original speaking scenarios, reviewed microphone turns and scoped evidence."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from course_session import CourseSession
from guided_speaking_transfer import load_speaking,grade_speaking,valid_turn
from guided_transfer import GuidedTransfer
from guided_speaking_desktop import run_speaking,run_phase_practice
from guided_test_fixtures import complete_step_fixture,positive_judge
from test_a1_session_flow import RESPONSES

def reviewed(text):
    return {"text":text,"confirmed":True,"transcript_reviewed":True}

ANSWERS=[reviewed("I'm Alex. I live in Berlin."),
         reviewed("I make breakfast and read the news."),
         reviewed("I live with my brother.")]

def judge(system,user,schema):
    payload=json.loads(user)
    return json.dumps({key:{"status":"demonstrated",
                    "evidence":payload["turns"][c["turn"]-1]["learner"]}
                    for key,c in payload["criteria"].items()})

class OralContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.task=load_speaking(cls.course,"A1")["a1.phase.01"][0]

    def test_inventory_and_all_direct_speaking_outcomes(self):
        for level,count,turns in (("A1",7,20),("A2",6,18),("B1",5,16),("B2",6,24)):
            phases=load_speaking(self.course,level)
            tasks=[t for ts in phases.values() for t in ts]
            self.assertEqual(len(tasks),count)
            self.assertEqual(sum(len(t["turns"]) for t in tasks),turns)
            expected={oid for p in self.course.trajectory[level] for oid in p["outcomes"]
                      if oid.startswith(f"en.{level.lower()}.speaking.")}
            self.assertEqual({t["outcome"] for t in tasks if ".speaking." in t["outcome"]},expected)
            self.assertEqual(len({t["id"] for t in tasks}),count)
            for phase,ts in phases.items():
                for t in ts:
                    self.assertIn(t["outcome"],self.course.phase_outcomes(level,phase))
                    self.assertEqual({c["turn"] for c in t["criteria"]},set(range(1,len(t["turns"])+1)))
                    self.assertNotIn("answer",t)
        self.assertEqual(load_speaking(self.course,"A0"),{})
        self.assertEqual(load_speaking(self.course,"C1"),{})

    def test_rejects_unconfirmed_partial_typed_and_echoed_turns(self):
        task=self.task
        def forbidden(*args):
            self.fail("Invalid or unreviewed learner response reached evaluator")
        for turns in (None,"I live in Berlin.",ANSWERS[:2],
                      [dict(ANSWERS[0],confirmed=False),*ANSWERS[1:]],
                      [dict(ANSWERS[0],transcript_reviewed=False),*ANSWERS[1:]],
                      [reviewed("Я живу в Берлине."),*ANSWERS[1:]],
                      [reviewed(task["turns"][0]),*ANSWERS[1:]]):
            self.assertEqual(grade_speaking(task,turns,forbidden)["status"],"invalid_input")
        self.assertFalse(valid_turn(task,0,{"text":"Hi","confirmed":True,"transcript_reviewed":True,"wav":b"x"}))

    def test_grounded_per_turn_evidence(self):
        task=self.task
        def checked(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["level"],"A1")
            self.assertIn("не оценивай произношение",system.lower())
            self.assertEqual([x["learner"] for x in payload["turns"]],[x["text"] for x in ANSWERS])
            self.assertEqual(set(payload["turns"][0]),{"turn","interlocutor","learner"})
            return judge(system,user,schema)
        good=grade_speaking(task,ANSWERS,checked)
        self.assertEqual(good["status"],"demonstrated")
        self.assertEqual(len(good["strengths"]),3)
        def wrong_turn(system,user,schema):
            rows=json.loads(judge(system,user,schema))
            rows["first"]["evidence"]=ANSWERS[1]["text"]
            return json.dumps(rows)
        self.assertEqual(grade_speaking(task,ANSWERS,wrong_turn)["status"],"unavailable")
        self.assertEqual(grade_speaking(task,ANSWERS,lambda *_:"{}")["status"],"unavailable")
        def missing(system,user,schema):
            rows=json.loads(judge(system,user,schema))
            rows["second"]={"status":"missing","evidence":""}
            return json.dumps(rows)
        partial=grade_speaking(task,ANSWERS,missing)
        self.assertEqual(partial["status"],"needs_review")
        self.assertEqual(partial["missing"],[task["criteria"][1]["label"]])
        self.assertEqual(len(partial["strengths"]),2)

    def test_runtime_requires_confirmation_and_keeps_cues_sequential(self):
        task=self.task
        tasks=iter([task,None])
        samples=iter([{"text":"I'm Alice. I live in Berlin.","confirmed":True,"transcript_reviewed":False},
                      ANSWERS[1],ANSWERS[2]])
        requests=[];events=[];speech=[];recorded=[]
        def ask(kind,actions,**kw):
            requests.append((kind,actions,kw))
            self.assertEqual(kind,"confirm")
            return "confirm",ANSWERS[0]["text"]
        def resolve(tid,**kw):
            self.assertEqual(tid,task["id"])
            recorded.extend(kw["spoken"])
            return grade_speaking(task,kw["spoken"],judge)
        host=SimpleNamespace(current_task=None,emit=lambda event,**payload:events.append((event,payload)),
                             status=lambda _:None,evaluate=judge,port=SimpleNamespace(ask=ask))
        runtime=SimpleNamespace(host=host,say=speech.append,capture=lambda step:next(samples))
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:next(tasks),
                                 presented=lambda _:True,resolve=resolve)
        with patch("guided_speaking_desktop.GuidedTransfer",return_value=transfer):
            self.assertTrue(run_speaking(runtime,None,selected=True))
        self.assertEqual(recorded,ANSWERS)
        self.assertEqual(len(requests),1)
        self.assertEqual([x for x in speech if x in task["turns"]],task["turns"])
        public=[x for event,x in events if event=="task"]
        self.assertTrue(all(x["oral"] for x in public))
        self.assertTrue(all(x["options"]==[] for x in public))
        self.assertFalse(any(c["rubric"] in json.dumps(public,ensure_ascii=False) for c in task["criteria"]))
        self.assertIsNone(host.current_task)

    def test_phase_menu_selects_one_bank(self):
        class Bank:
            def pending(self):
                return True
            def skip_all(self):
                raise AssertionError("Unexpected skip")
        host=SimpleNamespace(emit=lambda *a,**kw:None,status=lambda _:None,
                             port=SimpleNamespace(ask=lambda *a,**kw:("answer","Говорение")))
        runtime=SimpleNamespace(host=host,say=lambda _:None)
        with patch("guided_speaking_desktop.GuidedTransfer",side_effect=[Bank(),Bank(),SimpleNamespace(pending=lambda:False),SimpleNamespace(pending=lambda:False)]), \
             patch("guided_speaking_desktop.run_speaking",return_value=True) as oral, \
             patch("guided_speaking_desktop.run_transfer") as general:
            self.assertTrue(run_phase_practice(runtime,"planner"))
            oral.assert_called_once_with(runtime,"planner",selected=True)
            general.assert_not_called()

class OralPersistenceTests(unittest.TestCase):
    def test_banks_are_separate_and_no_route_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"oral.sqlite"
            session=CourseSession(path,ROOT,allow_draft=True)
            planner=session.guided_planner("p","A1","a1.phase.01")
            oral=GuidedTransfer(planner,bank="speaking")
            self.assertIsNone(oral.offer())
            while planner.next()["action"]=="guided_step":
                step=planner.next()["step"]
                if step["kind"]=="conversation":
                    turns=[]
                    for cue,answer in zip(step["cues"],RESPONSES[step["id"]]):
                        turns.extend(({"role":"interlocutor","text":cue},
                                      {"role":"learner","text":answer,"confirmed":True}))
                    self.assertTrue(planner.observe_conversation(step["id"],turns=turns,
                                                                  evaluate=positive_judge)["accepted"])
                else:
                    complete_step_fixture(self,planner,step)
            before=planner.completed()
            general=GuidedTransfer(planner)
            self.assertTrue(general.pending())
            task=oral.offer()
            self.assertEqual(oral.resolve(task["id"],spoken=ANSWERS,evaluate=judge)["status"],"stale")
            self.assertTrue(oral.presented(task["id"]))
            self.assertEqual(oral.resolve(task["id"],answer="A typed answer",evaluate=judge)["status"],"invalid_input")
            self.assertEqual(oral.resolve(task["id"],spoken=ANSWERS,evaluate=judge)["status"],"demonstrated")
            self.assertFalse(oral.pending())
            self.assertTrue(general.pending())
            self.assertEqual(planner.completed(),before)
            self.assertEqual(session.practice.history("p"),[])
            reopened=CourseSession(path,ROOT,allow_draft=True)
            restored=GuidedTransfer(reopened.guided_planner("p","A1","a1.phase.01"),bank="speaking")
            self.assertFalse(restored.pending())
            rows=restored.snapshot()
            self.assertEqual(rows,[{"task_id":task["id"],"presentations":1,
                                    "result":"demonstrated","independent_mastery":False}])
            self.assertNotIn(ANSWERS[0]["text"],str(rows))
            self.assertEqual(GuidedTransfer(reopened.guided_planner("other","A1","a1.phase.01"),
                                             bank="speaking").snapshot(),[])
            reopened.delete_profile("p")
            self.assertEqual(restored.snapshot(),[])
