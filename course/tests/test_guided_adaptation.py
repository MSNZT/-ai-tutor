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

class ReviewCandidateTests(unittest.TestCase):
    def record(self,step_id,context,order,day=1,route="a0.sample.v1"):
        return {"key":(route,step_id),
                "step":{"id":step_id,"kind":"recall","instruction":context,"cue":""},
                "order":order,
                "observation":{"observed_at":datetime(2026,1,day,tzinfo=timezone.utc).isoformat()}}

    def attempt(self,record,day):
        at=datetime(2026,1,day,tzinfo=timezone.utc).isoformat()
        return {"exercise_route":record["key"][0],"exercise_step":record["key"][1],
                "presented_at":at,"completed_at":at,"result":"recalled"}

    def test_rotates_across_successive_delayed_reviews(self):
        from guided_adaptation import select_review_candidate
        a=self.record("a","first context",0)
        b=self.record("b","other context",1)
        state={"source":b,"candidates":[a,b],"attempts":[]}
        self.assertEqual(select_review_candidate(state),a)
        state["attempts"]=[self.attempt(a,2)]
        self.assertEqual(select_review_candidate(state),b)
        state["attempts"].append(self.attempt(b,5))
        self.assertEqual(select_review_candidate(state),a)

    def test_recent_main_application_and_duplicate_contexts(self):
        from guided_adaptation import select_review_candidate
        a=self.record("a","first context",0)
        b=self.record("b","other context",1,day=4)
        duplicate=self.record("duplicate","first context",2)
        state={"source":b,"candidates":[a,b,duplicate],"attempts":[self.attempt(a,2)]}
        # A newer main application is the actual latest context.
        self.assertNotEqual(select_review_candidate(state)["key"],b["key"])
        state["attempts"]=[self.attempt(a,5)]
        # A different ID with the identical context is not a new example.
        self.assertEqual(select_review_candidate(state),b)
        # A bank row has no exercise identity and cannot erase the last
        # reviewed context; scheduling still accounts for it elsewhere.
        state["attempts"].append({"task_id":"bank","presented_at":"2026-01-06T00:00:00+00:00",
                                  "completed_at":"2026-01-06T00:00:00+00:00"})
        self.assertEqual(select_review_candidate(state),b)

    def test_form_gap_priority_and_single_candidate(self):
        from guided_adaptation import select_review_candidate
        a=self.record("a","first context",0)
        b=self.record("b","other context",1)
        state={"source":b,"candidates":[a,b],"attempts":[self.attempt(a,2)],"form_gap":a["key"]}
        self.assertEqual(select_review_candidate(state),a)
        state["form_gap"]=None
        state["candidates"]=[a]
        self.assertEqual(select_review_candidate(state),a)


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

    def complete_until(self,target):
        for _ in range(100):
            step=self.p.next()["step"]
            if step["id"]==target:
                return
            answer=step["accept"][0]
            if step["kind"]=="personal":
                answer+=" Alex"
            self.assertTrue(self.p.observe(step["id"],transcript=answer,confirmed=True,
                                           transcript_reviewed=True),step["id"])
        self.fail("Target step not reached: "+target)

    def form_gap(self):
        self.complete_until("people.08")
        p=self.p
        self.assertFalse(p.adaptation.note("people.08","verified_mismatch",confirmed=True,
                                           response="She read",transcript_reviewed=False))
        self.assertEqual(p.adaptation.form_error_snapshot(),[])
        self.assertTrue(p.adaptation.note("people.08","verified_mismatch",confirmed=True,
                                          response="She read",transcript_reviewed=True))
        self.assertTrue(p.adaptation.note_written_form("people.08","She read",confirmed=True))
        memory=p.pedagogical_memory.form_error_context("people.08")
        self.assertEqual({r["category"] for r in memory},{"third_person_s"})
        self.assertNotIn("She read",str(memory))
        self.assertTrue(p.observe("people.08",transcript="She reads",confirmed=True,
                                  assisted=True,transcript_reviewed=True))
        rows={r["channel"]:r for r in p.adaptation.form_error_snapshot()}
        self.assertEqual(rows["speech_reviewed"]["status"],"corrected_with_help")
        self.assertEqual(rows["written_rehearsal"]["status"],"needs_review")
        self.now+=timedelta(minutes=11)
        card=p.adaptation.offer("be",urgent_only=True)
        self.assertIsNotNone(card)
        self.assertEqual(card["reason"],"verified_mismatch")
        self.assertEqual(p.adaptation.exercise(card)["id"],"people.08.review")
        self.assertEqual(p.adaptation.exercise(card)["accept"],["she likes tea"])
        self.assertNotIn("accept",card)
        return card

    def test_form_repair_and_independent_transfer_are_different(self):
        card=self.form_gap()
        p=self.planner()
        self.assertEqual(p.adaptation.offer("be"),card)
        before=p.completed()
        self.assertEqual(p.adaptation.resolve(card,answer="She likes tea",confirmed=True,
                                               transcript_reviewed=False),"recalled")
        rows={r["channel"]:r for r in p.adaptation.form_error_snapshot()}
        self.assertEqual(rows["speech_reviewed"]["status"],"transfer_provisional")
        self.assertEqual(rows["written_rehearsal"]["status"],"needs_review")
        self.assertEqual(before,p.completed())
        self.complete_until("polite.01")
        self.now+=timedelta(days=1,minutes=1)
        card=p.adaptation.offer("polite",urgent_only=True)
        self.assertIsNotNone(card)
        self.assertEqual(p.adaptation.exercise(card)["id"],"people.08.review")
        self.assertEqual(p.adaptation.resolve(card,answer="She likes tea",confirmed=True,
                                             transcript_reviewed=True),"recalled")
        rows={r["channel"]:r for r in p.adaptation.form_error_snapshot()}
        self.assertEqual(rows["speech_reviewed"]["status"],"transfer_verified")
        self.assertFalse(rows["speech_reviewed"]["independent_mastery"])
        self.assertEqual(rows["written_rehearsal"]["status"],"needs_review")

    def test_variant_error_requires_a_different_phrase_again(self):
        card=self.form_gap()
        p=self.p
        self.assertEqual(p.adaptation.resolve(card,answer="She like tea",confirmed=True,
                                             transcript_reviewed=True),"needs_review")
        self.complete_until("polite.01")
        self.now+=timedelta(days=1,minutes=1)
        card=p.adaptation.offer("polite",urgent_only=True)
        self.assertIsNotNone(card)
        self.assertEqual(p.adaptation.exercise(card)["id"],"people.08")
        self.assertTrue(p.adaptation.mark_assisted(card))
        self.assertEqual(p.adaptation.resolve(card,answer="She reads",confirmed=True,
                                             transcript_reviewed=True),"recalled_assisted")
        row=next(r for r in p.adaptation.form_error_snapshot() if r["channel"]=="speech_reviewed")
        self.assertEqual(row["occurrences"],2)
        self.assertEqual(row["status"],"needs_review")

    def test_composition_review_bank_rejects_future_models(self):
        import json
        from guided_composition_reviews import load_reviews
        path=ROOT/"authoring"/"lessons"/"composition_reviews.json"
        data=json.loads(path.read_bytes())
        self.assertEqual(len(load_reviews(self.p.plan,self.p.adaptation.contract,ROOT)),4)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            out=root/"authoring"/"lessons"/path.name
            out.parent.mkdir(parents=True)
            data["reviews"][0]["composition"]["source"]="be.08"
            out.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaises(ValueError):
                load_reviews(self.p.plan,self.p.adaptation.contract,root)

    def test_classifier_does_not_infer_from_asr_or_general_language(self):
        from guided_form_errors import classify
        steps=self.p.plan.steps
        for sid,answer,category in (
            ("people.08","She read","third_person_s"),
            ("people.07","We reads","base_verb"),
            ("be.09","They is tired","be_agreement"),
            ("be.09","They tired","missing_be"),
            ("actions.07","I water like","word_order"),
            ("people.08","She read?",None),
            ("people.08","She read или reads",None),
            ("people.08","She read books",None),
            ("people.08","She reads",None),
            ("actions.06","Work I",None),
        ):
            with self.subTest(sid=sid,answer=answer):
                self.assertEqual(classify(steps[sid][1],answer),category)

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

    def test_retention_card_resumes_across_midnight_and_uses_daily_budget(self):
        from unittest.mock import patch
        self.greetings()
        self.now+=timedelta(days=1)
        # Simulate the final route boundary; actual exposure, reservations,
        # resolution and profile restart use the real SQLite store.
        for mode,profile in (("bank","p"),("adaptive","oral")):
            if profile!="p":
                self.p=self.planner(profile)
                self.greetings()
                self.now+=timedelta(days=1)
            p=self.p
            with patch.object(p.plan,"next_phase",None), patch.object(
                    p,"_next",return_value={"action":"guided_route_complete"}):
                card=p.review.offer(None) if mode=="bank" else p.adaptation.offer(None)
                self.assertIsNotNone(card)
                previous_day=card["lesson"]
                self.now+=timedelta(days=1)
            p=self.planner(profile)
            with patch.object(p.plan,"next_phase",None), patch.object(
                    p,"_next",return_value={"action":"guided_route_complete"}):
                if mode=="bank":
                    self.assertIsNone(p.adaptation.offer(None))
                    self.assertEqual(p.review.offer(None),card)
                    self.assertEqual(p.review.resolve(previous_day,card["task"],skip=True),"skipped")
                else:
                    self.assertIsNone(p.review.offer(None))
                    self.assertEqual(p.adaptation.offer(None),card)
                    self.assertEqual(p.adaptation.resolve(card,skip=True),"skipped")
                self.assertIsNone(p.review.offer(None))
                self.assertIsNone(p.adaptation.offer(None))
                self.now+=timedelta(days=1)
                with self.store._connection() as db:
                    self.assertNotEqual(p.review._opening_lesson(db),previous_day)
                    self.assertIsNotNone(p.review._opening_lesson(db))

    def test_ordinary_bank_yields_to_older_due_adaptive_but_not_its_reservation(self):
        from unittest.mock import patch
        self.greetings()
        self.now+=timedelta(days=2)
        p=self.p
        with self.store._connection() as db:
            candidate=p.review._candidate(db,self.now)
            adaptive=p.adaptation._select(db,self.now,urgent_only=False)
        self.assertIsNotNone(candidate)
        self.assertIsNotNone(adaptive)
        # Only the due time is controlled; real selection and reservation
        # remain in production. A normal written review must not starve oral.
        older=(*adaptive[:1],candidate[2]-timedelta(hours=1),*adaptive[2:])
        with patch.object(p.adaptation,"_select",return_value=older):
            card=p.adaptation.offer("name",compare_bank=True)
        self.assertIsNotNone(card)
        self.assertIsNone(p.review.offer("name"))
        self.assertEqual(p.adaptation.resolve(card,skip=True),"skipped")

    def test_reported_written_weakness_precedes_ordinary_adaptive_review(self):
        from unittest.mock import patch
        self.greetings()
        self.now+=timedelta(days=2)
        p=self.p
        with self.store._connection() as db:
            candidate=p.review._candidate(db,self.now)
            adaptive=p.adaptation._select(db,self.now,urgent_only=False)
        self.assertIsNotNone(candidate)
        self.assertIsNotNone(adaptive)
        # A reported weakness wins even against a more overdue routine task.
        older=(*adaptive[:1],candidate[2]-timedelta(hours=1),*adaptive[2:])
        weak=(True,False,*candidate[2:])
        with patch.object(p.adaptation,"_select",return_value=older), patch.object(
                p.review,"_candidate",return_value=weak):
            self.assertIsNone(p.adaptation.offer("name",compare_bank=True))
            self.assertEqual(p.review.offer("name")["task"],candidate[3])
        self.assertIsNone(p.adaptation.offer("name",compare_bank=True))

    def test_current_history_validates_binding_and_excludes_other_routes(self):
        card=self.urgent()
        p=self.p
        # Merely reserving a review cannot reset an established due date.
        with self.store._connection() as db:
            self.assertFalse(any(p.adaptation._history(db).values()))
        self.assertEqual(p.adaptation.resolve(card,answer="Hello",confirmed=True,
                                              transcript_reviewed=True),"recalled")
        with self.store._transaction() as db:
            history=p.adaptation._history(db)
            self.assertEqual(sum(map(len,history.values())),1)
            db.execute("UPDATE guided_adaptive_reviews SET route_id=? WHERE profile=?",
                       ("unrelated.route","p"))
            self.assertEqual(p.adaptation._history(db),{})
            db.execute("UPDATE guided_adaptive_reviews SET route_id=?,exercise_hash=? WHERE profile=?",
                       (p.plan.route_id,"obsolete","p"))
            with self.assertRaisesRegex(ValueError,"Adaptive review history"):
                p.adaptation._history(db)

    def test_bank_history_ignores_pending_and_validates_revision(self):
        self.greetings()
        self.now+=timedelta(days=1)
        p=self.p
        card=p.review.offer("name")
        self.assertIsNotNone(card)
        with self.store._connection() as db:
            self.assertEqual(list(p.review._history(db)),[])
        self.assertEqual(p.review.resolve("name",card["task"],skip=True),"skipped")
        with self.store._transaction() as db:
            self.assertEqual(len(list(p.review._history(db))),1)
            db.execute("UPDATE guided_bank_reviews SET route_id=? WHERE profile=?",("unrelated.route","p"))
            self.assertEqual(list(p.review._history(db)),[])
            db.execute("UPDATE guided_bank_reviews SET route_id=?,binding_hash=? WHERE profile=?",
                       (p.plan.route_id,"obsolete","p"))
            with self.assertRaisesRegex(ValueError,"Guided review history"):
                list(p.review._history(db))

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

    def test_reduction_preserves_practice_when_same_skill_has_open_gap(self):
        from unittest.mock import patch
        self.verified_greetings()
        p=self.p
        binding=p.skill_bindings["name.01"]
        skill=next(iter(next(iter(binding.variants.values()))))
        with self.store._connection() as db:
            exposed,states=p.adaptation._review_states(db,self.now)
        key=(skill,binding.mode)
        self.assertIn(key,states)
        states[key]={**states[key],"reason":"help_requested"}
        # Simulate the shared scheduler's open gap, not an altered authored
        # source exercise. The shortening decision must respect it too.
        with patch.object(p.adaptation,"_review_states",return_value=(exposed,states)):
            self.assertFalse(p.reduction.reduce("name.01"))
        self.assertEqual(p.next()["step"]["id"],"name.01")
        self.assertEqual(p.reduction.snapshot(),[])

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
