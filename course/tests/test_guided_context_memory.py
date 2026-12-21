"""Context and voluntary repetitions must never fabricate assessment."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from course_session import CourseSession
from guided_tutor import TutorContext, contextual_support
from guided_review_schedule import schedule_review
from profile_memory import learning_memory_request
from ui_profiles import explicit_address_request


class ContextMemoryTests(unittest.TestCase):
    def test_context_retains_early_activity_and_recent_turns(self):
        context=TutorContext()
        context.begin("greetings.01")
        context.add("tutor","Первый пример.")
        for i in range(20):
            context.add("learner",f"Реплика {i}")
        context.begin("greetings.02")
        context.add("tutor","Следующее задание.")
        context.lesson_history={"previous_activities":[{"step":"greetings.01"}],
                                "review_targets":[{"step":"greetings.01"}]}
        snapshot=context.snapshot()
        self.assertEqual(snapshot["earlier_dialogue"][0]["step"],"greetings.01")
        self.assertEqual(snapshot["earlier_dialogue"][0]["text"],"Первый пример.")
        self.assertEqual(len(snapshot["recent_dialogue"]),8)
        self.assertEqual(snapshot["recent_dialogue"][-1]["text"],"Следующее задание.")
        self.assertNotIn("review_targets",snapshot["lesson_history"])

    def test_semantic_review_selection_is_bounded_and_not_a_grade(self):
        context=TutorContext()
        target={"route":"r","step":"s","lesson":"Знакомство","position":2,"current":False}
        context.lesson_history={"review_targets":[target]}
        lesson={"title":"Урок","goal":"Знакомство"}
        step={"kind":"respond","instruction":"Ответь собеседнику."}
        provider=Mock(return_value=json.dumps({"reply":"","next_action":"remember_review","review_target":0}))
        def call():
            return contextual_support(provider,lesson=lesson,step=step,
                                      question="Запомни, что это надо повторить.",context=context)
        result=call()
        self.assertEqual(result["review_request"],target)
        self.assertNotIn("action",result)
        payload=json.loads(provider.call_args.args[1])
        self.assertEqual(payload["review_targets"],[target])
        for bad in (1,-1,True):
            provider.return_value=json.dumps({"reply":"","next_action":"remember_review","review_target":bad})
            self.assertNotIn("review_request",call())
        provider.reset_mock()
        result=contextual_support(provider,lesson=lesson,step={"kind":"dictation","instruction":"Напиши."},
                                  question="Запомни, что это надо повторить.",context=context)
        self.assertNotIn("review_request",result)
        provider.assert_not_called()

    def test_review_request_is_preference_not_mastery(self):
        at=datetime(2026,1,1,tzinfo=timezone.utc)
        events=[(at,"application","scheduled",True),(at,"request","help_requested",False)]
        self.assertEqual(schedule_review(events,(1,3)),("help_requested",at+timedelta(minutes=10)))
        later=at+timedelta(days=1)
        events.append((later,"application","scheduled",True))
        self.assertEqual(schedule_review(events,(1,3)),("scheduled",later+timedelta(days=1)))

    def test_preferred_name_and_learning_request_routing(self):
        self.assertEqual(explicit_address_request('Обращайся ко мне "Аркадий"'),"Аркадий")
        self.assertIsNone(explicit_address_request('Например: "Обращайся ко мне Аркадий"'))
        self.assertTrue(learning_memory_request("Запомни, у меня с этим проблемы, надо будет повторить."))
        self.assertTrue(learning_memory_request("Учти, что я плохо понимаю это правило."))
        self.assertFalse(learning_memory_request("Запомни, что меня зовут Аркадий."))

    def test_observed_history_and_requested_reviews_survive_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            session=CourseSession(db,ROOT,allow_draft=True)
            p=session.guided_planner("learner")
            route=p.plan.route_id
            for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
                self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
            before=p.completed()
            history=p.pedagogical_memory.lesson_history("greetings.03")
            self.assertEqual([x["step"] for x in history["current_lesson_activities"]],
                             ["greetings.01","greetings.02"])
            self.assertEqual(history["current_activity"]["step"],"greetings.03")
            self.assertFalse(any(x["step"]=="greetings.05" for x in history["review_targets"]))
            self.assertFalse(p.adaptation.request_review("greetings.03",route,"greetings.03"))
            self.assertFalse(p.adaptation.request_review("greetings.03",route,"greetings.05",confirmed=True))
            self.assertTrue(p.adaptation.request_review("greetings.03",route,"greetings.03",confirmed=True))
            self.assertEqual(before,p.completed())
            self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,
                                      transcript_reviewed=False))
            # New planner, same persistent DB; the request is not a grade.
            p=session.guided_planner("learner")
            history=p.pedagogical_memory.lesson_history("greetings.04")
            actual=next(x for x in history["current_lesson_activities"] if x["step"]=="greetings.03")
            self.assertTrue(actual["learner_requested_review"])
            self.assertFalse(actual["assisted"])
            speech=next(x for x in p.adaptation.learning_snapshot()["modes"] if x["id"]=="spoken_production")
            self.assertGreater(speech["needs_review"],0)
            for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye"),("greetings.06","Hi")):
                self.assertTrue(p.observe(sid,transcript=answer,confirmed=True,transcript_reviewed=True))
            next_id=p.next()["step"]["id"]
            history=p.pedagogical_memory.lesson_history(next_id)
            self.assertTrue(any(x["step"]=="greetings.03" for x in history["previous_activities"]))
            self.assertTrue(p.adaptation.request_review(None,route,"greetings.03",confirmed=True))
            other=session.guided_planner("other")
            self.assertEqual(other.pedagogical_memory.lesson_history("greetings.01")["previous_activities"],[])
            self.assertFalse(other.adaptation.request_review(None,route,"greetings.03",confirmed=True))
            session.delete_profile("learner")
            with session.practice._connection() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM guided_requested_reviews WHERE profile='learner'").fetchone()[0],0)


if __name__=="__main__":
    unittest.main()
