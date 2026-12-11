"""One local course-session boundary for new V2 learner databases.

No app imports. All new practice, diagnostic and exam presentations use the
same SQLite file and serialized write transactions. Existing separate databases
are not silently copied or merged. Legacy APIs remain available independently.
"""
from pathlib import Path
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
    def __init__(self,path,root=None,*,allow_draft=False,capabilities=(),audio=None,clock=None,retain_responses=False,formative_voice=False,capture_limit_seconds=None):
        self.catalog=UnifiedDiagnostic(root,allow_draft=allow_draft)
        self.practice=MultimodalPracticeStore(path,PracticeCourse(self.catalog.package),
                                    clock=clock,retain_responses=retain_responses,
                                    capabilities=capabilities,audio=audio,formative_voice=formative_voice,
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
    def snapshot(self,profile):
        result=self.model.snapshot(profile)
        # Report precise exposure across the completed prefix, not merely
        # the current phase. Keep it separate from independent evidence.
        result["guided"]={}
        result["guided_lexical_exposure"]=[]
        if (self.practice.course.package.root/"authoring"/"lessons"/"index.json").is_file():
            if __package__:
                from .lesson_planner import route_registry
                from .guided_alignment import load_alignment,exposure_snapshot
            else:
                from lesson_planner import route_registry
                from guided_alignment import load_alignment,exposure_snapshot
            registry=route_registry(self.practice.course)
            alignment=load_alignment(self.practice.course)
            for level,phases in self.practice.course.trajectory.items():
                for phase in phases:
                    pid=phase["id"]
                    if (level,pid) not in registry:
                        break
                    planner=self.guided_planner(profile,level,pid)
                    progress=planner.progress_snapshot()
                    result["guided"][level]=progress
                    result["guided_lexical_exposure"].extend(
                        exposure_snapshot(planner.plan,planner.observations(),alignment))
                    if progress["completed_steps"]!=progress["total_steps"]:
                        break
        return result
    def abandon_practice(self,profile,attempt_id):
        return self.practice.abandon(profile,attempt_id)
    def delete_profile(self,profile):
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
