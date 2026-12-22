import copy
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from course_session import CourseSession
from desktop_lesson import DesktopLesson
from desktop_protocol import DesktopPort
from guided_skills import GuidedSkills
from learning import PracticeCourse
from lesson_planner import input_mode
from multimodal_practice import MultimodalPracticeStore
from reader import CoursePackage
from voice_practice import FORMATIVE_CAPABILITIES

HELLO="sense.en.a0.lexis.01.o01.001"
HI="sense.en.a0.lexis.01.o01.002"
GREET="skill.a0.greet.reply"


class SkillAndReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.db=Path(tmp.name)/"learner.sqlite"
        self.store=MultimodalPracticeStore(self.db,self.course,capabilities=("written_response",),
                                          clock=lambda:self.now)
        self.planner=self.make_planner()

    def make_planner(self,profile="p",phase="a0.phase.01",store=None):
        from lesson_planner import LessonPlanner
        return LessonPlanner(store or self.store,profile,phase=phase)

    def advance_lesson(self,planner=None):
        if planner is None:
            planner=self.planner
        action=planner.next()
        current_lesson=action["lesson"]["id"]
        while action.get("lesson",{}).get("id")==current_lesson:
            step=action["step"]
            from guided_test_fixtures import complete_step_fixture
            complete_step_fixture(self,planner,step,personal_name="Anna")
            action=planner.next()

    def personal_planner_at(self,lesson):
        while self.planner.next()["action"]!="guided_route_complete":
            self.advance_lesson()
        p=self.make_planner(phase="a0.phase.02")
        while p.next()["lesson"]["id"]!=lesson:
            self.advance_lesson(p)
        return p

    def test_only_actual_variant_is_observed_and_legacy_rows_are_not_backfilled(self):
        p=self.planner
        for step,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            self.assertTrue(p.observe(step,transcript=answer,confirmed=True))
        self.assertFalse(p.observe("greetings.03",transcript="Hi",confirmed=False))
        self.assertTrue(p.observe("greetings.03",transcript="Hi!",confirmed=True,assisted=True,
                                  transcript_reviewed=True))
        obs=[o for o in p.history_snapshot()[2] if o["step_id"]=="greetings.03"]
        self.assertEqual({o["skill_id"] for o in obs},{HI,GREET})
        self.assertTrue(all(o["assisted"] and o["transcript_reviewed"] for o in obs))
        self.assertFalse(any(o["independent_mastery"] or o["acoustic_evidence"] for o in obs))
        with self.store._transaction() as db:
            db.execute("DELETE FROM guided_skill_observations WHERE step_id='greetings.03'")
        progress,typed,skills,_=self.make_planner().history_snapshot()
        self.assertEqual(progress["completed_steps"],3)
        self.assertEqual(len(typed),3)
        self.assertFalse(any(o["step_id"]=="greetings.03" for o in skills))

    def test_contracted_name_skill_and_profile_isolation(self):
        p=self.planner
        self.advance_lesson()
        for step,answer in (("name.01","Hi"),("name.02","I am Sam"),("name.03","I'm Sam"),
                            ("name.04","I'm Victoria")):
            self.assertTrue(p.observe(step,transcript=answer,confirmed=True))
        rows=self.make_planner().history_snapshot()[2]
        self.assertEqual([o["skill_id"] for o in rows if o["step_id"]=="name.04"],
                         ["skill.a0.introduction.im"])
        self.assertNotIn("Victoria",json.dumps(rows))
        self.assertEqual(self.make_planner("other").history_snapshot()[2],[])

    def test_multiword_name_requires_semantic_review_without_fabricated_skill(self):
        p=self.planner
        self.advance_lesson()
        for step,answer in (("name.01","Hi"),("name.02","I am Sam"),("name.03","I'm Sam")):
            self.assertTrue(p.observe(step,transcript=answer,confirmed=True))
        step="name.04"
        answer="I'm Victoria Anne"
        before=p.completed()
        # The old open-slot matcher also accepted unrelated predicates.
        # Multiword names are valid but no longer exact local matches.
        self.assertFalse(p.observe(step,transcript=answer,confirmed=True))
        verdict={"action":"accept","evidence":answer}
        def semantic(reviewed):
            return p.observe_flexible(step,transcript=answer,confirmed=True,
                                      assisted=False,transcript_reviewed=reviewed,
                                      decision="provider_alternative",
                                      reviewer="deepseek:fixture",verdict=verdict)
        self.assertFalse(semantic(False))
        self.assertEqual(p.completed(),before)
        self.assertTrue(semantic(True))
        self.assertIn(step,p.completed())
        _,observations,skills,_=self.make_planner().history_snapshot()
        row=next(o for o in observations if o["step_id"]==step)
        self.assertEqual(row["decision"],"provider_alternative")
        self.assertFalse(any(o["step_id"]==step for o in skills))
        self.assertNotIn("Victoria",json.dumps([observations,skills]))
        self.assertEqual(self.make_planner("other").history_snapshot()[1:3],([],[]))

    def test_form_acknowledgement_and_extraction_are_distinct(self):
        p=self.personal_planner_at("form_name")
        self.assertTrue(p.observe("form_name.01",transcript="continue",confirmed=True,source="acknowledgement"))
        self.assertFalse(p.observe("form_name.02",transcript="Brown",confirmed=True,source="written"))
        self.assertTrue(p.observe("form_name.02",transcript="Leo",confirmed=True,source="written"))
        rows=p.history_snapshot()[2]
        self.assertEqual({o["evidence"] for o in rows if o["step_id"]=="form_name.01"},{"exposure"})
        self.assertEqual([(o["skill_id"],o["mode"],o["evidence"]) for o in rows
                          if o["step_id"]=="form_name.02"],
                         [("skill.a0.form.first_name","written_reception","application")])

    def test_composed_number_records_tens_units_and_rule(self):
        from guided_templates import cardinal_senses
        p=self.personal_planner_at("tens_first")
        while p.next()["step"].get("value")!=34:
            step=p.next()["step"]
            self.assertTrue(p.observe(step["id"],transcript=step["accept"][0],confirmed=True,
                                      source=input_mode(step)))
        sid=p.next()["step"]["id"]
        self.assertFalse(p.observe(sid,transcript="thirty-five",confirmed=True))
        self.assertTrue(p.observe(sid,transcript="Thirty-four",confirmed=True))
        rows=[row for row in p.history_snapshot()[2] if row["step_id"]==sid]
        numbers=cardinal_senses(self.course)
        self.assertEqual({row["skill_id"] for row in rows},
                         {"skill.a0.cardinal.tens_units",numbers[30]["id"],numbers[4]["id"]})
        self.assertTrue(all(row["mode"]=="spoken_production" and row["evidence"]=="application" for row in rows))

    def test_alphabet_identification_tracks_selected_letter_and_formative_modality(self):
        p=self.personal_planner_at("letters_abcd")
        first=p.next()["step"]["id"]
        self.assertTrue(p.observe(first,transcript="continue",confirmed=True,source="acknowledgement"))
        step=p.next()["step"]["id"]
        self.assertFalse(p.observe(step,transcript="A",confirmed=True,source="speech"))
        self.assertFalse(p.observe(step,transcript="B",confirmed=True,source="written"))
        self.assertTrue(p.observe(step,transcript="A",confirmed=True,source="written"))
        rows=[row for row in p.history_snapshot()[2] if row["step_id"]==step]
        self.assertEqual([(r["skill_id"],r["mode"],r["source"]) for r in rows],
                         [("skill.a0.letter_name.a","synthesized_listening","written")])
        self.assertFalse(rows[0]["acoustic_evidence"])

    def test_only_observed_atomic_numbers_enter_delayed_bank(self):
        from guided_templates import cardinal_senses
        p=self.personal_planner_at("numbers_low")
        self.advance_lesson(p)
        self.assertIsNone(p.review.offer("numbers_high"))
        with self.store._transaction() as db:
            db.execute("DELETE FROM guided_skill_observations WHERE route_id='a0.foundation.v1'")
            db.execute("DELETE FROM guided_step_observations WHERE route_id='a0.foundation.v1'")
        self.now+=timedelta(days=1)
        card=p.review.offer("numbers_high")
        numbers=cardinal_senses(self.course)
        review_task=lambda n:self.course.review_tasks[numbers[n]["id"]]["id"]
        self.assertEqual(card["task"],review_task(0))
        self.assertIn("номер 0",card["prompt"])
        self.assertIn(review_task(70),self.course.guided_skills.reviews)
        self.assertNotIn(review_task(22),self.course.guided_skills.reviews)
        self.assertEqual(p.review.resolve("numbers_high",card["task"],answer="0"),"needs_review")
        self.advance_lesson(p)
        card=p.review.offer("age")
        self.assertNotEqual(card["task"],review_task(70))

    def objects_planner(self):
        p=self.personal_planner_at("open_intro")
        # Exercise retention state using the same stable route ledger for
        # the final authored dialogue steps.
        steps=p.next()["lesson"]["steps"]
        with self.store._transaction() as db:
            for step in steps:
                db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                           ("p",p.plan.route_id,p.plan.digest,step["id"],self.now.isoformat()))
        while p.next()["action"]!="guided_route_complete":
            self.advance_lesson(p)
        return self.make_planner(phase="a0.phase.03")

    def test_terminal_review_resumes_and_preserves_completed_route(self):
        p=self.objects_planner()
        self.assertIsNone(p.review.offer(None))
        while p.next()["action"]!="guided_route_complete":
            self.advance_lesson(p)
        p=self.make_planner(phase="a0.phase.04")
        while p.next()["lesson"]["id"]!="exchange_at_class":
            self.advance_lesson(p)
        with self.store._transaction() as db:
            base=[step_id for step_id in p.plan.steps if step_id in p.plan.base_step_ids]
            for step_id in base[-3:]:
                db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                           ("p",p.plan.route_id,p.plan.base_digest,step_id,self.now.isoformat()))
        self.assertEqual(p.next()["step"]["id"],"heard_registration.01")
        self.advance_lesson(p)
        while p.next()["action"]!="guided_route_complete":
            self.advance_lesson(p)
        self.assertEqual(p.next()["action"],"guided_route_complete")
        self.assertIsNone(p.review.offer(None))
        self.now+=timedelta(days=1)
        card=p.review.offer(None)
        with self.store._transaction() as db:
            db.execute("UPDATE guided_bank_reviews SET route_hash=? WHERE profile=? AND route_id=? AND lesson_id=?",
                       (p.plan.base_digest,"p",p.plan.route_id,card["lesson"]))
        self.assertEqual(self.make_planner(phase="a0.phase.04").review.offer(None),card)
        self.assertEqual(p.review.resolve(card["lesson"],card["task"],skip=True),"skipped")
        self.assertIsNone(p.review.offer(None))
        self.now+=timedelta(days=1)
        self.assertNotEqual(p.review.offer(None)["lesson"],card["lesson"])
        self.assertEqual(p.progress_snapshot()["completed_steps"],len(p.plan.steps))

    def test_grammar_choice_enters_review_only_after_both_contrasting_forms_are_taught(self):
        p=self.objects_planner()
        task="task.en.a0.grammar.04.o03.recognition"
        card=self.course.guided_skills.reviews[task]
        with self.store._transaction() as db:
            self.assertFalse(set(card.requires)<=p.review._model_dates(db).keys())
        while p.next()["lesson"]["id"]!="whose_objects":
            self.advance_lesson(p)
        self.assertIsNone(p.review.offer("whose_objects"))
        self.now+=timedelta(days=1)
        offer=p.review.offer("whose_objects")
        self.assertEqual(offer["task"],task)
        self.assertCountEqual(offer["options"],["these","that"])
        self.assertNotIn("expected",offer)
        self.assertEqual(p.review.resolve("whose_objects",task,answer="those"),"invalid_input")
        self.assertEqual(p.review.resolve("whose_objects",task,answer="that"),"recalled")
        self.assertEqual(p.review.snapshot()[0]["mode"],"written_reception")

    def test_eligibility_budget_restart_and_concurrent_resolve(self):
        p=self.planner
        self.assertIsNone(p.review.offer("greetings"))
        self.advance_lesson()
        self.assertIsNone(p.review.offer("name"))
        self.now+=timedelta(days=1)
        card=p.review.offer("name")
        self.assertEqual(card["task"],"task."+HELLO+".production")
        self.assertEqual(self.make_planner().review.offer("name"),card)
        self.assertEqual(p.review.resolve("name",card["task"],answer=" "),"invalid_input")
        self.assertEqual(p.review.resolve("name","task."+HI+".production",answer="hi"),"stale")

        def submit(_):
            return self.make_planner().review.resolve("name",card["task"],answer="Hello!")
        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(sorted(workers.map(submit,range(2))),["recalled","stale"])

        self.assertIsNone(p.review.offer("name"))
        self.assertEqual(p.next()["step"]["id"],"name.01")
        self.assertEqual(self.store.history("p"),[])
        self.assertIsNone(self.make_planner("other").review.offer("greetings"))
        self.advance_lesson()
        other=p.review.offer("meet")
        self.assertEqual(other["task"],"task."+HI+".production")
        self.assertEqual(p.review.resolve("meet",other["task"],skip=True),"skipped")
        self.advance_lesson()
        self.assertIsNone(p.review.offer("yesno"))
        self.now+=timedelta(days=1)
        self.assertEqual(p.review.offer("yesno")["task"],other["task"])

    def test_wrong_form_requeues_ahead_of_new_due_card_and_pause_does_not_grade(self):
        p=self.planner
        self.advance_lesson()
        self.now+=timedelta(days=1)
        card=p.review.offer("name")
        self.assertIsNone(p.review.snapshot()[0]["result"])
        self.assertEqual(p.review.resolve("name",card["task"],answer="Hi"),"needs_review")
        self.advance_lesson()
        self.now+=timedelta(days=1)
        retry=p.review.offer("meet")
        self.assertEqual(retry["task"],card["task"])
        self.assertEqual(p.review.snapshot()[0]["result"],"needs_review")
        self.assertNotIn('"Hi"',json.dumps(p.review.snapshot()))

    def test_legacy_completion_without_model_observations_cannot_unlock_review(self):
        self.advance_lesson()
        with self.store._transaction() as db:
            db.execute("DELETE FROM guided_skill_observations")
            db.execute("DELETE FROM guided_step_observations")
        self.now+=timedelta(days=20)
        p=self.make_planner()
        self.assertEqual(p.progress_snapshot()["legacy_completion_without_observation"],6)
        self.assertIsNone(p.review.offer("name"))
        self.assertEqual(p.next()["step"]["id"],"name.01")

    def test_changed_binding_does_not_reinterpret_existing_evidence(self):
        p=self.planner
        self.assertTrue(p.observe("greetings.01",transcript="hello",confirmed=True))
        with self.store._transaction() as db:
            db.execute("UPDATE guided_skill_observations SET binding_hash='old-contract'")
        with self.assertRaisesRegex(ValueError,"binding changed"):
            self.make_planner().history_snapshot()

    def test_desktop_offers_due_task_once_and_skips_forward_without_provider(self):
        self.advance_lesson()
        self.now+=timedelta(days=1)
        session=CourseSession(self.db,ROOT,allow_draft=True,
                              capabilities=("written_response",*FORMATIVE_CAPABILITIES),
                              formative_voice=True,clock=lambda:self.now)
        events=[]

        class IO:
            responses=iter(("Hello","I am Sam","I'm Sam","I'm Alex","My name is Sam","My name is Alex","Bye"))
            def speak(self,text):
                pass
            def capture(self):
                return {"text":next(self.responses),"confirmed":True}
            def close(self):
                pass

        class Provider:
            reviewer="local:fixture"

        def emit(event):
            events.append(event)
            if event["event"]=="request":
                action={"start":"start","guided_answer":"skip","answer":"skip"}[event["kind"]]
                port.receive({"id":event["id"],"action":action})
        port=DesktopPort([],emit)
        host=DesktopLesson(session,Provider(),IO(),port,profile="p",clock=lambda:self.now)
        host.run()
        reviews=[e for e in events if e["event"]=="task" and e["id"]=="task."+HELLO+".production"]
        self.assertEqual(len(reviews),1)
        self.assertEqual(session.snapshot("p")["guided_bank_reviews"][0]["result"],"skipped")
        self.assertEqual(self.make_planner().next()["lesson"]["id"],"meet")
        session.delete_profile("p")
        snapshot=session.snapshot("p")
        self.assertEqual(snapshot["guided_bank_reviews"],[])
        self.assertEqual(snapshot["guided_skill_observations"],[])

    def test_contract_rejects_route_drift_unknown_variants_and_unintroduced_context(self):
        path=ROOT/"authoring"/"lessons"/"skills.json"
        original=json.loads(path.read_bytes())
        real_read=Path.read_bytes

        def attempt(change,message):
            candidate=copy.deepcopy(original)
            change(candidate)

            def read_bytes(file):
                return json.dumps(candidate).encode() if file==path else real_read(file)
            with patch.object(Path,"read_bytes",read_bytes):
                with self.assertRaisesRegex(ValueError,message):
                    GuidedSkills(self.course)

        attempt(lambda d:d["routes"][0].update(digest="0"*64),"digest changed")
        attempt(lambda d:d["routes"][0]["links"][1]["variants"].pop("hi"),"variants must cover")
        attempt(lambda d:d["routes"][0]["links"][0].update(context=[HI]),"unintroduced skill")
        attempt(lambda d:d["skills"][0].update(requires=["skill.a0.introduction.im"]),"prerequisite")
        attempt(lambda d:d["review_tasks"][0].update(proper_name="Tomorrow"),"bank context")
        attempt(lambda d:d["review_tasks"][0].update(task="diagnostic.initial.hello"),"bank context")
        attempt(lambda d:d["routes"][1]["templates"]["letters"].remove("letters_abcd"),
                "unintroduced skill")
        attempt(lambda d:d["routes"][1]["conversations"]["open_intro.02"].pop(),
                "cover each required turn")
