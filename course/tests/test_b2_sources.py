"""B2 phase 02 authored contract, optional transfer and phase persistence."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan
from guided_transfer import GuidedTransfer,load_transfer,public_task,grade_writing
from course_session import CourseSession
from guided_test_fixtures import complete_step_fixture,positive_judge
from free_talk import available
from ui_catalog import DEFAULT_PROFILE,public_dashboard

SIDE=json.loads((ROOT/"authoring/lessons/b2_sources_authoring.json").read_bytes())
FIRST=json.loads((ROOT/"authoring/lessons/b2_decisions_authoring.json").read_bytes())

class B2SourcesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plan=LessonPlan(cls.course,"B2","b2.phase.02")

    def test_exact_scope_and_transfer_contract(self):
        plan=self.plan
        self.assertEqual(plan.previous.digest,FIRST["route_sha256"])
        self.assertEqual(plan.digest,SIDE["route_sha256"])
        self.assertEqual(len(plan.lessons),19)
        self.assertEqual(len(plan.steps),58)
        scope=set(self.course.phase_outcomes("B2",plan.phase))
        self.assertEqual(len(scope),17)
        links=self.course.guided_skills.bindings[plan.route_id]
        conversations=self.course.guided_skills.conversations[plan.route_id]
        self.assertEqual(set(links)|set(conversations),set(plan.steps))
        self.assertFalse(set(links)&set(conversations))
        self.assertEqual(len(links),41)
        self.assertEqual(len(conversations),17)
        self.assertEqual(sum(len(x) for x in SIDE["fixtures"].values()),55)
        skills=self.course.guided_skills.skills
        exposed={skills[s].outcome for b in links.values() if b.evidence=="exposure"
                 for v in b.variants.values() for s in v}
        applied={skills[s].outcome for b in links.values() if b.evidence=="application"
                 for v in b.variants.values() for s in v}
        for sid,binding in conversations.items():
            step=plan.steps[sid][1]
            self.assertEqual(len(binding.components),len(step["cues"]))
            self.assertEqual(len(SIDE["fixtures"][sid]),len(step["cues"]))
            applied.add(self.course.targets[step["target"]]["outcome_id"])
        self.assertEqual(exposed,scope)
        self.assertEqual(applied,scope)
        self.assertEqual({skills[s].outcome for b in links.values()
                          if b.evidence=="application" and b.mode=="synthesized_listening"
                          for v in b.variants.values() for s in v},
                         {"en.b2.listening.01.o02","en.b2.listening.01.o03"})
        transfers=load_transfer(self.course,"B2")
        self.assertEqual(len(transfers["b2.phase.01"]),5)
        self.assertEqual(len(transfers[plan.phase]),10)
        cues={s.get("cue") for _,s in plan.steps.values()}
        for task in transfers[plan.phase]:
            self.assertFalse({"audio","answer","criteria","feedback"}&set(public_task(task)))
            if task["kind"]=="listening":
                self.assertNotIn(task["audio"],cues)
                self.assertFalse(public_task(task)["stimulus"])

    def test_full_two_phase_fixture_and_optional_transfer(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b2.sqlite"
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            b1=session.guided_planner(DEFAULT_PROFILE,"B1","b1.phase.01")
            prior=b1.history_snapshot()
            for phase,side in (("b2.phase.01",FIRST),("b2.phase.02",SIDE)):
                planner=session.guided_planner(DEFAULT_PROFILE,"B2",phase)
                transfer=GuidedTransfer(planner)
                self.assertFalse(transfer.pending())
                seen=set()
                while True:
                    action=planner.next()
                    if action["action"]=="guided_route_complete":
                        break
                    step=action["step"]
                    self.assertNotIn(step["id"],seen)
                    seen.add(step["id"])
                    if step["kind"]=="conversation":
                        turns=[]
                        for cue,response in zip(step["cues"],side["fixtures"][step["id"]]):
                            turns.extend(({"role":"interlocutor","text":cue},
                                          {"role":"learner","text":response,"confirmed":True}))
                        result=planner.observe_conversation(step["id"],turns=turns,
                                     evaluate=positive_judge,transcript_reviewed=True,queue_reply=True)
                        self.assertTrue(result["accepted"],step["id"])
                        self.assertEqual(result["acoustic_status"],"not_assessed")
                        if step["closing"]:
                            planner.acknowledge_reply(step["id"])
                    else:
                        complete_step_fixture(self,planner,step)
                self.assertEqual(planner.completed(),seen)
                self.assertEqual(len(seen),48 if phase.endswith("01") else 58)
                if phase.endswith("01"):
                    self.assertTrue(transfer.pending())
                    self.assertTrue(transfer.skip_all())
                    self.assertFalse(transfer.pending())
                else:
                    self.assertTrue(transfer.pending())
                    for _ in range(2):
                        task=transfer.offer()
                        self.assertEqual(task["kind"],"listening")
                        self.assertTrue(transfer.presented(task["id"]))
                        self.assertEqual(transfer.resolve(task["id"],answer=task["answer"])["status"],"demonstrated")
                    self.assertTrue(transfer.skip_all())
                    self.assertTrue(all(not row["independent_mastery"] for row in transfer.snapshot()))
            self.assertEqual(b1.history_snapshot(),prior)
            self.assertEqual(session.practice.history(DEFAULT_PROFILE),[])
            dash=public_dashboard(db,ROOT,level="B2")
            self.assertEqual(dash["totals"]["completed_steps"],106)
            self.assertEqual(dash["mastery_status"],"not_validated")
            self.assertEqual(len(dash["current"]["topics"]),9)

    def test_writing_evidence_must_come_from_answer(self):
        task=load_transfer(self.course,"B2")["b2.phase.02"][2]
        answer=("The pilot assessed the new appointment form. "
                "Thirty-six of fifty visitors completed it independently, nine asked for help, and five abandoned it. "
                "There are no comparable data for the old form. "
                "A comparison using similar tasks and interviews about difficulties is recommended.")
        evidence={"purpose":"The pilot assessed the new appointment form.",
                  "findings":"Thirty-six of fifty visitors completed it independently, nine asked for help, and five abandoned it.",
                  "limitation":"There are no comparable data for the old form.",
                  "recommendation":"A comparison using similar tasks and interviews about difficulties is recommended."}
        def judge(system,user,schema):
            self.assertEqual(json.loads(user)["level"],"B2")
            return json.dumps({k:{"status":"demonstrated","evidence":v} for k,v in evidence.items()})
        self.assertEqual(grade_writing(task,answer,judge)["status"],"demonstrated")
        self.assertEqual(grade_writing(task,answer,lambda *_:json.dumps(
            {k:{"status":"demonstrated","evidence":"invented quotation"} for k in evidence}))["status"],"unavailable")
