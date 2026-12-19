"""Regression for fixed formative pragmatics, independent of bank rubric naming."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_conversation import grade_conversation
from lesson_planner import LessonPlan
from guided_test_fixtures import positive_judge
from test_b1_experience import RESPONSES as EXPERIENCE
from test_b1_solutions import RESPONSES as SOLUTIONS
from test_b1_arguments import RESPONSES as ARGUMENTS
from test_b1_integration import RESPONSES as INTEGRATION

class PragmaticDialogueTests(unittest.TestCase):
    def test_all_b1_pragmatic_dialogues_use_authored_components(self):
        with tempfile.TemporaryDirectory() as d:
            store=CourseSession(Path(d)/"test.sqlite",ROOT,allow_draft=True).practice
            count=0
            for index,fixtures in enumerate((EXPERIENCE,SOLUTIONS,ARGUMENTS,INTEGRATION),1):
                plan=LessonPlan(store.course,"B1",f"b1.phase.{index:02d}")
                bindings=store.course.guided_skills.conversations[plan.route_id]
                for sid,(_,step) in plan.steps.items():
                    if step["kind"]!="conversation" or store.course.targets[step["target"]]["domain"]!="pragmatics":
                        continue
                    with self.subTest(step=sid):
                        contract=store.task_contract(step["task_id"])
                        self.assertNotIn("task_fulfilment",contract["dimensions"])
                        self.assertIn("interaction_or_mediation",contract["dimensions"])
                        components=bindings[sid].components
                        history=[]
                        for cue,answer in zip(step["cues"],fixtures[sid],strict=True):
                            history.extend(({"role":"interlocutor","text":cue},
                                            {"role":"learner","text":answer,"confirmed":True}))
                        result=grade_conversation(store,step,history,positive_judge,level="B1",components=components)
                        self.assertTrue(result["accepted"])
                        self.assertEqual(result["acoustic_status"],"not_assessed")
                        self.assertFalse(grade_conversation(store,step,history,lambda *_:"{}",level="B1",components=components)["accepted"])
                        with self.assertRaisesRegex(ValueError,"Invalid formative dialogue contract"):
                            grade_conversation(store,step,history,positive_judge,level="B1")
                        for invalid in ({**contract,"modality":"text"},
                                        {**contract,"clip_id":"clip.invalid"},
                                        {**contract,"requirements":["speech_recording"]},
                                        {**contract,"dimensions":["source_fidelity"]}):
                            with patch.object(store,"task_contract",return_value=invalid):
                                with self.assertRaisesRegex(ValueError,"Invalid formative dialogue contract"):
                                    grade_conversation(store,step,history,positive_judge,level="B1",components=components)
                        count+=1
            self.assertGreater(count,0)
