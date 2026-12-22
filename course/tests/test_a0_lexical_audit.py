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
from guided_contextual_recall import ContextualRecall,a0_model_recall_exclusions,select_due,unresolved_core
from guided_lexical_catchup import LexicalCatchup,lexical_coverage
from guided_lexical_packs import GuidedLexicalPacks,load_all_packs,LibraryLexicalPacks
from a0_lexical_core import schedule,progress,latest_retrieval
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

    def test_program_distinguishes_headwords_banks_and_optional_packs(self):
        report=inventory(self.course)["lexical_program"]
        self.assertEqual((report["canonical_headwords"],report["target_headwords"]),(300,300))
        self.assertTrue(report["headword_budget_is_authored"])
        self.assertFalse(report["independent_lexical_mastery_established"])
        layers=report["layers"]
        self.assertEqual({k:v["sense_records"] for k,v in layers.items()},
            {"guided_route":50,"guided_number_atoms":29,"attached_pack_source":104,
             "library_pack_source":223,"generative_number_family":72,"unmapped":0})
        self.assertEqual({k:v["canonical_headwords"] for k,v in layers.items()},
            {"guided_route":37,"guided_number_atoms":0,"attached_pack_source":78,
             "library_pack_source":185,"generative_number_family":0,"unmapped":0})
        self.assertEqual(len(report["scheduled_core_packs"]),36)
        self.assertEqual(report["scheduled_core_pack_metrics"]["sense_records"],128)
        self.assertEqual(report["scheduled_core_pack_metrics"]["canonical_headwords"],78)
        self.assertEqual(report["guided_plus_core_pack_metrics"]["sense_records"],178)
        self.assertEqual(report["guided_plus_core_pack_metrics"]["canonical_headwords"],115)
        self.assertEqual(report["manual_extension_pack_metrics"]["sense_records"],199)
        bank=next(b for b in report["banks"] if b["outcome_id"]=="en.a0.lexis.03.o01")
        self.assertEqual(bank["sense_records"],151)
        self.assertEqual(bank["introduction_paths"]["guided_model"],17)
        self.assertEqual(bank["introduction_paths"]["closing_pack"],33)
        self.assertEqual(bank["introduction_paths"]["library_pack"],101)
        self.assertEqual(sum(p["items_in_bank"] for p in bank["teaching_packs"]),134)
        self.assertTrue(all(1<=p["items_in_bank"]<=p["total_pack_items"]<=5
                            for p in bank["teaching_packs"]))

    def test_coverage_separates_composition_from_individual_introduction(self):
        numbers=cardinal_senses(self.course)
        empty=lexical_coverage(self.course,[])["A0"]
        self.assertEqual(empty["authored_senses"],478)
        self.assertEqual(empty["individual_introduction_records"],406)
        self.assertEqual(empty["composed_number_records"],72)
        observed=lexical_coverage(self.course,[numbers[0]["id"],numbers[21]["id"]])["A0"]
        self.assertEqual(observed["observed_individual_records"],1)
        self.assertEqual(observed["unobserved_individual_records"],405)
        self.assertEqual(observed["composed_number_records"],72)
        self.assertFalse(observed["independent_mastery_established"])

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
        self.assertIsNone(manager.offer("yesno"))
        while p.next()["lesson"]["id"]!="yesno":
            complete_step_fixture(self,p,p.next()["step"])
        while p.next()["lesson"]["id"]=="yesno":
            complete_step_fixture(self,p,p.next()["step"])
        pack=manager.offer("yesno")
        self.assertEqual(pack["id"],"a0.extra.core_reply_agreement")
        before=p.completed()
        self.assertTrue(manager.resolve("yesno","skipped"))
        self.assertEqual(manager.exposures(),[])
        self.assertEqual(p.completed(),before)

    def test_core_schedule_reuses_pack_identity_and_exposure_in_session(self):
        p=self.session.guided_planner("p")
        manager=GuidedLexicalPacks(p,after_lesson=True)
        while p.next()["lesson"]["id"]!="yesno":
            complete_step_fixture(self,p,p.next()["step"])
        while p.next()["lesson"]["id"]=="yesno":
            complete_step_fixture(self,p,p.next()["step"])
        pack=manager.offer("yesno")
        self.assertEqual(pack["id"],"a0.extra.core_reply_agreement")
        self.assertFalse(manager.resolve("yesno","acknowledged"))
        self.assertTrue(manager.presented("yesno"))
        self.assertEqual(manager.exposures(),[])
        before=p.completed()
        self.assertTrue(manager.resolve("yesno","acknowledged"))
        self.assertEqual(p.completed(),before)
        self.assertIsNone(manager.offer("yesno"))
        all_packs=load_all_packs(self.course,level="A0")
        original=GuidedLexicalPacks(p,all_packs)
        self.assertEqual(original.exposures(),manager.exposures())
        snap=self.session.snapshot("p")
        core=snap["guided_lexical_coverage"]["A0"]["core_program"]
        self.assertEqual(core["pack_introduced"],len(pack["items"]))
        self.assertEqual(core["pack_contextual_recall_confirmed"],0)
        self.assertFalse(core["independent_mastery_established"])
        self.assertEqual(self.session.snapshot("other")["guided_lexical_coverage"]["A0"]
                         ["core_program"]["pack_introduced"],0)
        while p.next()["action"]=="guided_step":
            complete_step_fixture(self,p,p.next()["step"])
        library=LibraryLexicalPacks(p,all_packs)
        self.assertNotIn(pack["id"],{row["id"] for row in library.choices()})
        self.assertIn("a0.lex.meet",{row["id"] for row in library.choices()})

    def test_core_schedule_validates_closing_phase_and_unique_pack_sources(self):
        from unittest.mock import patch
        all_packs=load_all_packs(self.course,level="A0")
        assigned=schedule(self.course,all_packs)
        self.assertEqual(sum(len(x) for x in assigned.values()),36)
        ids=[p["id"] for route in assigned.values() for p in route.values()]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(assigned["a0.personal.v1"]["identity"]["id"],
                         "a0.extra.core_jobs_everyday")
        self.assertNotIn("meet",assigned["a0.foundation.v1"])
        with patch("a0_lexical_core.declarations",return_value=[{
                "pack_id":"a0.extra.core_jobs_everyday","after_lesson":"yesno","purpose":"wrong phase"}]):
            with self.assertRaisesRegex(ValueError,"owning phase"):
                schedule(self.course,all_packs)

    def test_core_progress_requires_real_introduction_and_latest_positive_recall(self):
        packs=load_all_packs(self.course,level="A0")
        assigned=schedule(self.course,packs)
        ids=[i["target"] for i in assigned["a0.foundation.v1"]["yesno"]["items"]]
        def obs(sid,result,days,**kwargs):
            return {"sense_id":sid,"completed_at":(self.now+timedelta(days=days)).isoformat(),
                    "result":result,**kwargs}
        rows=[obs(ids[0],"recalled",1),obs(ids[0],"skipped",2),
              obs(ids[1],"recalled",1),obs(ids[1],"not_confirmed",2),
              obs(ids[2],"recalled",1,superseded=True),obs(ids[3],"recalled",1)]
        report=progress(self.course,ids[:3],recalls=rows,packs=packs)
        self.assertEqual(report["pack_senses"],128)
        self.assertEqual(report["pack_introduced"],3)
        self.assertEqual(report["pack_contextual_recall_confirmed"],1)
        self.assertEqual(report["pack_pending_contextual_recall"],127)
        self.assertFalse(report["independent_mastery_established"])
        self.assertIsNone(progress(self.course,ids,packs=packs)["pack_contextual_recall_confirmed"])

    def test_due_core_retrieval_priority_never_bypasses_delay(self):
        now=self.now+timedelta(days=3)
        exposure={"extra":self.now.isoformat(),"core":(self.now+timedelta(days=1)).isoformat(),
                  "fresh":now.isoformat()}
        self.assertEqual(select_due(exposure,{},now),"extra")
        self.assertEqual(select_due(exposure,{},now,preferred={"core","fresh"}),"core")
        rows=[{"sense_id":"core","result":"recalled","completed_at":now.isoformat()}]
        self.assertEqual(unresolved_core({"core","fresh"},{"core":rows}),{"fresh"})
        self.assertEqual(select_due(exposure,{},now,preferred={"fresh"}),"extra")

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
        snapshot=self.session.snapshot("p")
        self.assertIn(cardinal_senses(self.course)[0]["id"],{r["target"] for r in snapshot["guided_lexical_exposure"]})


if __name__=="__main__":
    unittest.main()
