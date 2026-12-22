"""Model-free end-to-end A0 regression through the desktop protocol.

Run in a separate CI job: all 95 authored lessons, no direct completion
writes, real SQLite, real guided runtime, mock audio transport and judge.
This does not test a microphone, synthesis, recognition or proficiency.
"""
import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tests"))

from beta_report import BetaReport
from course_session import CourseSession
from desktop_lesson import DesktopLesson
from desktop_protocol import DesktopPort
from guided_test_fixtures import dialogue_responses,positive_judge
from lesson_planner import LessonPlan,input_mode,select_guided_phase
from voice_practice import FORMATIVE_CAPABILITIES

PHASES=tuple("a0.phase.%02d"%i for i in range(1,5))

class FixtureProvider:
    reviewer="local:fixture"
    def evaluate(self,system,user,schema):
        return positive_judge(system,user,schema)

class DesktopHarness:
    def __init__(self,test,session,planner,lesson,report,*,reviewed=False,followup=False):
        self.test=test
        self.session=session
        self.planner=planner
        self.lesson=lesson
        self.events=[]
        self.spoken=[]
        self.current=None
        self.dialogue_index=0
        self.closed=False
        self.reviewed=reviewed
        self.followup=followup
        self.answers={}
        self.review_count=0
        self.port=DesktopPort([],self.emit)
        self.host=DesktopLesson(session,FixtureProvider(),self,self.port,profile=planner.profile,
                               level="A0",phase=planner.plan.phase,report=report,hands_free=True)
        self.host.free_followup=followup

    def emit(self,event):
        self.events.append(event)
        if event["event"]=="task":
            self.current=event["id"]
            self.dialogue_index=0
        if event["event"]!="request":
            return
        kind=event["kind"]
        actions=event["actions"]
        if kind=="start":
            action,value="start",""
        elif kind=="free_followup":
            action,value="stop",""
        elif kind=="retry":
            # A reserved oral review may be explicitly skipped. Its real
            # presentation/metrics path still executes.
            self.review_count+=1
            action,value="skip",""
        elif kind=="teaching":
            action,value="continue",""
        elif kind=="pronunciation_repeat":
            step_id=self.current.removeprefix("task.guided.")
            self.test.assertEqual(self.planner.skill_bindings[step_id].mode,"phonetic_rehearsal")
            action,value="continue",""
        elif kind=="answer" and ((self.current or "").startswith("task.lexical.") or
                self.current in {t["id"] for t in self.session.practice.course.review_tasks.values()}):
            # Route coverage skips optional vocabulary offers. Pack playback
            # and acknowledgement are exercised by the lexical pack tests.
            action,value="skip",""
        elif kind=="guided_answer":
            if not (self.current or "").startswith("task.guided."):
                self.review_count+=1
                action,value="skip",""
            else:
                step=self.planner.plan.steps[self.current.removeprefix("task.guided.")][1]
                self.test.assertEqual(input_mode(step),"written")
                value=step["accept"][0]
                action="answer"
                self.answers[step["id"]]=value
        elif kind=="confirm":
            action,value="confirm",event["text"]
        else:
            raise AssertionError("Unexpected recovery request "+kind+" for "+str(self.current))
        self.test.assertIn(action,actions)
        self.port.receive({"id":event["id"],"action":action,"text":value})

    def speak(self,text):
        self.host.measure("tts",lambda:self.spoken.append(text))

    def capture(self):
        step_id=self.current.removeprefix("task.guided.")
        step=self.planner.plan.steps[step_id][1]
        binding=self.planner.skill_bindings.get(step_id)
        self.test.assertFalse(binding is not None and binding.mode=="phonetic_rehearsal",
                              "Pronunciation rehearsal must never capture audio")
        if step["kind"]=="conversation":
            responses=dialogue_responses(step)
            value=responses[self.dialogue_index]
            self.dialogue_index+=1
        else:
            self.test.assertEqual(input_mode(step),"speech")
            value=step["accept"][0]+(" Alex" if step["kind"]=="personal" else "")
        self.answers[step_id]=value
        return {"text":value,"confirmed":True,"transcript_reviewed":self.reviewed}

    def close(self):
        self.closed=True

    def run(self):
        self.host.run()
        self.test.assertTrue(self.closed)
        self.test.assertEqual(self.events[-1],{"event":"phase","phase":"finished"})
        summaries=[e["reason"] for e in self.events if e["event"]=="summary"]
        self.test.assertEqual(len(summaries),1)
        self.test.assertIn(summaries[0],("guided_lesson_complete","guided_route_complete"))
        self.test.assertIsNone(self.planner.pending_reply())
        self.test.assertEqual(self.planner.deferred(),set())
        return summaries[0]

