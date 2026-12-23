"""Independent A0 readiness regressions; fixture ratings are not learner evidence."""
import sys
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from course_session import CourseSession
from a0_assessment import report,public_summary
from guided_test_fixtures import complete_step_fixture

class A0AssessmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
        cls.session=CourseSession(Path(tmp.name)/"learner.sqlite",ROOT,allow_draft=True,
                                  clock=lambda:cls.now,capabilities=("written_response",))
        cls.phases=cls.session.practice.course.trajectory["A0"]
        cls.first=cls.phases[0]["outcomes"][0]
        cls.second=cls.phases[0]["outcomes"][1]

    def setUp(self):
        type(self).now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.s=self.session
        for profile in ("p","other"):
            self.s.delete_profile(profile)

    def complete_first_phase(self):
        p=self.s.guided_planner("p")
        for _ in p.plan.steps:
            action=p.next()
            if action["action"]=="guided_route_complete":
                break
            complete_step_fixture(self,p,action["step"])
        self.assertEqual(p.next()["action"],"guided_route_complete")

    def snapshot(self,profile="p"):
        return self.s.a0_assessment(profile)

    def row(self,snapshot,oid):
        return next(r for r in snapshot["outcomes"] if r["outcome_id"]==oid)

    def record(self,oid,stage="initial",*,rating="demonstrated",assisted=False):
        a=self.s.diagnostics.present("p",oid,stage)
        self.s.diagnostics.record("p",a["attempt_id"],response="PRIVATE_FIXTURE_RESPONSE",
                                  rating=rating,assisted=assisted,reviewer="PRIVATE_FIXTURE_REVIEWER")
        return a

    def test_inventory_complete_private_and_no_unearned_candidates(self):
        r=self.snapshot()
        self.assertEqual(r["totals"]["outcomes"],57)
        self.assertEqual(len(r["areas"]),10)
        self.assertEqual(sum(a["outcomes"] for a in r["areas"]),57)
        self.assertEqual({a["id"]:a["outcomes"] for a in r["areas"]},
                         {"listening":5,"reading":5,"spoken_production":3,"interaction":3,"writing":2,
                          "grammar":16,"lexis":11,"phonology":6,"pragmatics":4,"integration":2})
        self.assertEqual(r["status"],"route_in_progress")
        self.assertFalse(r["route_complete"])
        self.assertGreater(r["totals"]["runtime_blocked"],0)
        self.assertIsNone(r["next_check"])
        self.assertIsNone(r["level_awarded"])
        self.assertFalse(r["promotion_automatic"])
        self.assertEqual(r["totals"]["paired_candidates"],0)
        self.assertEqual(self.row(r,self.first)["initial"]["availability"],"after_phase")
        self.assertFalse(any(k in str(r) for k in ("reference_answers","criterion","recording_sha256","correct_index")))
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.s.present_next_a0_check("p",self.first,"initial")
        self.assertEqual(self.s.diagnostics.observation_snapshot("p"),[])

    def test_guided_phase_enables_fresh_checks_not_evidence(self):
        self.complete_first_phase()
        r=self.snapshot()
        self.assertEqual([p["complete"] for p in r["phases"]],[True,False,False,False])
        self.assertEqual(r["totals"]["initial_candidates"],0)
        self.assertEqual(r["totals"]["paired_candidates"],0)
        self.assertEqual((r["next_check"]["outcome_id"],r["next_check"]["stage"]),(self.first,"initial"))
        self.assertEqual(self.row(r,self.first)["initial"]["availability"],"ready")
        self.assertEqual(self.row(r,"en.a0.lexis.03.o03")["initial"]["availability"],"after_phase")
        public=public_summary(r)
        self.assertNotIn("outcomes",public)
        self.assertEqual(set(public["next_check"]),{"stage","area_title"})
        self.assertNotIn(r["next_check"]["goal"],str(public))
        self.assertIsNone(self.snapshot("other")["next_check"])
        # Opening a different recommendation must not consume any item.
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.s.present_next_a0_check("p",self.second,"initial")
        a=self.s.present_next_a0_check("p",self.first,"initial")
        self.assertTrue(a["fresh_within_ledger"])
        self.assertIsNone(self.snapshot()["next_check"])
        self.assertTrue(self.snapshot()["blocked_by_active_attempt"])
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.s.present_next_a0_check("p",self.first,"initial")
        self.s.diagnostics.record("p",a["attempt_id"],response="PRIVATE_FIXTURE_RESPONSE",
                                  rating="demonstrated",assisted=False,reviewer="PRIVATE_FIXTURE_REVIEWER")
        r=self.snapshot()
        self.assertEqual(r["totals"]["initial_candidates"],1)
        self.assertEqual(r["totals"]["paired_candidates"],0)
        self.assertEqual(self.row(r,self.first)["delayed"]["availability"],"not_due")
        self.assertEqual(r["next_check"]["stage"],"initial")
        self.assertNotIn("PRIVATE_FIXTURE",str(r))
        type(self).now+=timedelta(days=7)
        r=self.snapshot()
        self.assertEqual((r["next_check"]["outcome_id"],r["next_check"]["stage"]),(self.first,"delayed"))
        a=self.s.present_next_a0_check("p",self.first,"delayed")
        self.s.diagnostics.record("p",a["attempt_id"],response="another fixture",
                                  rating="demonstrated",assisted=False,reviewer="fixture")
        r=self.snapshot()
        self.assertEqual(r["totals"]["paired_candidates"],1)
        self.assertTrue(self.row(r,self.first)["paired_candidate"])
        self.assertFalse(r["route_complete"])
        self.assertIsNone(r["level_awarded"])
        self.assertEqual(self.s.snapshot("p")["a0_assessment"],r)

    def test_gap_assistance_abandonment_and_review_require_distinct_treatment(self):
        third=self.phases[0]["outcomes"][2]
        self.record(self.first,rating="partial")
        self.record(self.second,assisted=True)
        a=self.s.diagnostics.present("p",third,"initial")
        self.s.diagnostics.abandon("p",a["attempt_id"])
        r=self.snapshot()
        self.assertEqual(r["review_outcomes"],[self.first])
        self.assertCountEqual(r["fresh_checks_required"],[self.first,self.second,third])
        self.assertEqual(r["totals"]["initial_candidates"],0)
        self.assertEqual(self.row(r,self.second)["initial"]["state"],"assisted")
        self.assertEqual(self.row(r,third)["initial"]["state"],"ungraded")
        self.assertEqual(self.row(r,third)["delayed"]["availability"],"needs_fresh_initial")
        self.assertFalse(self.row(r,third)["language_gap"])
        # A partial response may be retained and checked later, but does not
        # earn an independent pair even if the second item succeeds.
        type(self).now+=timedelta(days=7)
        self.record(self.first,"delayed")
        r=self.snapshot()
        self.assertFalse(self.row(r,self.first)["paired_candidate"])
        self.assertTrue(self.row(r,self.first)["fresh_check_required"])
        self.assertEqual(self.snapshot("other")["fresh_checks_required"],[])

    def test_due_recommendation_suppressed_during_active_practice(self):
        self.complete_first_phase()
        self.record(self.first)
        type(self).now+=timedelta(days=7)
        target=next(t["id"] for t in self.s.practice.course.targets.values()
                    if t["level"]=="A0" and t["domain"]=="writing" and t["text_ready"])
        self.s.practice.mark_taught("p",target)
        a=self.s.practice.present("p",target)
        r=self.snapshot()
        self.assertTrue(r["blocked_by_active_attempt"])
        self.assertIsNone(r["next_check"])
        with self.assertRaisesRegex(ValueError,"recommendation"):
            self.s.present_next_a0_check("p",self.first,"delayed")
        self.s.abandon_practice("p",a["attempt_id"])
        self.assertEqual(self.snapshot()["next_check"]["stage"],"delayed")

    def test_remediation_inventory_for_every_assessed_goal(self):
        from a0_assessment import PRACTICE_ONLY
        from a0_remediation import recommendations
        # A synthetic read model exercises the authored coverage contract,
        # without presenting any diagnostic task or awarding any evidence.
        snapshot=self.snapshot()
        course=self.s.practice.course
        for row in snapshot["outcomes"]:
            row["language_gap"]=row["outcome_id"] not in PRACTICE_ONLY
        pending=recommendations(course,snapshot)
        self.assertEqual(pending["awaiting_instruction"],53)
        self.assertEqual(pending["lessons"],[])
        for phase in snapshot["phases"]:
            phase["complete"]=True
        options=recommendations(course,snapshot)
        self.assertEqual(options["status"],"ready")
        self.assertEqual(options["gap_count"],53)
        self.assertEqual(options["awaiting_instruction"],0)
        self.assertEqual(options["unmapped"],0)
        self.assertTrue(options["lessons"])
        self.assertEqual(len(options["lessons"]),
                         len({(x["phase_id"],x["lesson_id"]) for x in options["lessons"]}))
        for lesson in options["lessons"]:
            self.assertEqual(set(lesson),{"phase_id","lesson_id","title","areas"})
        snapshot["blocked_by_active_attempt"]=True
        self.assertEqual(recommendations(course,snapshot)["status"],"blocked")
        self.assertEqual(recommendations(course,snapshot)["lessons"],[])

    def test_remediation_real_gap_profile_staleness_and_isolated_replay(self):
        from unittest.mock import patch
        from a0_remediation import recommendations
        from ui_catalog import completed_remediation_lesson
        from lesson_planner import LessonPlanner
        course=self.s.practice.course
        self.record(self.first,rating="partial")
        self.record(self.second,assisted=True)
        self.assertEqual(recommendations(course,self.snapshot())["status"],"after_instruction")
        self.complete_first_phase()
        before=self.snapshot()
        options=recommendations(course,before)
        self.assertEqual(options["gap_count"],1)
        self.assertEqual(options["status"],"ready")
        self.assertNotIn("PRIVATE_FIXTURE",str(options))
        chosen=options["lessons"][0]
        phase,lesson=chosen["phase_id"],chosen["lesson_id"]
        with patch("ui_catalog.list_profiles",return_value=("p",[{"id":"p","study_level":"A0"}])):
            self.assertEqual(completed_remediation_lesson(self.s,"p","A0",phase,lesson),chosen)
            for args in (("other","A0",phase,lesson),("p","A1",phase,lesson),
                         ("p","A0","a0.phase.04",lesson),("p","A0",phase,"invalid")):
                with self.assertRaises(ValueError):
                    completed_remediation_lesson(self.s,*args)
            # Exercise the actual disposable planner used by the bridge.
            with tempfile.TemporaryDirectory() as d:
                replay=CourseSession(Path(d)/"replay.sqlite",ROOT,allow_draft=True,
                                     clock=lambda:self.now,capabilities=("written_response",))
                replay.practice.disposable_replay=True
                planner=LessonPlanner(replay.practice,"training",level="A0",phase=phase,replay_lesson=lesson)
                self.assertEqual([x["id"] for x in planner.plan.lessons],[lesson])
                for _ in planner.plan.steps:
                    action=planner.next()
                    if action["action"]=="guided_route_complete":
                        break
                    complete_step_fixture(self,planner,action["step"])
                self.assertEqual(planner.next()["action"],"guided_route_complete")
            self.assertEqual(self.snapshot(),before)
            # At the real retry time, a newly opened variant blocks training.
            type(self).now+=timedelta(days=1)
            retry=self.s.begin_mobile_a0_check("p")
            self.assertIsNotNone(retry)
            self.assertEqual(recommendations(course,self.snapshot())["status"],"blocked")
            with self.assertRaises(ValueError):
                completed_remediation_lesson(self.s,"p","A0",phase,lesson)
            self.assertEqual(retry["task"]["outcome_id"],self.first)
            key=self.s.catalog.scorer_reference(retry["task"]["id"])
            self.s.diagnostics.record_text_evidence("p",retry["attempt_id"],response="fixture",
                ratings=dict.fromkeys(key["dimensions"],"demonstrated"),assisted=False,reviewer="fixture")
            self.assertEqual(recommendations(course,self.snapshot())["status"],"no_gaps")
            self.assertFalse(self.row(self.snapshot(),self.first)["paired_candidate"])
            with self.assertRaises(ValueError):
                completed_remediation_lesson(self.s,"p","A0",phase,lesson)

    def test_skipped_reserve_does_not_erase_a_prior_language_gap(self):
        self.record(self.first,rating="partial")
        type(self).now+=timedelta(days=1)
        reserve=self.s.catalog.stage_task_ids(self.first,"initial")[1]
        retry=self.s.diagnostics.present_a0_candidate("p",self.first,"initial",expected_task=reserve)
        self.s.diagnostics.skip_standalone("p",retry["attempt_id"],assisted=False)
        row=self.row(self.snapshot(),self.first)
        self.assertEqual(row["initial"]["state"],"ungraded")
        self.assertTrue(row["language_gap"])
        self.assertIn(self.first,self.snapshot()["review_outcomes"])
        self.assertFalse(row["paired_candidate"])

    def test_local_skip_is_profile_scoped_versioned_and_never_graded(self):
        from unittest.mock import patch
        a=self.s.diagnostics.present("p",self.first,"initial")
        self.s.diagnostics.present("other",self.first,"initial")
        token=self.s.pending_mobile_a0_close_token("p")
        other_token=self.s.pending_mobile_a0_close_token("other")
        self.assertNotEqual(token,a["attempt_id"])
        self.assertNotEqual(token,other_token)
        self.assertEqual(self.s.validate_mobile_a0_start("p",expected_modality="text",resume_token=token)["status"],"resume")
        for stale in (None,other_token):
            with self.assertRaises(ValueError):
                self.s.validate_mobile_a0_start("p",expected_modality="text",resume_token=stale)
        with self.assertRaises(ValueError):
            self.s.skip_pending_mobile_a0_check("p",other_token)
        with self.assertRaisesRegex(ValueError,"независимой проверке"):
            self.s.require_mobile_a0_check_closed("p")
        # No readiness check, audio adapter or provider is needed for skip.
        with patch.object(self.s.diagnostics,"readiness",side_effect=AssertionError("not needed")):
            self.s.skip_pending_mobile_a0_check("p",token)
        self.assertIsNone(self.s.pending_mobile_a0_close_token("p"))
        self.s.require_mobile_a0_check_closed("p")
        self.assertTrue(self.s.pending_mobile_a0_check("other"))
        self.assertEqual(self.s.pending_mobile_a0_close_token("other"),other_token)
        row=self.row(self.snapshot(),self.first)
        self.assertEqual(row["initial"]["state"],"ungraded")
        self.assertTrue(row["fresh_check_required"])
        self.assertFalse(row["language_gap"])
        self.assertFalse(row["paired_candidate"])
        self.s.diagnostics.present("p",self.second,"initial")
        newer=self.s.pending_mobile_a0_close_token("p")
        self.assertNotEqual(token,newer)
        with self.assertRaises(ValueError):
            self.s.skip_pending_mobile_a0_check("p",token)
        self.assertEqual(self.s.pending_mobile_a0_close_token("p"),newer)
        with self.assertRaises(ValueError):
            self.s.validate_mobile_a0_start("p",expected_modality="text",resume_token=token)
        self.assertEqual(self.s.validate_mobile_a0_start("p",expected_modality="text",resume_token=newer)["status"],"resume")
        self.s.skip_pending_mobile_a0_check("p",newer)
        self.s.skip_pending_mobile_a0_check("other",other_token)
        self.assertFalse(self.s.pending_mobile_a0_check("other"))

    def test_mobile_check_route_resume_skip_and_private_dimensions(self):
        self.assertIsNone(self.s.begin_mobile_a0_check("p"))
        self.complete_first_phase()
        public=public_summary(self.snapshot())
        self.assertEqual(public["mobile_executor"]["status"],"ready")
        self.assertNotIn("outcome_id",public["mobile_executor"])
        self.assertFalse(public["exit_gate"]["ready_for_final_review"])
        selected=self.s.mobile_a0_task_id("p",self.snapshot()["mobile_executor"])
        self.assertIsNone(self.s.begin_mobile_a0_check("p",expected_task_id="stale-task"))
        self.assertFalse(self.s.pending_mobile_a0_check("p"))
        first=self.s.begin_mobile_a0_check("p",expected_task_id=selected)
        self.assertEqual(first["task"]["id"],selected)
        self.assertEqual(first["task"]["modality"],"text")
        self.assertFalse(first["resumed"])
        self.assertEqual(self.snapshot()["mobile_executor"]["status"],"resume")
        self.assertEqual(self.s.mobile_a0_task_id("p",self.snapshot()["mobile_executor"]),selected)
        self.assertIsNone(self.s.begin_mobile_a0_check("p",expected_task_id="stale-task"))
        resumed=self.s.begin_mobile_a0_check("p",expected_task_id=selected)
        self.assertEqual(resumed["attempt_id"],first["attempt_id"])
        self.assertTrue(resumed["resumed"])
        key=self.s.catalog.scorer_reference(first["task"]["id"])
        self.s.diagnostics.record_text_evidence("p",first["attempt_id"],
            response="PRIVATE_WRITTEN_FIXTURE",ratings=dict.fromkeys(key["dimensions"],"demonstrated"),
            assisted=True,reviewer="fixture")
        r=self.snapshot()
        self.assertEqual(r["totals"]["initial_candidates"],0)
        self.assertIn(first["task"]["outcome_id"],r["fresh_checks_required"])
        self.assertNotIn("PRIVATE_WRITTEN_FIXTURE",str(r))
        self.assertNotIn("dimensions",str(public_summary(r)))
        second=self.s.begin_mobile_a0_check("p")
        self.assertNotEqual(second["task"]["id"],first["task"]["id"])
        self.s.diagnostics.skip_standalone("p",second["attempt_id"],assisted=False)
        row=self.row(self.snapshot(),second["task"]["outcome_id"])["initial"]
        self.assertEqual(row["state"],"ungraded")
        self.assertFalse(row["technical_failure"])
        self.assertTrue(row["fresh_check_required"])

    def test_ready_selection_token_cannot_spend_another_same_modality_item(self):
        self.complete_first_phase()
        selected=self.snapshot()["mobile_executor"]
        self.assertEqual(selected["status"],"ready")
        token=self.s.mobile_a0_ready_token("p",selected)
        self.assertNotEqual(token,self.s.mobile_a0_task_id("p",selected))
        self.assertNotEqual(token,self.s.mobile_a0_ready_token("other",selected))
        with self.assertRaisesRegex(ValueError,"Следующая проверка"):
            self.s.validate_mobile_a0_start("p",require_ready_token=True)
        self.assertEqual(self.s.validate_mobile_a0_start("p",expected_modality="text",
            ready_token=token,require_ready_token=True),selected)
        first=self.s.begin_mobile_a0_check("p")
        with self.assertRaises(ValueError):
            self.s.validate_mobile_a0_start("p",ready_token=token,require_ready_token=True)
        self.s.diagnostics.skip_standalone("p",first["attempt_id"],assisted=False)
        new=self.snapshot()["mobile_executor"]
        self.assertEqual(new["status"],"ready")
        self.assertEqual(new["modality"],selected["modality"])
        before=self.s.diagnostics.observation_snapshot("p")
        with self.assertRaisesRegex(ValueError,"Следующая проверка"):
            self.s.validate_mobile_a0_start("p",expected_modality="text",
                ready_token=token,require_ready_token=True)
        self.assertEqual(self.s.diagnostics.observation_snapshot("p"),before)
        self.assertEqual(self.s.validate_mobile_a0_start("p",expected_modality="text",
            ready_token=self.s.mobile_a0_ready_token("p",new),require_ready_token=True),new)

    def test_ordinary_retention_has_date_and_ready_counts_are_mobile(self):
        self.complete_first_phase()
        self.assertGreater(self.snapshot()["schedule"]["ready_initial"],0)
        first=self.record(self.first)
        waiting=self.snapshot()["schedule"]
        expected=(self.now+timedelta(days=7)).isoformat(timespec="microseconds")
        self.assertEqual(waiting["waiting_delayed"],1)
        self.assertEqual(waiting["next_delayed_at"],expected)
        self.assertEqual(waiting["ready_delayed"],0)
        self.assertIsNone(self.snapshot()["recovery"]["next_due_at"])
        self.assertEqual(public_summary(self.snapshot())["schedule"],waiting)
        type(self).now+=timedelta(days=7)-timedelta(seconds=1)
        self.assertEqual(self.snapshot()["schedule"]["ready_delayed"],0)
        type(self).now+=timedelta(seconds=1)
        due=self.snapshot()["schedule"]
        self.assertEqual(due["ready_delayed"],1)
        self.assertEqual(due["waiting_delayed"],0)
        self.assertIsNone(due["next_delayed_at"])
        self.assertEqual(self.snapshot()["mobile_executor"]["stage"],"delayed")
        self.s.begin_mobile_a0_check("p")
        blocked=self.snapshot()["schedule"]
        self.assertEqual((blocked["ready_initial"],blocked["ready_delayed"]),(0,0))

    def test_mobile_recovery_returns_fresh_variant_not_original(self):
        self.complete_first_phase()
        first=self.s.begin_mobile_a0_check("p")
        self.s.diagnostics.skip_standalone("p",first["attempt_id"],assisted=False)
        row=self.row(self.snapshot(),first["task"]["outcome_id"])
        self.assertEqual(row["initial"]["availability"],"retry_not_due")
        self.assertIsNotNone(self.snapshot()["recovery"]["next_due_at"])
        type(self).now+=timedelta(days=1)
        public=public_summary(self.snapshot())
        self.assertTrue(public["mobile_executor"]["retry"])
        self.assertNotIn("task_id",public["mobile_executor"])
        second=self.s.begin_mobile_a0_check("p")
        self.assertNotEqual(second["task"]["id"],first["task"]["id"])
        self.assertTrue(second["fresh_within_ledger"])
        self.assertFalse(second["resumed"])

    def test_mobile_coverage_and_no_text_substitute_for_speech_or_audio(self):
        modes={}
        for outcome in self.s.catalog.package.outcomes():
            if outcome["level"]!="A0":
                continue
            for stage in ("initial","delayed"):
                tid=self.s.catalog.task_id(outcome["id"],stage)
                mode=self.s.catalog.public_task(tid)["modality"]
                modes[mode]=modes.get(mode,0)+1
        self.assertEqual(modes,{"text":74,"hear":14,"hear_action":2,"say":10,"hear_say":2,"dialogue":12})
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases}
        r=report(self.s.diagnostics,"p",self.phases,progress)
        self.assertEqual(r["mobile_executor"]["modality"],"text")
        self.assertEqual(r["exit_gate"]["required_pairs"],53)
        self.assertEqual(r["exit_gate"]["practice_only_production_goals"],4)
        self.assertFalse(r["exit_gate"]["pronunciation_assessed"])
        practice=[x for x in r["outcomes"] if x.get("assessment_policy")=="practice_only"]
        self.assertEqual(len(practice),4)
        self.assertTrue(all(x["initial"]["availability"]=="practice_only" and not x["runtime_blocked"]
                            and not x["paired_candidate"] for x in practice))
        self.assertEqual(r["exit_gate"]["minimum_delay_days"],7)
        self.assertEqual(r["exit_gate"]["unmet"],["independent_pairs"])

    def test_simple_reactions_wait_for_practised_request_context(self):
        # The goal belongs to phase 1, but Sure is taught with requests in phase 3.
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases[:2]}
        goal="en.a0.lexis.03.o03"
        r=report(self.s.diagnostics,"p",self.phases,progress)
        self.assertEqual(self.row(r,goal)["initial"]["availability"],"after_phase")
        progress[self.phases[2]["id"]]={"total_steps":1,"completed_steps":1,
                                       "deferred_steps":0,"pending_tutor_reply":False}
        r=report(self.s.diagnostics,"p",self.phases,progress)
        self.assertEqual(self.row(r,goal)["initial"]["availability"],"ready")
        self.assertFalse(self.row(r,goal)["initial"]["independent_candidate"])

    def test_simple_reactions_remediation_includes_accepting_requests(self):
        from a0_remediation import recommendations
        goal="en.a0.lexis.03.o03"
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases[:2]}
        def options():
            current=report(self.s.diagnostics,"p",self.phases,progress)
            self.row(current,goal)["language_gap"]=True
            return recommendations(self.s.practice.course,current)
        before=options()
        self.assertEqual(before["awaiting_instruction"],1)
        self.assertEqual(before["lessons"],[])
        progress[self.phases[2]["id"]]={"total_steps":1,"completed_steps":1,
                                       "deferred_steps":0,"pending_tutor_reply":False}
        ready=options()
        self.assertEqual(ready["gap_count"],1)
        self.assertEqual(ready["awaiting_instruction"],0)
        self.assertEqual(ready["unmapped"],0)
        self.assertIn(("a0.phase.01","yesno"),{(l["phase_id"],l["lesson_id"]) for l in ready["lessons"]})
        self.assertIn(("a0.phase.03","needs_requests"),{(l["phase_id"],l["lesson_id"]) for l in ready["lessons"]})

    def test_full_real_route_and_all_required_pairs_exit_boundary(self):
        from unittest.mock import patch
        from a0_assessment import PRACTICE_ONLY
        # The complete authored route uses real planner transitions on an
        # isolated fixture profile, never a learner's database or model.
        for phase in self.phases:
            planner=self.s.guided_planner("p",phase=phase["id"])
            while (action:=planner.next())["action"]=="guided_step":
                complete_step_fixture(self,planner,action["step"])
            self.assertEqual(action["action"],"guided_route_complete")
        self.assertTrue(self.snapshot()["route_complete"])
        self.assertFalse(self.snapshot()["exit_gate"]["ready_for_final_review"])
        # Deliberately synthetic observations at the read boundary for ALL
        # modalities, including unavailable audio. Not an examiner or WAV test.
        rows=[]
        earlier=self.now
        type(self).now+=timedelta(days=7)
        for phase in self.phases:
            for oid in phase["outcomes"]:
                if oid in PRACTICE_ONLY:
                    continue
                for stage,at in (("initial",earlier),("delayed",self.now)):
                    task=self.s.catalog.task_id(oid,stage)
                    rows.append({"id":task,"task":task,"outcome":oid,"stage":stage,
                        "presented_at":at.isoformat(),"completed_at":at.isoformat(),
                        "rating":"demonstrated","assisted":0,"response_present":True,
                        "technical_failure":False,"form_status":None,"form_attempt_id":None,
                        "dimension_ratings":{}})
        self.assertEqual(len(rows),106)
        with patch.object(self.s.diagnostics,"observation_snapshot",return_value=rows):
            gate=self.snapshot()["exit_gate"]
            self.assertTrue(gate["ready_for_final_review"])
            self.assertEqual(gate["confirmed_candidate_pairs"],53)
            self.assertFalse(gate["promotion_automatic"])
            self.assertIsNone(self.snapshot()["level_awarded"])
            for modification in ({"assisted":1},{"technical_failure":True},
                                 {"presented_at":(self.now-timedelta(seconds=1)).isoformat()},
                                 {"completed_at":None,"rating":None,"response_present":False}):
                original=rows[1]
                rows[1]={**original,**modification}
                try:
                    self.assertFalse(self.snapshot()["exit_gate"]["ready_for_final_review"])
                    self.assertEqual(self.snapshot()["totals"]["paired_candidates"],52)
                finally:
                    rows[1]=original
        self.assertEqual(self.s.diagnostics.observation_snapshot("p"),[])

    def test_complete_route_without_diagnostics_is_not_confirmation(self):
        # Pure summary boundary with synthetic route progress, not an actual
        # completed learner route. No evidence is inserted.
        progress={p["id"]:{"total_steps":1,"completed_steps":1,"deferred_steps":0,
                            "pending_tutor_reply":False} for p in self.phases}
        r=report(self.s.diagnostics,"p",self.phases,progress)
        self.assertTrue(r["route_complete"])
        self.assertEqual(r["status"],"independent_evidence_pending")
        self.assertEqual(r["totals"]["paired_candidates"],0)
        self.assertIsNone(r["level_awarded"])
        # A pending reply prevents even a fully counted phase from being
        # considered complete, including later phases in a corrupt prefix.
        progress[self.phases[0]["id"]]["pending_tutor_reply"]=True
        r=report(self.s.diagnostics,"p",self.phases,progress)
        self.assertFalse(any(p["complete"] for p in r["phases"]))
        self.assertIsNone(r["next_check"])


if __name__=="__main__":
    unittest.main()
