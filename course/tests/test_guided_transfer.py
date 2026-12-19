"""Transfer authoring, evidence and persistence regressions (no actual LLM)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_transfer import GuidedTransfer,load_transfer,public_task,grade_writing
from lesson_planner import LessonPlan
from guided_test_fixtures import complete_step_fixture,positive_judge
from test_a1_session_flow import RESPONSES
from ui_catalog import public_dashboard,DEFAULT_PROFILE

class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"transfer.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.course=self.session.practice.course
        self.phases=load_transfer(self.course)

    def test_scope_and_unseen_audio_public_payload(self):
        known=set()
        from lesson_planner import normalize
        for phase in self.course.trajectory["A1"]:
            plan=LessonPlan(self.course,"A1",phase["id"])
            for _,step in plan.steps.values():
                if step.get("cue"):
                    known.add(normalize(step["cue"]))
                known.update(normalize(c) for c in step.get("cues",[]))
        tasks=[t for phase in self.phases.values() for t in phase]
        self.assertEqual(len(tasks),26)
        self.assertEqual(sum(t["kind"]=="reading" for t in tasks),8)
        self.assertEqual(sum(t["kind"]=="listening" for t in tasks),8)
        self.assertEqual(sum(t["kind"]=="listening_open" for t in tasks),3)
        self.assertEqual(sum(t["kind"]=="writing" for t in tasks),7)
        for t in tasks:
            p=public_task(t)
            self.assertFalse({"criteria","audio","answer","feedback"} & set(p))
            if t["kind"]=="listening":
                self.assertEqual(p["stimulus"],"")
                self.assertNotIn(normalize(t["audio"]),known)
                self.assertIn(t["answer"],p["options"])

    def test_writing_accepts_different_answers_and_rejects_bad_evidence(self):
        task=next(t for t in self.phases["a1.phase.04"] if t["id"]=="a1.transfer.04.reply")
        answer="Eleven is good for me. I'll bring my dictionary. Which entrance?"
        def judge(system,user,schema):
            payload=json.loads(user)
            self.assertEqual(payload["learner_text"],answer)
            self.assertNotIn("answer",payload)
            quotes={"time":"Eleven","dictionary":"I'll bring my dictionary","question":"Which entrance?","clarity":answer}
            return json.dumps({k:{"status":"demonstrated","evidence":quotes[k]} for k in schema["required"]})
        self.assertEqual(grade_writing(task,answer,judge)["status"],"demonstrated")
        self.assertEqual(grade_writing(task,answer,lambda *_:"{}")["status"],"unavailable")
        self.assertEqual(grade_writing(task,answer,lambda *_:json.dumps({c["id"]:{"status":"demonstrated","evidence":"Sunday at eleven"} for c in task["criteria"]}))["status"],"unavailable")
        self.assertEqual(grade_writing(task,"Не знаю",judge)["status"],"invalid_input")
        self.assertEqual(grade_writing(task,answer,lambda *_:json.dumps({c["id"]:{"status":"uncertain","evidence":""} for c in task["criteria"]}))["status"],"unavailable")
        self.assertEqual(grade_writing(task,"Eleven works.",lambda *_:json.dumps({c["id"]:{"status":"missing","evidence":""} for c in task["criteria"]}))["status"],"needs_review")

    def test_not_eligible_before_phase_completion(self):
        planner=self.session.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01")
        transfer=GuidedTransfer(planner)
        self.assertFalse(transfer.pending())
        self.assertIsNone(transfer.offer())
        self.assertEqual(transfer.resolve("a1.transfer.01.profile",skip=True)["status"],"stale")

    def test_optional_transfer_persists_and_does_not_change_route_progress(self):
        public_dashboard(self.db,ROOT)
        planner=self.session.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01")
        while planner.next()["action"]=="guided_step":
            step=planner.next()["step"]
            if step["kind"]=="conversation":
                turns=[]
                for cue,answer in zip(step["cues"],RESPONSES[step["id"]]):
                    turns.extend(({"role":"interlocutor","text":cue},{"role":"learner","text":answer,"confirmed":True}))
                self.assertTrue(planner.observe_conversation(step["id"],turns=turns,evaluate=positive_judge)["accepted"])
            else:
                complete_step_fixture(self,planner,step)
        done=planner.completed()
        transfer=GuidedTransfer(planner)
        task=transfer.offer()
        self.assertTrue(transfer.pending())
        self.assertEqual(transfer.resolve(task["id"],answer="Hi",evaluate=lambda *_:"{}")["status"],"stale")
        self.assertTrue(transfer.presented(task["id"]))
        self.assertEqual(transfer.resolve(task["id"],answer="Hi",evaluate=lambda *_:"{}")["status"],"unavailable")
        self.assertEqual(transfer.offer()["id"],task["id"])
        self.assertEqual(transfer.resolve(task["id"],skip=True)["status"],"skipped")
        self.assertEqual(transfer.resolve(task["id"],skip=True)["status"],"stale")
        reopened=CourseSession(self.db,ROOT,allow_draft=True)
        p2=reopened.guided_planner(DEFAULT_PROFILE,"A1","a1.phase.01")
        t2=GuidedTransfer(p2)
        second=t2.offer()
        self.assertNotEqual(second["id"],task["id"])
        self.assertTrue(t2.skip_all())
        self.assertEqual(t2.resolve(second["id"],skip=True)["status"],"stale")
        self.assertFalse(t2.pending())
        self.assertEqual(p2.completed(),done)
        self.assertEqual(reopened.practice.history(DEFAULT_PROFILE),[])
        self.assertTrue(all(not r["independent_mastery"] for r in t2.snapshot()))
        self.assertEqual([r["result"] for r in t2.snapshot()],["skipped","skipped","skipped","skipped"])
        self.assertEqual([r["presentations"] for r in t2.snapshot()],[1,0,0,0])
        reopened.delete_profile(DEFAULT_PROFILE)
        self.assertEqual(t2.snapshot(),[])


    def test_runtime_audio_hidden_and_writing_has_no_timeout(self):
        from guided_transfer_desktop import run_transfer
        from types import SimpleNamespace
        from unittest.mock import patch
        phase=self.phases["a1.phase.02"]
        audio=phase[0]
        writing=next(t for t in phase if t["kind"]=="writing")
        tasks=iter([audio,writing,None])
        captured=[]
        spoken=[]
        events=[]
        requests=[]
        responses=iter([("answer","Начать"),("replay",""),("answer",audio["answer"]),("answer","Could I have water?\nDo you have any apple juice? Thanks!")])
        def ask(kind,actions,**kw):
            requests.append((kind,actions,kw))
            return next(responses)
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:next(tasks),
            presented=lambda tid:True,
            resolve=lambda tid,**kw:{"status":"demonstrated","feedback":audio["feedback"]})
        host=SimpleNamespace(emit=lambda event,**payload:events.append((event,payload)),
            status=lambda _:None,port=SimpleNamespace(ask=ask),evaluate=lambda *_:None,current_task=None)
        runtime=SimpleNamespace(host=host,say=spoken.append,play_hidden=lambda x:captured.append(x["cue"]))
        with patch("guided_transfer_desktop.GuidedTransfer",return_value=transfer):
            planner=SimpleNamespace(plan=SimpleNamespace(level="A1"))
            self.assertTrue(run_transfer(runtime,planner))
        self.assertEqual(captured,[audio["audio"],audio["audio"]])
        self.assertNotIn(audio["audio"]," ".join(spoken))
        self.assertNotIn(audio["audio"],json.dumps(events,ensure_ascii=False))
        self.assertTrue(all(not kw for _,_,kw in requests))
        self.assertIsNone(host.current_task)
