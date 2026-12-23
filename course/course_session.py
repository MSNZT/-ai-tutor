"""One local course-session boundary for new V2 learner databases.

No app imports. All new practice, diagnostic and exam presentations use the
same SQLite file and serialized write transactions. Existing separate databases
are not silently copied or merged. Legacy APIs remain available independently.
"""
from pathlib import Path
from hashlib import sha256
import json
if __package__:
    from .learning import PracticeCourse
    from .multimodal_practice import MultimodalPracticeStore
    from .unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore
    from .unified_exam import UnifiedExamStore
    from .learner_model import LearnerModel
    from .grammar_diagnostics import profile_ok
else:
    from learning import PracticeCourse
    from multimodal_practice import MultimodalPracticeStore
    from unified_diagnostics import UnifiedDiagnostic,UnifiedExposureStore
    from unified_exam import UnifiedExamStore
    from learner_model import LearnerModel
    from grammar_diagnostics import profile_ok

class CourseSession:
    def __init__(self,path,root=None,*,allow_draft=False,capabilities=(),audio=None,synthesized_audio=None,clock=None,retain_responses=False,formative_voice=False,capture_limit_seconds=None):
        self.catalog=UnifiedDiagnostic(root,allow_draft=allow_draft)
        self.practice=MultimodalPracticeStore(path,PracticeCourse(self.catalog.package),
                                    clock=clock,retain_responses=retain_responses,
                                    capabilities=capabilities,audio=audio,synthesized_audio=synthesized_audio,formative_voice=formative_voice,
                                    capture_limit_seconds=capture_limit_seconds)
        self.diagnostics=UnifiedExposureStore(path,self.catalog,clock=clock,
                                              capabilities=capabilities,audio=audio)
        self.exams=UnifiedExamStore(self.diagnostics)
        self.model=LearnerModel(self.practice,self.diagnostics)
    def guided_planner(self,profile,level="A0",phase="a0.phase.01"):
        if __package__:
            from .lesson_planner import LessonPlanner
        else:
            from lesson_planner import LessonPlanner
        return LessonPlanner(self.practice,profile,level=level,phase=phase)
    def next_action(self,profile,level,domain=None,**session_options):
        return self.model.next_action(profile,level,domain,**session_options)
    def _pending_mobile_a0_attempt(self,profile):
        """A resumable standalone A0 check belongs to a profile, not a UI level.

        Do not lock training because of legacy exam forms or diagnostics
        that this client cannot resume. No audio capability is needed to
        identify an exposed task; a broken adapter must not bypass the guard.
        """
        if __package__:
            from .a0_assessment import MOBILE_MODALITIES,PRACTICE_ONLY
        else:
            from a0_assessment import MOBILE_MODALITIES,PRACTICE_ONLY
        profile_ok(profile)
        return next((row for row in self.diagnostics.observation_snapshot(profile)
                     if row["completed_at"] is None and row["form_attempt_id"] is None
                     and row["outcome"].startswith("en.a0.") and row["outcome"] not in PRACTICE_ONLY
                     and self.catalog.public_task(row["task"])["modality"] in MOBILE_MODALITIES),None)
    def pending_mobile_a0_check(self,profile):
        return self._pending_mobile_a0_attempt(profile) is not None
    @staticmethod
    def _a0_close_token(attempt_id):
        # Opaque freshness token, not a task ID and not authorization.
        return sha256(("a0-skip:"+attempt_id).encode("utf-8")).hexdigest()
    def pending_mobile_a0_close_token(self,profile):
        attempt=self._pending_mobile_a0_attempt(profile)
        return self._a0_close_token(attempt["id"]) if attempt is not None else None
    def skip_pending_mobile_a0_check(self,profile,expected_token):
        """Close ONLY the exposed standalone item, without a model or audio.

        The trusted UI caller holds the session lock and checks active profile.
        A stale request cannot consume a new item. Skipping remains ungraded
        and never restores the already spent exposure.
        """
        attempt=self._pending_mobile_a0_attempt(profile)
        if (attempt is None or not isinstance(expected_token,str)
                or expected_token!=self._a0_close_token(attempt["id"])):
            raise ValueError("Открытая проверка изменилась. Обнови прогресс.")
        self.diagnostics.skip_standalone(profile,attempt["id"],assisted=True)
    def require_mobile_a0_check_closed(self,profile):
        """Caller holds the session lock when starting or mutating training."""
        if self.pending_mobile_a0_check(profile):
            raise ValueError("Сначала вернись к независимой проверке A0 и заверши или пропусти её.")
    def mobile_a0_ready_token(self,profile,mobile):
        """Opaque selection freshness, not authorization or an answer key."""
        if mobile["status"]!="ready":
            return None
        task=self.mobile_a0_task_id(profile,mobile)
        parts=("a0-ready-v1",profile,self.catalog.manifest_hash,
               self.catalog.recovery_bank_sha256,self.catalog.nontext_recovery_bank_sha256,
               mobile["stage"],task)
        return sha256(json.dumps(parts,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()
    def validate_mobile_a0_start(self,profile,*,expected_modality=None,resume_token=None,
                                 ready_token=None,require_ready_token=False):
        """Revalidate the exact UI selection; stale Start/Resume spends nothing."""
        mobile=self.a0_assessment(profile)["mobile_executor"]
        if mobile["status"] not in ("ready","resume"):
            raise ValueError("Нет доступной независимой проверки A0. Обнови прогресс.")
        if expected_modality is not None and mobile["modality"]!=expected_modality:
            raise ValueError("Тип проверки изменился. Обнови прогресс.")
        if mobile["status"]=="resume":
            # Use the exact attempt chosen by the executable read model.
            # The opaque token is identical to the UI's explicit-close token.
            if (ready_token is not None or not isinstance(resume_token,str)
                    or resume_token!=self._a0_close_token(mobile["attempt_id"])):
                raise ValueError("Открытая проверка изменилась. Обнови прогресс.")
        elif resume_token is not None:
            raise ValueError("Открытая проверка изменилась. Обнови прогресс.")
        elif (require_ready_token or ready_token is not None) and (
                not isinstance(ready_token,str) or ready_token!=self.mobile_a0_ready_token(profile,mobile)):
            raise ValueError("Следующая проверка изменилась. Обнови прогресс.")
        return mobile
    def mobile_a0_task_id(self,profile,mobile):
        """Resolve the actual server-selected task, never trust a client task ID."""
        if mobile["status"]=="resume":
            attempt=self._pending_mobile_a0_attempt(profile)
            if attempt is not None and attempt["id"]==mobile["attempt_id"]:
                return attempt["task"]
        elif mobile["status"]=="ready":
            return mobile.get("task_id") or self.catalog.task_id(mobile["outcome_id"],mobile["stage"])
        raise ValueError("Нет доступной независимой проверки A0. Обнови прогресс.")
    def a0_assessment(self,profile,*,phase_progress=None,active_practice=None):
        """Readiness for independent A0 checks, not a promotion decision."""
        if __package__:
            from .a0_assessment import report,phase_complete
        else:
            from a0_assessment import report,phase_complete
        profile_ok(profile)
        phases=self.practice.course.trajectory["A0"]
        if phase_progress is None:
            phase_progress={}
            for phase in phases:
                pid=phase["id"]
                progress=self.guided_planner(profile,"A0",pid).progress_snapshot()
                phase_progress[pid]=progress
                if not phase_complete(progress):
                    break
        if active_practice is None:
            history=self.practice.observation_snapshot(profile)
            active_practice=any(r["completed_at"] is None for group in history["attempts"].values() for r in group)
        return report(self.diagnostics,profile,phases,phase_progress,active_practice=active_practice)
    def present_next_a0_check(self,profile,outcome,stage):
        """Explicit trusted caller only; reject a stale recommendation.

        The owning store still reserves atomically and enforces fresh
        exposure, delay, evidence capability and competing attempts.
        Resume already exposed items through that store, never as new ones.
        """
        suggestion=self.a0_assessment(profile)["next_check"]
        if not suggestion or (suggestion["outcome_id"],suggestion["stage"])!=(outcome,stage):
            raise ValueError("A0 assessment recommendation changed or is unavailable")
        if "task_id" in suggestion:
            return self.diagnostics.present_a0_candidate(profile,outcome,stage,expected_task=suggestion["task_id"])
        return self.diagnostics.present(profile,outcome,stage)
    def begin_mobile_a0_check(self,profile,*,expected_modality=None,expected_task_id=None):
        """Recompute executable selection under the worker's session lock."""
        mobile=self.a0_assessment(profile)["mobile_executor"]
        if expected_modality is not None and mobile.get("modality")!=expected_modality:
            return None
        if expected_task_id is not None:
            if mobile["status"] not in ("ready","resume") or self.mobile_a0_task_id(profile,mobile)!=expected_task_id:
                return None
        if mobile["status"]=="resume":
            return self.diagnostics.resume_standalone(profile,mobile["attempt_id"])
        if mobile["status"]=="ready":
            if "task_id" in mobile:
                return self.diagnostics.present_a0_candidate(profile,mobile["outcome_id"],mobile["stage"],expected_task=mobile["task_id"])
            return self.diagnostics.present(profile,mobile["outcome_id"],mobile["stage"])
        return None
    def snapshot(self,profile):
        result=self.model.snapshot(profile)
        # Report precise exposure across the completed prefix, not merely
        # the current phase. Keep it separate from independent evidence.
        result["guided"]={}
        a0_progress={}
        result["guided_lexical_exposure"]=[]
        result["guided_lexical_packs"]=[]
        result["guided_skill_observations"]=[]
        result["guided_conversation_observations"]=[]
        result["guided_bank_reviews"]=[]
        result["guided_transfer"]=[]
        result["guided_adaptive_reviews"]=[]
        result["guided_difficulties"]=[]
        result["guided_form_errors"]=[]
        result["guided_reduced_steps"]=[]
        packs=None
        if (self.practice.course.package.root/"authoring"/"lessons"/"index.json").is_file():
            if __package__:
                from .lesson_planner import route_registry
                from .guided_alignment import load_alignment,exposure_snapshot
                from .guided_vocabulary import load_vocabulary,vocabulary_snapshot
                from .guided_lexical_packs import load_all_packs,GuidedLexicalPacks
                from .guided_recipe_skills import cardinal_exposure_snapshot
            else:
                from lesson_planner import route_registry
                from guided_alignment import load_alignment,exposure_snapshot
                from guided_vocabulary import load_vocabulary,vocabulary_snapshot
                from guided_lexical_packs import load_all_packs,GuidedLexicalPacks
                from guided_recipe_skills import cardinal_exposure_snapshot
            registry=route_registry(self.practice.course)
            alignment=load_alignment(self.practice.course)
            vocabulary={rid:links for level in ("A1","A2","B1","B2","C1")
                        for rid,links in load_vocabulary(self.practice.course,level=level).items()}
            packs={rid:items for level in ("A0","A1","A2","B1","B2","C1")
                   for rid,items in load_all_packs(self.practice.course,level=level).items()}
            for level,phases in self.practice.course.trajectory.items():
                for phase in phases:
                    pid=phase["id"]
                    if (level,pid) not in registry:
                        break
                    planner=self.guided_planner(profile,level,pid)
                    progress,observations,skills,components=planner.history_snapshot()
                    result["guided"][level]=progress
                    if level=="A0":
                        a0_progress[pid]=progress
                    result["guided_skill_observations"].extend(skills)
                    result["guided_conversation_observations"].extend(components)
                    result["guided_bank_reviews"].extend(planner.review.snapshot())
                    if level in ("A1","A2","B1","B2","C1"):
                        if __package__:
                            from .guided_transfer import GuidedTransfer
                        else:
                            from guided_transfer import GuidedTransfer
                        result["guided_transfer"].extend(GuidedTransfer(planner).snapshot())
                    result["guided_adaptive_reviews"].extend(planner.adaptation.snapshot())
                    result["guided_difficulties"].extend(planner.adaptation.difficulty_snapshot())
                    result["guided_form_errors"].extend(planner.adaptation.form_error_snapshot())
                    result["guided_reduced_steps"].extend(planner.reduction.snapshot())
                    lexical=GuidedLexicalPacks(planner,packs)
                    result["guided_lexical_packs"].extend(lexical.snapshot())
                    result["guided_lexical_exposure"].extend(
                        exposure_snapshot(planner.plan,observations,alignment)+
                        vocabulary_snapshot(planner.plan,observations,vocabulary)+
                        (cardinal_exposure_snapshot(self.practice.course,skills) if level=="A0" else [])+
                        lexical.exposures())
                    if progress["completed_steps"]!=progress["total_steps"] or progress["pending_tutor_reply"]:
                        break
        if __package__:
            from .guided_lexical_catchup import lexical_coverage
        else:
            from guided_lexical_catchup import lexical_coverage
        if __package__:
            from .guided_contextual_recall import recall_snapshot
        else:
            from guided_contextual_recall import recall_snapshot
        result["guided_contextual_recall"]=recall_snapshot(self.practice,profile)
        result["guided_lexical_coverage"]=lexical_coverage(self.practice.course,
            (r["target"] for r in result["guided_lexical_exposure"]),
            recalls=result["guided_contextual_recall"],packs=packs)
        result["a0_assessment"]=self.a0_assessment(profile,phase_progress=a0_progress,
                                                    active_practice=bool(result["active_practice"]))
        return result
    def abandon_practice(self,profile,attempt_id):
        return self.practice.abandon(profile,attempt_id)
    def delete_profile(self,profile,*,remove_ui_profile=False):
        """Delete both routes atomically; does not erase backups or external artifacts."""
        profile_ok(profile)
        with self.diagnostics._transaction() as db:
            db.execute("DELETE FROM diagnostic_playbacks WHERE exposure_id IN (SELECT id FROM exposures WHERE profile=?)",(profile,))
            db.execute("DELETE FROM modality_observations WHERE exposure_id IN (SELECT id FROM exposures WHERE profile=?)",(profile,))
            db.execute("DELETE FROM unified_form_items WHERE form_attempt_id IN (SELECT id FROM unified_forms WHERE profile=?)",(profile,))
            db.execute("DELETE FROM unified_forms WHERE profile=?",(profile,))
            db.execute("DELETE FROM exposures WHERE profile=?",(profile,))
            db.execute("DELETE FROM practice_playbacks WHERE attempt_id IN (SELECT id FROM practice_attempts WHERE profile=?)",(profile,))
            db.execute("DELETE FROM practice_modality_observations WHERE attempt_id IN (SELECT id FROM practice_attempts WHERE profile=?)",(profile,))
            db.execute("DELETE FROM practice_attempts WHERE profile=?",(profile,))
            db.execute("DELETE FROM taught WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_lesson_steps'").fetchone():
                db.execute("DELETE FROM guided_lesson_steps WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_deferred_steps'").fetchone():
                db.execute("DELETE FROM guided_deferred_steps WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_step_observations'").fetchone():
                db.execute("DELETE FROM guided_step_observations WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_flexible_observations'").fetchone():
                db.execute("DELETE FROM guided_flexible_observations WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_skill_observations'").fetchone():
                db.execute("DELETE FROM guided_skill_observations WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_conversation_observations'").fetchone():
                db.execute("DELETE FROM guided_conversation_observations WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_pending_reply'").fetchone():
                db.execute("DELETE FROM guided_pending_reply WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_dialogue_drafts'").fetchone():
                db.execute("DELETE FROM guided_dialogue_drafts WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_provider_resume'").fetchone():
                db.execute("DELETE FROM guided_provider_resume WHERE profile=?",(profile,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='guided_bank_reviews'").fetchone():
                db.execute("DELETE FROM guided_bank_reviews WHERE profile=?",(profile,))

            for table in ("guided_contextual_recall","guided_lexical_catchup_offers","guided_lexical_pack_results","guided_transfer_results","guided_adaptive_reviews","guided_difficulties","guided_requested_reviews","guided_reduced_steps","guided_pedagogy_state","guided_review_assistance","guided_dialogue_learning","guided_acoustic_cues","guided_form_errors"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    db.execute("DELETE FROM "+table+" WHERE profile=?",(profile,))
            for table in ("ui_vocab_reviews","ui_vocab_pending","ui_vocab_deferred","ui_pronunciation_practice","ui_pronunciation_pending","ui_pronunciation_settings","ui_profile_facts"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    db.execute("DELETE FROM "+table+" WHERE profile=?",(profile,))
            if remove_ui_profile:
                db.execute("UPDATE ui_profile_state SET active=NULL WHERE active=?",(profile,))
                db.execute("DELETE FROM ui_profiles WHERE id=?",(profile,))
