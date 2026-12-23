"""Final B2 phase: actual modalities and explicit acoustic limits."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from lesson_planner import LessonPlan
from course_session import CourseSession
from guided_conversation import grade_conversation
from guided_transfer import load_transfer,public_task,GuidedTransfer
from guided_test_fixtures import positive_judge,complete_step_fixture,create_ui_profile
from ui_catalog import public_dashboard

SIDE=json.loads((ROOT/"authoring/lessons/b2_realworld_authoring.json").read_bytes())

class B2RealworldTests(unittest.TestCase):
    def test_scope_and_formative_modality_contract(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"b2.sqlite",ROOT,allow_draft=True).practice
            course=store.course
            plan=LessonPlan(course,"B2","b2.phase.04")
            self.assertEqual(plan.digest,SIDE["route_sha256"])
            self.assertEqual(len(plan.lessons),12)
            self.assertEqual(len(plan.steps),37)
            scope=set(course.phase_outcomes("B2",plan.phase))
            links=course.guided_skills.bindings[plan.route_id]
            bindings=course.guided_skills.conversations[plan.route_id]
            self.assertEqual(set(links)|set(bindings),set(plan.steps))
            self.assertEqual(len(links),25)
            self.assertEqual(len(bindings),12)
            exposed={course.guided_skills.skills[s].outcome for b in links.values()
                     if b.evidence=="exposure" for v in b.variants.values() for s in v}
            applied={course.guided_skills.skills[s].outcome for b in links.values()
                     if b.evidence=="application" for v in b.variants.values() for s in v}
            self.assertEqual(exposed,scope)
            rehearsal={"en.b2.phonology.01.o02"}
            self.assertEqual(applied,scope-set(SIDE["preparation_only"])-rehearsal)
            self.assertTrue(rehearsal<={course.guided_skills.skills[s].outcome for b in links.values()
                                       if b.mode=="phonetic_rehearsal" and b.evidence=="exposure"
                                       for v in b.variants.values() for s in v})
            self.assertFalse(any(b.mode=="phonetic_rehearsal" and b.evidence=="application"
                                 for b in links.values()))
            for sid,binding in bindings.items():
                with self.subTest(step=sid):
                    step=plan.steps[sid][1]
                    history=[]
                    for cue,response in zip(step["cues"],SIDE["fixtures"][sid],strict=True):
                        history.extend(({"role":"interlocutor","text":cue},
                                        {"role":"learner","text":response,"confirmed":True}))
                    result=grade_conversation(store,step,history,positive_judge,level="B2",components=binding.components)
                    self.assertTrue(result["accepted"])
                    self.assertEqual(result["acoustic_status"],"not_assessed")
            self.assertEqual({course.guided_skills.skills[s].outcome for b in links.values()
                              if b.evidence=="application" and b.mode=="synthesized_listening"
                              for v in b.variants.values() for s in v},
                             {"en.b2.listening.02.o01","en.b2.listening.02.o02","en.b2.integration.01.o01"})
            tasks=load_transfer(course,"B2")[plan.phase]
            self.assertEqual(len(tasks),9)
            self.assertEqual(sum(t["kind"]=="listening" for t in tasks),3)
            dual=next(t for t in tasks if "written_source" in t)
            self.assertEqual(public_task(dual)["stimulus"],dual["written_source"])
            self.assertNotIn(dual["audio"],str(public_task(dual)))
            for task in tasks:
                self.assertFalse({"audio","criteria","answer","feedback"}&set(public_task(task)))

    def test_all_four_phases_keep_transfer_separate_from_mastery(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"b2.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            profile=create_ui_profile(session)
            prior=session.guided_planner(profile,"B1","b1.phase.01").history_snapshot()
            counts=[]
            for phase,name in (("01","decisions"),("02","sources"),("03","arguments"),("04","realworld")):
                side=json.loads((ROOT/f"authoring/lessons/b2_{name}_authoring.json").read_bytes())
                planner=session.guided_planner(profile,"B2",f"b2.phase.{phase}")
                while True:
                    action=planner.next()
                    if action["action"]=="guided_route_complete":
                        break
                    step=action["step"]
                    if step["kind"]=="conversation":
                        turns=[]
                        for cue,response in zip(step["cues"],side["fixtures"][step["id"]],strict=True):
                            turns.extend(({"role":"interlocutor","text":cue},
                                          {"role":"learner","text":response,"confirmed":True}))
                        result=planner.observe_conversation(step["id"],turns=turns,evaluate=positive_judge,
                                                            transcript_reviewed=True,queue_reply=True)
                        self.assertTrue(result["accepted"],step["id"])
                        if step["closing"]:
                            planner.acknowledge_reply(step["id"])
                    else:
                        complete_step_fixture(self,planner,step)
                counts.append(len(planner.completed()))
                transfer=GuidedTransfer(planner)
                if phase=="04":
                    for _ in range(3):
                        task=transfer.offer()
                        self.assertEqual(task["kind"],"listening")
                        self.assertTrue(transfer.presented(task["id"]))
                        self.assertEqual(transfer.resolve(task["id"],answer=task["answer"])["status"],"demonstrated")
                self.assertTrue(transfer.skip_all())
            self.assertEqual(counts,[48,58,63,37])
            self.assertEqual(session.guided_planner(profile,"B1","b1.phase.01").history_snapshot(),prior)
            dashboard=public_dashboard(db,ROOT,level="B2")
            self.assertEqual(dashboard["totals"]["completed_steps"],206)
            self.assertEqual(dashboard["mastery_status"],"not_validated")
            self.assertEqual(session.practice.history(profile),[])
            observations=session.snapshot(profile)["guided_transfer"]
            self.assertTrue(any(x["task_id"]=="b2.transfer.04.combined_sources" and x["result"]=="demonstrated" for x in observations))
            self.assertTrue(all(not x["independent_mastery"] for x in observations))