class A0EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder=Path(temp.name)
        cls.db=cls.folder/"learner.sqlite"
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.session=CourseSession(cls.db,ROOT,allow_draft=True,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),
            formative_voice=True,clock=lambda:cls.now)

    def test_all_authored_lessons_via_desktop(self):
        profile="full-a0"
        counts=Counter()
        phonetic_rehearsals=0
        phase_reports=[]
        seen=set()
        for phase in PHASES:
            self.assertEqual(select_guided_phase(self.session.practice,profile),phase)
            planner=self.session.guided_planner(profile,phase=phase)
            self.assertEqual(planner.completed(),set())
            phase_counts=Counter()
            for lesson in planner.plan.lessons:
                # A brand-new runtime for every session, as on native launch.
                planner=self.session.guided_planner(profile,phase=phase)
                self.assertEqual(planner.next()["lesson"]["id"],lesson["id"])
                expected={s["id"] for s in lesson["steps"]}
                before=planner.completed()
                path=self.folder/(phase+"-"+lesson["id"]+".jsonl")
                report=BetaReport(path,self.session.practice.course,"A0",phase,db=self.db)
                h=DesktopHarness(self,self.session,planner,lesson,report,followup=True)
                try:
                    h.run()
                finally:
                    report.close()
                reopened=self.session.guided_planner(profile,phase=phase)
                self.assertEqual(reopened.completed()-before,expected,lesson["id"])
                self.assertTrue(h.spoken)
                self.assertFalse(any(e["event"]=="error" for e in h.events))
                rows=[r for r in reopened.observations() if r["step_id"] in expected]
                self.assertEqual({r["step_id"] for r in rows},expected)
                for step in lesson["steps"]:
                    sid=step["id"]
                    key=(phase,sid)
                    self.assertNotIn(key,seen)
                    seen.add(key)
                    counts[step["kind"]]+=1
                    phase_counts[step["kind"]]+=1
                    # Hidden audio cues are not sent as tutor/board stimulus.
                    if step["kind"] in ("listen_choice","dictation"):
                        task=next(e for e in h.events if e.get("event")=="task" and e.get("id")=="task.guided."+sid)
                        self.assertEqual(task["stimulus"],step["stimulus"])
                        self.assertIn(step["cue"],h.spoken)
                    if step["kind"]=="conversation":
                        self.assertIn(sid,h.answers)
                    binding=planner.skill_bindings.get(sid)
                    if binding is not None and binding.mode=="phonetic_rehearsal":
                        phonetic_rehearsals+=1
                        self.assertNotIn(sid,h.answers)
                        row=next(row for row in rows if row["step_id"]==sid)
                        self.assertEqual(row["source"],"acknowledgement")
                        self.assertEqual(row["observation"],"acknowledged")
                log=[json.loads(line) for line in path.read_text().splitlines()]
                completed=[r["task_id"].removeprefix("task.guided.") for r in log
                           if r.get("stage")=="guided_step" and r.get("status")=="completed"]
                self.assertEqual(set(completed),expected)
                self.assertEqual(len(completed),len(expected))
                self.assertEqual(log[-1]["stage"],"session_end")
                self.assertEqual(log[-1]["status"],"completed")
            self.assertEqual(planner.next()["action"],"guided_route_complete")
            progress=planner.progress_snapshot()
            self.assertEqual(progress["completed_steps"],len(planner.plan.steps))
            self.assertEqual(progress["typed_observations"],len(planner.plan.steps))
            self.assertEqual(progress["adaptively_reduced_steps"],0)
            self.assertEqual(progress["acoustic_evidence"],0)
            phase_reports.append({"phase":phase,"lessons":len(planner.plan.lessons),
                                  "steps":len(planner.plan.steps),"completed":progress["completed_steps"],
                                  "step_kinds":dict(phase_counts)})
        self.assertEqual(sum(r["lessons"] for r in phase_reports),95)
        self.assertEqual(len(seen),603)
        self.assertEqual(phonetic_rehearsals,26)
        self.assertEqual(counts,Counter({"model":240,"respond":53,"recall":88,"personal":5,
                                        "study":38,"listen_choice":88,"number":15,"dictation":6,
                                        "read_choice":40,"write":17,"conversation":13}))
        self.assertEqual(self.session.practice.history(profile),[])
        snapshot=self.session.snapshot(profile)
        self.assertIsNone(snapshot["level_awarded"])
        self.assertFalse(any(r["independent_mastery"] or r["acoustic_evidence"] for r in snapshot["guided_skill_observations"]))
        other=self.session.guided_planner("other")
        self.assertEqual(other.next()["step"]["id"],"greetings.01")
        result={"scope":"simulated_desktop_transport_not_real_audio_or_learner",
                "phases":phase_reports,"step_kinds":dict(counts),"lessons":95,
                "completed_steps":603,"phonetic_rehearsals":phonetic_rehearsals,"acoustic_credit":0,"level_awarded":None,
                "independent_practice_attempts":0}
        print("A0_E2E_SUMMARY="+json.dumps(result,ensure_ascii=False,sort_keys=True),flush=True)
        output=os.environ.get("A0_E2E_REPORT")
        if output:
            Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")

    def test_delayed_adaptive_review_works_with_real_beta_report(self):
        profile="adaptive-a0"
        p=self.session.guided_planner(profile)
        lesson=p.plan.lessons[0]
        report=BetaReport(self.folder/"adaptive-first.jsonl",self.session.practice.course,"A0",p.plan.phase,db=self.db)
        # Complete greetings using real desktop without credit from unreviewed ASR.
        h=DesktopHarness(self,self.session,p,lesson,report)
        try:h.run()
        finally:report.close()
        # Force an urgent, legitimate source by recording a help request in a
        # separate learner's pending step rather than mutating stored evidence.
        profile="urgent-a0"
        p=self.session.guided_planner(profile)
        for sid,answer in (("greetings.01","hello"),("greetings.02","hi"),("greetings.03","hi"),
                           ("greetings.04","bye"),("greetings.05","bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.adaptation.note("greetings.06","help_requested",confirmed=True))
        self.assertTrue(p.observe("greetings.06",transcript="hello",confirmed=True,assisted=True))
        type(self).now+=timedelta(days=1)
        try:
            path=self.folder/"adaptive-review.jsonl"
            report=BetaReport(path,self.session.practice.course,"A0",p.plan.phase,db=self.db)
            h=DesktopHarness(self,self.session,p,p.plan.lessons[1],report)
            try:h.run()
            finally:report.close()
            reviews=p.adaptation.snapshot()
            self.assertEqual(len(reviews),1)
            self.assertEqual(reviews[0]["result"],"skipped")
            rows=[json.loads(line) for line in path.read_text().splitlines()]
            self.assertTrue(any(r.get("stage")=="tts" and r.get("task_id","").startswith("task.adaptive.") for r in rows))
            self.assertEqual(rows[-1]["status"],"completed")
            self.assertEqual(h.review_count,1)
        finally:
            type(self).now-=timedelta(days=1)

if __name__=="__main__":
    unittest.main(verbosity=2)
