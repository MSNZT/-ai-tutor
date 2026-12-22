"""A0 access is not independent mastery; exercise the real loaders and profile gates."""
import sys
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from a0_lexical_audit import inventory
from course_session import CourseSession
from guided_contextual_recall import ContextualRecall,a0_model_recall_exclusions
from guided_lexical_catchup import LexicalCatchup
from guided_lexical_packs import GuidedLexicalPacks
from guided_recipe_skills import cardinal_exposure_snapshot,COMPOSITION
from guided_test_fixtures import complete_step_fixture
from guided_templates import cardinal_senses


class A0LexicalAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.session=CourseSession(Path(tmp.name)/"p.sqlite",ROOT,allow_draft=True,
            capabilities=("written_response",),clock=lambda:cls.now)
        cls.course=cls.session.practice.course

    def setUp(self):
        self.__class__.now=datetime(2026,1,1,tzinfo=timezone.utc)
        for profile in ("p","other"):
            self.session.delete_profile(profile)

    def test_inventory_partitions_all_existing_senses(self):
        report=inventory(self.course)
        self.assertEqual(report["sense_records"],478)
        self.assertEqual(report["nonnumber_sense_records"],377)
        self.assertEqual(report["introduction_paths"],{
            "guided_model":50,"typed_cardinal":29,"closing_pack":104,
            "library_pack":223,"cardinal_composition":72,"missing":0})
        self.assertEqual(report["missing_introduction_sense_ids"],[])
        self.assertEqual(report["initial_pack_retrieval_senses"],327)
        self.assertEqual(report["initial_pack_written_only_senses"],12)
        self.assertEqual(report["missing_review_bank_sense_ids"],[])
        self.assertEqual(report["model_senses_without_guided_application"],[])
        self.assertEqual(report["productive_model_senses_without_spoken_application"],[])
        self.assertFalse(report["independent_mastery_established"])
        self.assertFalse(report["audio_quality_established"])
        exclusions=a0_model_recall_exclusions(self.course)
        for row in report["senses"]:
            sid=row["sense_id"]
            self.assertNotIn("reference",row)
            if row["introduction_path"] in ("closing_pack","library_pack"):
                self.assertTrue(row["contextual_written_recall_available"],sid)
                self.assertTrue(row["pack_id"],sid)
                self.assertIn(row["initial_pack_retrieval"],("written","speech_or_written"),sid)
            else:
                self.assertIsNone(row["initial_pack_retrieval"],sid)
            if sid in exclusions or row["introduction_path"]=="cardinal_composition":
                self.assertFalse(row["contextual_written_recall_available"],sid)
            if row["introduction_path"]=="cardinal_composition":
                self.assertEqual(len(row["composition_prerequisites"]),2)
                self.assertEqual(row["cardinal_exposure_steps"],[])

    def _due_after_first_phase(self,profile="p"):
        p=self.session.guided_planner(profile)
        while p.next()["action"]=="guided_step":
            complete_step_fixture(self,p,p.next()["step"])
        self.__class__.now+=timedelta(days=1)
        p=self.session.guided_planner(profile,"A0","a0.phase.02")
        return p,p.next()["lesson"]["id"]

    def test_a0_recall_and_catchup_have_independent_bounded_slots(self):
        p,lesson=self._due_after_first_phase()
        queue=LexicalCatchup(p)
        recall=ContextualRecall(queue)
        card=recall.offer(lesson)
        self.assertIsNotNone(card)
        self.assertIsNone(queue.claim(lesson))  # never interrupt an active card
        key=next(k for k in self.course.review_keys if k["task_id"]==card["task"])
        before=p.completed()
        self.assertEqual(recall.resolve(lesson,card["task"],answer="Как сказать this word?"),{"status":"invalid_input"})
        self.assertEqual(recall.offer(lesson),card)
        self.assertEqual(recall.resolve(lesson,card["task"],answer=key["reference"])["status"],"recalled")
        chosen=queue.claim(lesson)
        self.assertIsNotNone(chosen)
        manager,pack=chosen
        self.assertEqual(manager.exposures(),[])
        self.assertIsNone(queue.claim(lesson))
        self.assertIsNone(recall.offer(lesson))
        self.assertEqual(p.completed(),before)

    def test_a0_bank_review_does_not_remove_due_recall_and_replaces_catchup(self):
        p,lesson=self._due_after_first_phase()
        bank=p.review.offer(lesson)
        self.assertIsNotNone(bank)
        self.assertEqual(p.review.resolve(lesson,bank["task"],skip=True),"skipped")
        queue=LexicalCatchup(p)
        recall=ContextualRecall(queue)
        card=recall.offer(lesson)
        self.assertIsNotNone(card)
        key=next(k for k in self.course.review_keys if k["task_id"]==card["task"])
        self.assertEqual(recall.resolve(lesson,card["task"],answer=key["reference"])["status"],"recalled")
        self.assertIsNone(queue.claim(lesson))
        # The completed bank reservation still blocks catch-up after restart.
        reopened=self.session.guided_planner("p","A0","a0.phase.02")
        self.assertIsNone(LexicalCatchup(reopened).claim(lesson))

    def test_a0_skip_recall_does_not_force_catchup(self):
        p,lesson=self._due_after_first_phase()
        queue=LexicalCatchup(p)
        recall=ContextualRecall(queue)
        card=recall.offer(lesson)
        self.assertIsNotNone(card)
        self.assertEqual(recall.resolve(lesson,card["task"],skip=True),{"status":"skipped"})
        self.assertIsNone(queue.claim(lesson))
        self.assertIsNone(recall.offer(lesson))

    def test_model_recall_requires_observation_and_delay(self):
        p=self.session.guided_planner("p")
        manager=ContextualRecall(LexicalCatchup(p))
        self.assertIsNone(manager.offer("greetings"))
        while p.next()["lesson"]["id"]=="greetings":
            complete_step_fixture(self,p,p.next()["step"])
        lesson=p.next()["lesson"]["id"]
        manager._load()
        with self.session.practice._connection() as db:
            exposed=manager._exposures(db)
        bye="sense.en.a0.lexis.01.o01.007"
        self.assertEqual(set(exposed),{bye})
        self.assertIsNone(manager.offer(lesson))
        self.__class__.now+=timedelta(days=1)
        card=manager.offer(lesson)
        self.assertIsNotNone(card)
        self.assertEqual(card["task"],self.course.review_tasks[bye]["id"])
        before=p.completed()
        key=next(k for k in self.course.review_keys if k["task_id"]==card["task"])
        self.assertEqual(manager.resolve(lesson,card["task"],answer=key["reference"])["status"],"recalled")
        self.assertEqual(p.completed(),before)
        self.assertEqual(self.session.practice.history("p"),[])
        self.assertIsNone(ContextualRecall(LexicalCatchup(
            self.session.guided_planner("other"))).offer("greetings"))

    def test_pack_skip_does_not_add_exposure(self):
        p=self.session.guided_planner("p")
        manager=GuidedLexicalPacks(p,after_lesson=True)
        self.assertIsNone(manager.offer("meet"))
        while p.next()["lesson"]["id"]!="meet":
            complete_step_fixture(self,p,p.next()["step"])
        while p.next()["lesson"]["id"]=="meet":
            complete_step_fixture(self,p,p.next()["step"])
        pack=manager.offer("meet")
        self.assertIsNotNone(pack)
        before=p.completed()
        self.assertTrue(manager.resolve("meet","skipped"))
        self.assertEqual(manager.exposures(),[])
        self.assertEqual(p.completed(),before)

    def test_cardinal_snapshot_excludes_application_and_composition(self):
        number=cardinal_senses(self.course)
        stamp=self.now.isoformat()
        def obs(sid,evidence):
            return {"skill_id":sid,"step_id":"fixture","evidence":evidence,"observed_at":stamp}
        result=cardinal_exposure_snapshot(self.course,[
            obs(number[0]["id"],"exposure"),obs(number[1]["id"],"application"),
            obs(COMPOSITION,"exposure"),obs(number[21]["id"],"exposure")])
        self.assertEqual([r["target"] for r in result],[number[0]["id"]])
        self.assertFalse(result[0]["independent_mastery"])

    def test_observed_atomic_number_enters_vocabulary_snapshot(self):
        p=self.session.guided_planner("p")
        while p.next()["action"]=="guided_step":
            complete_step_fixture(self,p,p.next()["step"])
        p=self.session.guided_planner("p","A0","a0.phase.02")
        while p.next()["step"]["id"]!="numbers_low.01":
            complete_step_fixture(self,p,p.next()["step"])
        self.assertEqual(p.vocabulary_observations()[1],[])
        complete_step_fixture(self,p,p.next()["step"])
        rows=p.vocabulary_observations()[1]
        self.assertEqual([r["target"] for r in rows],[cardinal_senses(self.course)[0]["id"]])
        self.assertFalse(rows[0]["independent_mastery"])


if __name__=="__main__":
    unittest.main()
