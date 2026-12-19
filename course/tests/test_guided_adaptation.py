import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from learning import PracticeCourse
from reader import CoursePackage
from multimodal_practice import MultimodalPracticeStore
from lesson_planner import LessonPlanner
from voice_practice import FORMATIVE_CAPABILITIES

class GuidedAdaptationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.store=MultimodalPracticeStore(Path(tmp.name)/"p.sqlite",self.course,
            capabilities=("written_response",*FORMATIVE_CAPABILITIES),formative_voice=True,clock=lambda:self.now)
        self.p=self.planner()

    def planner(self,profile="p"):
        return LessonPlanner(self.store,profile)

    def greetings(self,*,difficulty=False):
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        if difficulty:
            self.assertTrue(p.adaptation.note("greetings.03","help_requested",confirmed=True))
        self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,assisted=difficulty))
        for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye"),("greetings.06","Hello")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertEqual(p.next()["lesson"]["id"],"name")

    def urgent(self):
        # A later difficulty on the shared greeting skill supersedes a
        # prior successful greeting. The note remains a formative signal.
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi"),("greetings.03","Hi"),
                           ("greetings.04","Bye"),("greetings.05","Bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.adaptation.note("greetings.06","verified_mismatch",confirmed=True,
                                         response="Bye",transcript_reviewed=True))
        self.assertTrue(p.observe("greetings.06",transcript="Hello",confirmed=True,assisted=True))
        self.now+=timedelta(days=1)
        return p.adaptation.offer("name",urgent_only=True)

    def test_explicit_difficulty_not_asr_error_and_no_text_retention(self):
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            p.observe(sid,transcript=answer,confirmed=True)
        self.assertFalse(p.adaptation.note("greetings.03","verified_mismatch",confirmed=False,response="Bye",transcript_reviewed=True))
        self.assertFalse(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,response="Bye",transcript_reviewed=False))
        self.assertFalse(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,response="Hi",transcript_reviewed=True))
        self.assertTrue(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,response="private mismatch",transcript_reviewed=True))
        self.assertTrue(p.adaptation.note("greetings.03","help_requested",confirmed=True))
        rows=self.planner().adaptation.difficulty_snapshot()
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["verified_mismatch_count"],rows[0]["help_count"],rows[0]["board_mismatch_count"]),(1,1,0))
        self.assertNotIn("private mismatch",str(rows))
        self.assertEqual(self.p.next()["step"]["id"],"greetings.03")
        self.assertIsNone(self.p.adaptation.offer("greetings"))

    def test_related_memory_is_same_skill_and_modality_without_learner_text(self):
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.adaptation.note("greetings.03","help_requested",confirmed=True))
        self.assertFalse(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,
                                           response="PRIVATE_ASR",transcript_reviewed=False))
        self.assertTrue(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,
                                          response="PRIVATE_ANSWER",transcript_reviewed=True))
        self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,assisted=True))
        for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        memory=self.planner().pedagogical_memory.relevant_history("greetings.06")
        self.assertEqual(memory["prior_help_requests"],1)
        self.assertEqual(memory["prior_verified_mismatches"],1)
        self.assertEqual(memory["related_completed_steps_with_difficulty"],1)
        self.assertNotIn("PRIVATE_",str(memory))
        other=self.planner("isolated")
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi"),("greetings.03","Hi"),
                           ("greetings.04","Bye"),("greetings.05","Bye")):
            self.assertTrue(other.observe(sid,transcript=answer,confirmed=True))
        self.assertEqual(other.pedagogical_memory.relevant_history("greetings.06"),{})
        self.assertEqual(p.next()["step"]["id"],"greetings.06")

    def test_related_memory_does_not_infer_optional_skill_or_future_difficulty(self):
        from unittest.mock import patch
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.adaptation.note("greetings.03","help_requested",confirmed=True))
        self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,assisted=True))
        for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        sid="greetings.06"
        self.assertEqual(p.pedagogical_memory.relevant_history(sid)["prior_help_requests"],1)
        binding=p.skill_bindings[sid]
        # Synthetic alternative binding: the former shared skill is now
        # only exercised by one possible answer. Do not generalize its gap.
        shared=set.intersection(*(set(v) for v in binding.variants.values()))
        variant=next(iter(binding.variants.values()))
        optional=next(v for v in variant if v not in shared)
        changed=binding._replace(variants={"hello":tuple(shared),"hi":(optional,)})
        with patch.dict(p.skill_bindings,{sid:changed}):
            self.assertEqual(p.pedagogical_memory.relevant_history(sid),{})
        self.now-=timedelta(days=1)
        self.assertEqual(p.pedagogical_memory.relevant_history(sid),{})
        self.assertEqual(p.next()["step"]["id"],sid)

    def test_urgent_targeted_review_preserves_route_and_shared_budget(self):
        card=self.urgent()
        self.assertIsNotNone(card)
        self.assertEqual(card["reason"],"verified_mismatch")
        self.assertEqual(card["input"],"speech")
        self.assertNotIn("accept",card)
        p=self.planner()
        self.assertEqual(p.adaptation.offer("name"),card)
        self.assertIsNone(p.review.offer("name"))
        step=p.adaptation.exercise(card)
        self.assertNotEqual(step["id"],"greetings.06")
        self.assertEqual(step["id"],"greetings.03")
        before=p.completed()
        self.assertEqual(p.adaptation.resolve(card,answer="Hi",confirmed=True,transcript_reviewed=True),"recalled")
        self.assertEqual(p.completed(),before)
        self.assertEqual(p.next()["step"]["id"],"name.01")
        self.assertIsNone(p.adaptation.offer("name"))
        self.assertIsNone(p.review.offer("name"))
        row=p.adaptation.snapshot()[0]
        self.assertFalse(row["independent_mastery"])
        self.assertFalse(row["acoustic_evidence"])
        self.assertEqual(self.store.history("p"),[])

    def test_review_assistance_survives_restart_and_cannot_be_cleared_by_caller(self):
        card=self.urgent()
        p=self.p
        before=p.completed()
        self.assertTrue(p.adaptation.mark_assisted(card))
        restarted=self.planner()
        self.assertEqual(restarted.adaptation.offer("name"),card)
        source,lesson,step=restarted.adaptation.exercise_context(card)
        self.assertEqual(source.route_id,p.plan.route_id)
        self.assertEqual(lesson["id"],"greetings")
        self.assertEqual(step["id"],"greetings.03")
        self.assertEqual(restarted.adaptation.resolve(card,answer="Hi",confirmed=True,
                         transcript_reviewed=True,assisted=False),"recalled_assisted")
        self.assertFalse(restarted.adaptation.mark_assisted(card))
        self.assertEqual(restarted.adaptation.resolve(card,skip=True),"stale")
        self.assertEqual(restarted.completed(),before)
        with self.store._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM guided_review_assistance").fetchone()[0],0)

    def test_reviewed_related_recall_clears_only_matching_prior_difficulty(self):
        card=self.urgent()
        p=self.p
        prior=p.pedagogical_memory.relevant_history("name.01")
        self.assertEqual(prior["unresolved_related_signals"],1)
        self.assertEqual(p.adaptation.resolve(card,answer="Hi",confirmed=True,
                                              transcript_reviewed=True),"recalled")
        after=self.planner().pedagogical_memory.relevant_history("name.01")
        self.assertEqual(after["prior_verified_mismatches"],1)
        self.assertEqual(after["unresolved_related_signals"],0)
        self.assertEqual(after["latest_related_formative_review"],"recalled")

    def test_automatic_speech_review_does_not_clear_verified_difficulty(self):
        card=self.urgent()
        self.assertEqual(self.p.adaptation.resolve(card,answer="Hi",confirmed=True,
                                                   transcript_reviewed=False),"recalled")
        after=self.planner().pedagogical_memory.relevant_history("name.01")
        self.assertEqual(after["unresolved_related_signals"],1)
        self.assertIsNone(after["latest_related_formative_review"])
        self.now+=timedelta(days=1)
        with self.store._connection() as db:
            selection=self.p.adaptation._select(db,self.now,urgent_only=True)
        self.assertIsNotNone(selection)
        self.assertEqual(selection[-1],"verified_mismatch")

    def test_review_mismatch_survives_later_inconclusive_review_history(self):
        from unittest.mock import patch
        p=self.p
        self.greetings()
        self.now+=timedelta(days=1)
        with self.store._connection() as db:
            selection=p.adaptation._select(db,self.now,urgent_only=False)
            self.assertIsNotNone(selection)
            key=selection[2]
            self.assertEqual(selection[-1],"scheduled")
            self.assertEqual(key[1],"spoken_production")
            original=p.adaptation._history(db)
            rows=[{"result":"needs_review","transcript_reviewed":1,
                   "presented_at":self.now.isoformat(),"completed_at":self.now.isoformat()}]
            self.now+=timedelta(days=1)
            for outcome,reviewed in (("recalled",0),("skipped",None),("unavailable",None),("recalled_assisted",1)):
                rows.append({"result":outcome,"transcript_reviewed":reviewed,
                             "presented_at":self.now.isoformat(),"completed_at":self.now.isoformat()})
                self.now+=timedelta(days=1)
                with patch.object(p.adaptation,"_history",return_value={**original,key:list(rows)}):
                    urgent=p.adaptation._select(db,self.now,urgent_only=True)
                    self.assertIsNotNone(urgent)
                    self.assertEqual(urgent[2],key)
                    self.assertEqual(urgent[-1],"verified_mismatch")
            rows.append({"result":"recalled","transcript_reviewed":1,
                         "presented_at":self.now.isoformat(),"completed_at":self.now.isoformat()})
            self.now+=timedelta(days=1)
            with patch.object(p.adaptation,"_history",return_value={**original,key:rows}):
                self.assertIsNone(p.adaptation._select(db,self.now,urgent_only=True))

    def test_self_review_difficulty_prioritizes_due_written_card_not_oral_grade(self):
        from ui_vocabulary import SCHEMA
        p=self.p
        self.greetings()
        with self.store._connection() as db:
            db.executescript(SCHEMA)
            exposure=p.review._model_dates(db)
        self.now+=timedelta(days=1)
        with self.store._connection() as db:
            baseline=p.review._due(db,self.now)
            self.assertIsNotNone(baseline)
            first=p.review.contract.reviews[baseline]
            key=lambda c:(c.target,"recognition" if c.options else "production")
            alternatives=[c for c in p.review.contract.reviews.values()
                          if set(c.requires)<=exposure.keys()
                          and p.review.contract.skills[c.target].kind=="lexical_sense"
                          and key(c)!=key(first)]
            self.assertTrue(alternatives)
            chosen=sorted(alternatives,key=lambda c:c.task)[0]
            sense,direction=key(chosen)
            other="production" if direction=="recognition" else "recognition"
        with self.store._transaction() as db:
            db.execute("INSERT INTO ui_vocab_reviews(profile,sense,direction,rating,reviewed_at) VALUES (?,?,?,?,?)",
                       ("other",sense,direction,"again",self.now.isoformat()))
            self.assertEqual(p.review._due(db,self.now),baseline)
            db.execute("INSERT INTO ui_vocab_reviews(profile,sense,direction,rating,reviewed_at) VALUES (?,?,?,?,?)",
                       ("p",sense,other,"again",self.now.isoformat()))
            # The opposite direction may prioritize its own card, but never
            # the selected direction's card.
            opposite=p.review._due(db,self.now)
            self.assertNotEqual(key(p.review.contract.reviews[opposite]),(sense,direction))
            db.execute("DELETE FROM ui_vocab_reviews WHERE profile=?",("p",))
            db.execute("INSERT INTO ui_vocab_reviews(profile,sense,direction,rating,reviewed_at) VALUES (?,?,?,?,?)",
                       ("p",sense,direction,"again",self.now.isoformat()))
            self.assertEqual(key(p.review.contract.reviews[p.review._due(db,self.now)]),(sense,direction))
            self.assertIsNone(p.review._due(db,self.now-timedelta(days=1)))
        self.assertEqual(p.pedagogical_memory.relevant_history("name.01"),{})
        self.assertEqual(p.adaptation.difficulty_snapshot(),[])
        before=p.completed()
        card=p.review.offer("name")
        self.assertEqual(key(p.review.contract.reviews[card["task"]]),(sense,direction))
        self.assertIsNone(p.adaptation.offer("name"))
        self.assertEqual(p.completed(),before)

    def test_resuming_assisted_first_step_does_not_insert_opening_review(self):
        p=self.p
        self.greetings()
        # Start the next lesson before any review is due.
        self.assertIsNone(p.review.offer("name"))
        self.assertIsNone(p.adaptation.offer("name"))
        p.pedagogical_memory.save("name.01",assisted=True,attempts=1,help_turns=1,
                                  failed_attempts=0,clarification_turns=0,practice_count=0)
        self.now+=timedelta(days=2)
        restarted=self.planner()
        self.assertEqual(restarted.next()["step"]["id"],"name.01")
        self.assertIsNone(restarted.review.offer("name"))
        self.assertIsNone(restarted.adaptation.offer("name"))
        self.assertTrue(restarted.pedagogical_memory.load("name.01")["assisted"])

    def test_bank_reservation_prevents_second_opening_card(self):
        self.greetings()
        self.now+=timedelta(days=1)
        card=self.p.review.offer("name")
        self.assertIsNotNone(card)
        self.assertIsNone(self.p.adaptation.offer("name"))
        self.p.review.resolve("name",card["task"],skip=True)
        self.assertIsNone(self.p.adaptation.offer("name"))

    def test_unavailable_speech_does_not_count_as_language_failure(self):
        card=self.urgent()
        self.assertEqual(self.p.adaptation.resolve(card,answer="Bye",confirmed=True,transcript_reviewed=False),"unavailable")
        row=self.p.adaptation.snapshot()[0]
        self.assertEqual(row["result"],"unavailable")
        self.assertEqual(self.p.next()["step"]["id"],"name.01")

    def test_concurrent_resolution_is_once_only(self):
        card=self.urgent()
        def submit(_):
            return self.planner().adaptation.resolve(card,answer="Hello",confirmed=True,transcript_reviewed=True)
        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(sorted(workers.map(submit,range(2))),["recalled","stale"])

    def _earlier_greeting_gap(self,*,reviewed):
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.adaptation.note("greetings.03","verified_mismatch",confirmed=True,
                                         response="Bye",transcript_reviewed=True))
        self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,
                                  assisted=True,transcript_reviewed=True))
        for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye")):
            self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
        self.assertTrue(p.observe("greetings.06",transcript="Hi",confirmed=True,
                                  transcript_reviewed=reviewed))
        self.assertEqual(p.next()["lesson"]["id"],"name")

    def test_unreviewed_later_application_keeps_earlier_verified_gap(self):
        self._earlier_greeting_gap(reviewed=False)
        self.now+=timedelta(minutes=9)
        self.assertIsNone(self.p.adaptation.offer("name",urgent_only=True))
        self.now+=timedelta(minutes=1)
        before=self.p.completed()
        card=self.p.adaptation.offer("name",urgent_only=True)
        self.assertIsNotNone(card)
        self.assertEqual((card["reason"],card["input"]),("verified_mismatch","speech"))
        self.assertEqual(self.p.completed(),before)
        self.assertIsNone(self.p.review.offer("name"))

    def test_later_independent_reviewed_application_clears_earlier_gap(self):
        self._earlier_greeting_gap(reviewed=True)
        self.now+=timedelta(minutes=10)
        self.assertIsNone(self.p.adaptation.offer("name",urgent_only=True))
        self.assertIsNone(self.p.adaptation.offer("name"))
        self.assertEqual(self.p.next()["lesson"]["id"],"name")

    def test_routine_spaced_review_after_day_and_profile_isolation(self):
        self.greetings()
        self.assertIsNone(self.p.adaptation.offer("name"))
        self.now+=timedelta(days=1)
        self.assertIsNone(self.p.adaptation.offer("name",urgent_only=True))
        card=self.p.adaptation.offer("name")
        self.assertEqual(card["reason"],"scheduled")
        self.assertEqual(self.planner("other").adaptation.snapshot(),[])
        self.assertIsNone(self.planner("other").adaptation.offer("greetings"))
        self.assertEqual(self.p.adaptation.resolve(card,skip=True),"skipped")

    def test_legacy_rows_never_unlock_adaptive_tasks(self):
        self.greetings()
        with self.store._transaction() as db:
            db.execute("DELETE FROM guided_skill_observations")
            db.execute("DELETE FROM guided_step_observations")
        self.now+=timedelta(days=30)
        self.assertIsNone(self.p.adaptation.offer("name"))

    def test_written_rehearsal_does_not_credit_oral_recall(self):
        p=self.p
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi"),("greetings.03","Hi"),
                           ("greetings.04","Bye"),("greetings.05","Bye")):
            p.observe(sid,transcript=answer,confirmed=True)
        self.assertTrue(p.observe_written_rehearsal("greetings.06","Hello"))
        self.now+=timedelta(days=1)
        card=p.adaptation.offer("name",urgent_only=True)
        self.assertEqual(card["reason"],"written_rehearsal")
        self.assertEqual(card["input"],"speech")
        self.assertIsNone(p.adaptation.snapshot()[0]["result"])

    def verified_greetings(self,*,reviewed=True,assisted=False):
        for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi"),("greetings.03","Hi"),
                           ("greetings.04","Bye"),("greetings.05","Bye"),("greetings.06","Hello")):
            self.assertTrue(self.p.observe(sid,transcript=answer,confirmed=True,
                                           transcript_reviewed=reviewed,assisted=assisted and sid=="greetings.06"))

    def test_reduction_is_separate_from_observed_skill_and_resumes(self):
        self.verified_greetings()
        before=self.p.observations()
        self.assertTrue(self.p.reduction.reduce("name.01"))
        self.assertFalse(self.p.reduction.reduce("name.01"))
        p=self.planner()
        self.assertEqual(p.next()["step"]["id"],"name.02")
        self.assertEqual(p.observations(),before)
        progress=p.progress_snapshot()
        self.assertEqual(progress["completed_steps"],7)
        self.assertEqual(progress["adaptively_reduced_steps"],1)
        self.assertEqual(progress["typed_observations"],6)
        self.assertEqual(progress["legacy_completion_without_observation"],0)
        self.assertEqual(p.reduction.snapshot()[0]["source_steps"],["greetings.03","greetings.06"])
        self.assertFalse(p.reduction.snapshot()[0]["independent_mastery"])
        self.assertEqual(self.planner("other").reduction.snapshot(),[])

    def test_reduction_requires_recent_reviewed_unassisted_applications(self):
        self.verified_greetings(reviewed=False)
        self.assertFalse(self.p.reduction.reduce("name.01"))
        self.assertEqual(self.p.next()["step"]["id"],"name.01")

    def test_reduction_does_not_use_assisted_application(self):
        self.verified_greetings(assisted=True)
        self.assertFalse(self.p.reduction.reduce("name.01"))

    def test_reduction_does_not_use_stale_observations(self):
        self.verified_greetings()
        self.now+=timedelta(days=8)
        self.assertFalse(self.p.reduction.reduce("name.01"))

    def test_reduction_preserves_new_model_and_out_of_order_steps(self):
        self.assertFalse(self.p.reduction.reduce("greetings.01"))
        self.assertFalse(self.p.reduction.reduce("name.01"))
        self.verified_greetings()
        self.assertTrue(self.p.reduction.reduce("name.01"))
        self.assertFalse(self.p.reduction.reduce("name.02"))
        self.assertFalse(self.p.reduction.reduce("meet.01"))
        self.assertEqual(self.p.next()["step"]["id"],"name.02")

    def test_concurrent_reduction_is_once_only(self):
        self.verified_greetings()
        with ThreadPoolExecutor(2) as workers:
            result=list(workers.map(lambda _:self.planner().reduction.reduce("name.01"),range(2)))
        self.assertEqual(sorted(result),[False,True])
        self.assertEqual(len(self.p.reduction.snapshot()),1)
