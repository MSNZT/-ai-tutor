"""Supplementary listening: scope, hidden playback, formative grading and opt-out."""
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
from guided_extended_listening import load_extended_listening
from guided_transfer import GuidedTransfer,grade_writing,public_task,OPEN_LISTENING_BOUNDS,load_transfer
from guided_listening_desktop import run_listening
from guided_speaking_desktop import run_phase_practice
from guided_test_fixtures import complete_step_fixture,positive_judge
from desktop_protocol import SessionControl

def semantic_fixture(system,user,schema):
    p=json.loads(user)
    return json.dumps({k:{"status":"demonstrated","evidence":p["learner_text"]}
                       for k in schema["required"]})

class ListeningBankTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.task=load_extended_listening(cls.course,"A1")["a1.phase.02"][0]

    def test_inventory_and_unique_scoped_sources(self):
        all_ids=set(); all_sources=set()
        for level,words,criteria,direct in (
                ("A1",363,22,5),("A2",719,28,4),("B1",1173,27,4),("B2",1641,32,5)):
            phases=load_extended_listening(self.course,level)
            tasks=[t for ts in phases.values() for t in ts]
            self.assertEqual(len(tasks),8)
            self.assertEqual(sum(len(t["audio"].split()) for t in tasks),words)
            self.assertEqual(sum(len(t["criteria"]) for t in tasks),criteria)
            targets={o for p in self.course.trajectory[level] for o in p["outcomes"]
                     if o.startswith(f"en.{level.lower()}.listening.")}
            self.assertEqual(len(targets),direct)
            self.assertEqual({t["outcome"] for t in tasks if ".listening." in t["outcome"]},targets)
            old=[t for ts in load_transfer(self.course,level).values() for t in ts]
            old_audio={" ".join(t["audio"].casefold().split()) for t in old if "audio" in t}
            low,high=OPEN_LISTENING_BOUNDS[level]
            for phase,ts in phases.items():
                for t in ts:
                    self.assertIn(t["outcome"],self.course.phase_outcomes(level,phase))
                    self.assertTrue(low<=len(t["audio"].split())<=high)
                    self.assertNotIn(t["id"],all_ids)
                    all_ids.add(t["id"])
                    source=" ".join(t["audio"].casefold().split())
                    self.assertNotIn(source,all_sources)
                    self.assertNotIn(source,old_audio)
                    all_sources.add(source)
                    p=public_task(t)
                    self.assertEqual(p["options"],[])
                    self.assertFalse({"audio","criteria","review_tip","review_summary","answer","word_range"}&set(p))
                    self.assertNotIn(t["audio"],json.dumps(p,ensure_ascii=False))
                    self.assertNotIn(t["review_summary"],json.dumps(p,ensure_ascii=False))
                    if t["genre"]=="combined":
                        self.assertIn("\n\n",p["stimulus"])
        self.assertEqual(load_extended_listening(self.course,"A0"),{})
        self.assertEqual(load_extended_listening(self.course,"C1"),{})

    def test_loader_rejects_bad_scope_leaks_missing_goals_and_bad_criteria(self):
        source=ROOT/"authoring"/"lessons"/"extended_listening.json"
        for change in ("scope","leak","missing_goal","duplicate","russian","too_short","fields"):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as tmp:
                raw=json.loads(source.read_text())
                tasks=raw["levels"]["A1"]["a1.phase.02"]
                t=tasks[0]
                if change=="scope":t["outcome"]="en.b2.listening.01.o01"
                elif change=="leak":t["stimulus"]=t["audio"]
                elif change=="missing_goal":tasks[:]=[x for x in tasks if x["outcome"]!="en.a1.listening.02.o01"]
                elif change=="duplicate":t["criteria"][1]["id"]=t["criteria"][0]["id"]
                elif change=="russian":t["audio"]+=" Привет."
                elif change=="too_short":t["audio"]="Hello there."
                else:t["answer"]="Hidden"
                path=Path(tmp)/"authoring"/"lessons"/"extended_listening.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(raw,ensure_ascii=False))
                course=SimpleNamespace(package=SimpleNamespace(root=Path(tmp)),
                      trajectory=self.course.trajectory,phase_outcomes=self.course.phase_outcomes)
                with self.assertRaises(ValueError):
                    load_extended_listening(course,"A1")

    def test_meaning_not_english_writing_and_grounded_result(self):
        for answer in ("В девять, пять фунтов, школьное мероприятие.",
                       "Nine, five pounds, a school event.",
                       "В девять, £5, school event."):
            def checked(system,user,schema):
                p=json.loads(user)
                self.assertEqual(p["audio_transcript"],self.task["audio"])
                self.assertEqual(p["learner_text"],answer)
                self.assertIn("не оценивай грамматику",system.lower())
                return semantic_fixture(system,user,schema)
            self.assertEqual(grade_writing(self.task,answer,checked)["status"],"demonstrated")
            self.assertEqual(grade_writing(self.task,answer,lambda *_:"{}")["status"],"unavailable")
            def invented(system,user,schema):
                return json.dumps({k:{"status":"demonstrated","evidence":"Invented quote"} for k in schema["required"]})
            self.assertEqual(grade_writing(self.task,answer,invented)["status"],"unavailable")
        self.assertEqual(grade_writing(self.task,"",lambda *_:self.fail("Empty reached judge"))["status"],"invalid_input")
        def uncertain(system,user,schema):
            return json.dumps({k:{"status":"uncertain","evidence":""} for k in schema["required"]})
        self.assertEqual(grade_writing(self.task,"Не уверен.",uncertain)["status"],"unavailable")

    def test_runtime_replay_cap_and_feedback_only_after_commit(self):
        task=self.task
        calls=[]; events=[]; speech=[]; playback=[]; counts=[]
        replies=iter([("replay",""),("replay",""),("answer","В девять, пять фунтов, школьное мероприятие.")])
        offers=iter([task,None])
        def ask(kind,actions,**kw):
            calls.append(actions)
            return next(replies)
        def resolve(tid,**kw):
            self.assertEqual(tid,task["id"])
            self.assertEqual(len(playback),3)
            self.assertNotIn(task["review_summary"],json.dumps(events,ensure_ascii=False))
            return grade_writing(task,kw["answer"],kw["evaluate"])
        def provider(system,user,schema,*,retry=True):
            self.assertFalse(retry)
            return semantic_fixture(system,user,schema)
        h=SimpleNamespace(current_task=None,emit=lambda event,**payload:events.append((event,payload)),
              status=lambda _:None,port=SimpleNamespace(ask=ask),provider=SimpleNamespace(evaluate=provider),
              measure=lambda _,fn:fn())
        runtime=SimpleNamespace(host=h,say=speech.append,play_hidden=lambda x:playback.append(x["cue"]))
        pend=iter([True,False])
        transfer=SimpleNamespace(pending=lambda:next(pend),offer=lambda:next(offers),
                    presented=lambda _:counts.append(len(playback)) or True,resolve=resolve)
        with patch("guided_listening_desktop.GuidedTransfer",return_value=transfer):
            self.assertTrue(run_listening(runtime,None,selected=True))
        self.assertEqual(playback,[task["audio"]]*3)
        self.assertEqual(counts,[1,2,3])
        self.assertIn("replay",calls[0]);self.assertIn("replay",calls[1]);self.assertNotIn("replay",calls[2])
        self.assertNotIn(task["audio"],json.dumps(events,ensure_ascii=False))
        self.assertNotIn(task["audio"]," ".join(speech))
        self.assertTrue(any(event=="feedback" and task["review_summary"] in p["text"] for event,p in events))
        self.assertIsNone(h.current_task)

    def test_provider_failure_never_reveals_review_or_advances(self):
        task=self.task
        events=[];speech=[]; submissions=[]
        def resolve(tid,**kw):
            submissions.append((tid,kw))
            return {"status":"unavailable"}
        h=SimpleNamespace(current_task=None,emit=lambda event,**payload:events.append((event,payload)),
                         status=lambda _:None,port=SimpleNamespace(ask=lambda *a,**kw:("answer","A reply")))
        runtime=SimpleNamespace(host=h,say=speech.append,play_hidden=lambda _:None)
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:task,presented=lambda _:True,resolve=resolve)
        with patch("guided_listening_desktop.GuidedTransfer",return_value=transfer):
            self.assertTrue(run_listening(runtime,None,selected=True))
        self.assertEqual(len(submissions),2)
        self.assertFalse(any(x[1].get("skip") for x in submissions))
        self.assertNotIn(task["review_summary"],json.dumps(events,ensure_ascii=False))
        self.assertIsNone(h.current_task)

    def test_input_attempt_cap_leaves_pending(self):
        task=self.task
        submissions=[];events=[]
        def resolve(tid,**kw):
            submissions.append(kw)
            return {"status":"invalid_input"}
        h=SimpleNamespace(current_task=None,emit=lambda event,**payload:events.append((event,payload)),
              status=lambda _:None,port=SimpleNamespace(ask=lambda *a,**kw:("answer","")))
        runtime=SimpleNamespace(host=h,say=lambda _:None,play_hidden=lambda _:None)
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:task,presented=lambda _:True,resolve=resolve)
        with patch("guided_listening_desktop.GuidedTransfer",return_value=transfer):
            self.assertTrue(run_listening(runtime,None,selected=True))
        self.assertEqual(len(submissions),5)
        self.assertFalse(any(x.get("skip") for x in submissions))
        self.assertNotIn(task["review_summary"],json.dumps(events,ensure_ascii=False))
        self.assertIsNone(h.current_task)

    def test_incomplete_playback_has_no_presentation_or_score(self):
        task=self.task
        def forbidden(*args,**kwargs): self.fail("Incomplete playback reached result store")
        h=SimpleNamespace(current_task=None,emit=lambda *a,**kw:None,status=lambda _:None,
                          port=SimpleNamespace(ask=forbidden))
        def stop(_): raise SessionControl("stopped")
        runtime=SimpleNamespace(host=h,say=lambda _:None,play_hidden=stop)
        transfer=SimpleNamespace(pending=lambda:True,offer=lambda:task,presented=forbidden,resolve=forbidden)
        with patch("guided_listening_desktop.GuidedTransfer",return_value=transfer):
            with self.assertRaises(SessionControl):
                run_listening(runtime,None,selected=True)
        self.assertIsNone(h.current_task)

    def test_menu_selects_listening_only(self):
        class Bank:
            def pending(self):return True
            def skip_all(self):raise AssertionError("Unexpected skip")
        h=SimpleNamespace(emit=lambda *a,**kw:None,status=lambda _:None,
                          port=SimpleNamespace(ask=lambda *a,**kw:("answer","Аудирование")))
        with patch("guided_speaking_desktop.GuidedTransfer",side_effect=[Bank(),Bank(),Bank(),Bank()]), \
             patch("guided_listening_desktop.run_listening",return_value=True) as listen, \
             patch("guided_adaptive_desktop.run_adaptive") as adaptive, \
             patch("guided_speaking_desktop.run_speaking") as oral, \
             patch("guided_speaking_desktop.run_transfer") as general:
            runtime=SimpleNamespace(host=h,say=lambda _:None)
            self.assertTrue(run_phase_practice(runtime,"planner"))
            listen.assert_called_once_with(runtime,"planner",selected=True)
            adaptive.assert_not_called();oral.assert_not_called();general.assert_not_called()

    def test_new_bank_persists_without_route_or_legacy_credit(self):
        # Exercise the real shared result table on an eligible synthetic
        # planner; full route completion remains covered by legacy tests.
        import sqlite3
        from contextlib import contextmanager
        from datetime import datetime,timezone
        db=sqlite3.connect(":memory:")
        db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        @contextmanager
        def connection():
            try:
                yield db
            finally:
                db.commit()
        plan=SimpleNamespace(level="A1",phase="a1.phase.02",route_id="test.route",digest="test.digest",steps={"step":{}})
        store=SimpleNamespace(course=self.course,_connection=connection,_transaction=connection,
                              _now=lambda:datetime.now(timezone.utc))
        planner=SimpleNamespace(plan=plan,store=store,profile="p",_state=lambda db:({"step"},set()),
                                _pending_reply=lambda db,done:False)
        bank=GuidedTransfer(planner,bank="extended_listening")
        task=bank.offer()
        self.assertEqual(task["id"],self.task["id"])
        self.assertEqual(bank.resolve(task["id"],answer="A reply",evaluate=semantic_fixture)["status"],"stale")
        self.assertTrue(bank.presented(task["id"]))
        self.assertEqual(bank.resolve(task["id"],answer="A reply",evaluate=lambda *_:"{}")["status"],"unavailable")
        self.assertEqual(bank.offer()["id"],task["id"])
        self.assertEqual(bank.resolve(task["id"],answer="A reply",evaluate=semantic_fixture)["status"],"demonstrated")
        self.assertNotEqual(bank.offer()["id"],task["id"])
        self.assertTrue(GuidedTransfer(planner).pending())
        self.assertTrue(GuidedTransfer(planner,bank="speaking").pending())
        self.assertTrue(GuidedTransfer(planner,bank="adaptive_speaking").pending())
        rows=bank.snapshot()
        self.assertEqual(rows[0],{"task_id":task["id"],"presentations":1,"result":"demonstrated","independent_mastery":False})
        self.assertNotIn("A reply",str(rows))
        self.assertNotIn(task["audio"],str(rows))
        other=SimpleNamespace(**dict(vars(planner),profile="other"))
        self.assertEqual(GuidedTransfer(other,bank="extended_listening").snapshot(),[])
