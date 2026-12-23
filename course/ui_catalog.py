"""Shared public read model for native and LAN clients; no scoring keys."""
if __package__:
    from .course_session import CourseSession
    from .a0_assessment import public_summary as public_a0_assessment
    from .a0_remediation import recommendations as a0_remediation
    from .lesson_planner import LessonPlan,select_guided_phase,route_registry
    from .guided_adaptation import learning_summary
    from .guided_alignment import load_alignment,exposure_snapshot
    from .guided_vocabulary import load_vocabulary,vocabulary_snapshot
    from .guided_lexical_packs import load_all_packs,GuidedLexicalPacks,library_groups,LIBRARY_ID,LIBRARY_TITLE
    from .voice_practice import FORMATIVE_CAPABILITIES
    from .free_talk import available
    from .ui_profiles import DEFAULT_PROFILE,list_profiles,mutate,active_profile
    from .session_lock import session_lock
else:
    from course_session import CourseSession
    from a0_assessment import public_summary as public_a0_assessment
    from a0_remediation import recommendations as a0_remediation
    from lesson_planner import LessonPlan,select_guided_phase,route_registry
    from guided_adaptation import learning_summary
    from guided_alignment import load_alignment,exposure_snapshot
    from guided_vocabulary import load_vocabulary,vocabulary_snapshot
    from guided_lexical_packs import load_all_packs,GuidedLexicalPacks,library_groups,LIBRARY_ID,LIBRARY_TITLE
    from voice_practice import FORMATIVE_CAPABILITIES
    from free_talk import available
    from ui_profiles import DEFAULT_PROFILE,list_profiles,mutate,active_profile
    from session_lock import session_lock

DB_NAME="course-llm-pedagogy-45.sqlite"  # Isolated comparison branch.

def open_session(db,root,*,audio=None):
    caps=("written_response","a0_spoken_content",*FORMATIVE_CAPABILITIES)
    if audio is not None:
        caps=(*caps,"playback_log","action_response")
    return CourseSession(db,root,allow_draft=True,capabilities=caps,
                         audio=audio,formative_voice=True)

def change_profile(db,root,action,*,profile_id=None,name=None,level=None,fact_id=None,text=None,share_cloud=None,audio=None):
    with session_lock(db):
        session=open_session(db,root,audio=audio)
        if action=="set_level" and level is None:
            raise ValueError("Выбери учебный уровень.")
        if level is not None or action=="create":
            authored_levels(session.practice.course,level if level is not None else "A0")
        mutate(session,action,profile_id=profile_id,name=name,level=level,fact_id=fact_id,text=text,share_cloud=share_cloud)
        # Reuse the validated course within this request, under the same lock.
        return dashboard_for_session(session,level=level if action=="logout" else None)

def skip_pending_a0_check(db,root,*,expected,token):
    """Explicit local skip; no provider consent, microphone or WAV required."""
    if not isinstance(expected,str) or not expected:
        raise ValueError("Выбери профиль.")
    with session_lock(db):
        # Closing an exposure must not depend even on loading a reviewed
        # audio index or compiling the public dashboard.
        session=open_session(db,root)
        profile=active_profile(session,expected)
        session.skip_pending_mobile_a0_check(profile,token)
        return {"ok":True}


def authored_levels(course,level):
    registry=route_registry(course)
    levels=[name for name,phases in course.trajectory.items()
            if phases and (name,phases[0]["id"]) in registry]
    if level not in levels:
        raise ValueError("Для выбранного уровня пока нет учебного маршрута.")
    return levels,registry

def _collect_words(session,profile,level,registry,alignment,vocabulary,packs,words,materials,*,contextual_only=False):
    """Vocabulary remains profile-wide when the selected route changes."""
    course=session.practice.course
    if profile is None or not any(key[0]==level and (entry["route_id"] in alignment or entry["route_id"] in vocabulary or entry["route_id"] in packs)
                                  for key,entry in registry.items()):
        return
    for entry in course.trajectory[level]:
        pid=entry["id"]
        if (level,pid) not in registry:
            break
        planner=session.guided_planner(profile,level=level,phase=pid)
        observations,cardinal=planner.vocabulary_observations()
        for row in (exposure_snapshot(planner.plan,observations,alignment)+
                    vocabulary_snapshot(planner.plan,observations,vocabulary)+([] if contextual_only else cardinal)+
                    GuidedLexicalPacks(planner,packs).exposures()):
            target=row["target"]
            material=course.targets[target]["material_id"]
            if material not in materials:
                # Verify each immutable compiled unit once per dashboard read,
                # not once for every exposed sense of the same unit.
                materials[material]={s["id"]:s for s in course.package.material(material)["senses"]}
            sense=materials[material][target]
            existing=words.get(target)
            if existing is None or existing["introduced_at"]<row["last_exposure_at"]:
                words[target]={"id":target,"expression":sense["expression"],
                    "translation":sense.get("meaning_ru",""),"status":"introduced",
                    "introduced_at":row["last_exposure_at"],
                    "learning_target":sense.get("learning_target","productive_target")}
                if contextual_only:
                    words[target]["route_id"]=planner.plan.route_id
        if planner.pending_reply() or planner.next()["action"]!="guided_route_complete":
            break

def _vocabulary_inputs(course):
    alignment=load_alignment(course)
    vocabulary={**load_vocabulary(course),**load_vocabulary(course,level="A2"),**load_vocabulary(course,level="B1"),**load_vocabulary(course,level="B2"),**load_vocabulary(course,level="C1")}
    packs={**load_all_packs(course,level="A0"),**load_all_packs(course),**load_all_packs(course,level="A2"),**load_all_packs(course,level="B1"),**load_all_packs(course,level="B2"),**load_all_packs(course,level="C1")}
    return alignment,vocabulary,packs

def _profile_words(session,profile,levels,registry,alignment,vocabulary,packs,*,contextual_only=False):
    words={}; materials={}
    for authored_level in levels:
        _collect_words(session,profile,authored_level,registry,alignment,vocabulary,packs,words,materials,contextual_only=contextual_only)
    return words

def vocabulary_for_session(session,profile,*,contextual_only=False):
    course=session.practice.course
    levels,registry=authored_levels(course,"A0")
    words=_profile_words(session,profile,levels,registry,*_vocabulary_inputs(course),contextual_only=contextual_only)
    return sorted(words.values(),key=lambda x:x["expression"].casefold())

def public_dashboard(db,root,*,level=None,audio=None):
    return dashboard_for_session(open_session(db,root,audio=audio),level=level)

def dashboard_for_session(session,*,level=None):
    profile,profiles=list_profiles(session)
    if level is None:
        level=next((p["study_level"] for p in profiles if p["id"]==profile),"A0")
    course=session.practice.course
    levels,registry=authored_levels(course,level)
    phase=select_guided_phase(session.practice,profile,level) if profile is not None else course.trajectory[level][0]["id"]
    phases=[]; active=None
    a0_progress={}; a0_plans={}
    learning=learning_summary(set(),{},session.practice._now())
    totals={"lessons":0,"completed_lessons":0,"steps":0,"completed_steps":0,"reduced_steps":0}
    unlocked=profile is not None
    alignment,vocabulary,packs=_vocabulary_inputs(course)
    for entry in course.trajectory[level]:
        pid=entry["id"]
        if (level,pid) not in registry:
            break
        plan=LessonPlan(course,level,pid)
        if level=="A0":
            a0_plans[pid]=plan
        done=set(); next_id=None; pending=False
        if unlocked:
            planner=session.guided_planner(profile,level=level,phase=pid)
            done=planner.completed()
            progress=planner.progress_snapshot()
            pending=progress["pending_tutor_reply"]
            if level=="A0":
                a0_progress[pid]=progress
            totals["reduced_steps"]+=progress["adaptively_reduced_steps"]
            action=planner.next()
            if pending:
                next_id=plan.steps[progress["pending_tutor_reply_step_id"]][0]["id"]
            elif action["action"]=="guided_step":
                next_id=action["lesson"]["id"]
            if pid==phase:
                learning=planner.adaptation.learning_snapshot()
                topics,_=available(planner)
                active={"topics":[{"id":t.id,"title":t.title} for t in topics]}
                if level in ("A0","A1","A2","B1","B2","C1") and library_groups(planner,packs):
                    active["topics"].append({"id":level.lower()+"_lexical_library","title":LIBRARY_TITLE})
        lessons=[]
        for lesson in plan.lessons:
            ids={s["id"] for s in lesson["steps"]}
            completed=len(ids&done)
            status=("current" if unlocked and lesson["id"]==next_id else
                    "complete" if completed==len(ids) else "locked")
            row={"id":lesson["id"],"title":lesson["title"],"goal":lesson["goal"],
                 "steps":len(ids),"completed_steps":completed,"status":status}
            lessons.append(row)
            totals["lessons"]+=1;totals["steps"]+=len(ids);totals["completed_steps"]+=completed
            totals["completed_lessons"]+=int(status=="complete")
            if status=="current" and active is not None and pid==phase:
                active["lesson"]=row
        phases.append({"id":pid,"title":entry["title"],"lessons":lessons})
        if len(done)!=len(plan.steps) or pending:unlocked=False
    words=_profile_words(session,profile,levels,registry,alignment,vocabulary,packs)
    if __package__:
        from .guided_lexical_catchup import lexical_coverage
        from .guided_contextual_recall import recall_snapshot
    else:
        from guided_lexical_catchup import lexical_coverage
        from guided_contextual_recall import recall_snapshot
    recalls=recall_snapshot(session.practice,profile) if profile is not None else []
    coverage=lexical_coverage(course,words,recalls=recalls,packs=packs)
    if __package__:
        from .profile_memory import list_facts
    else:
        from profile_memory import list_facts
    assessment=None
    if level=="A0" and profile is not None:
        private=session.a0_assessment(profile,phase_progress=a0_progress)
        assessment=public_a0_assessment(private)
        if private["mobile_executor"]["status"]=="ready":
            assessment["mobile_executor"]["ready_token"]=session.mobile_a0_ready_token(profile,private["mobile_executor"])
        if any(p["id"]==profile and p["study_level"]=="A0" for p in profiles):
            assessment["remediation"]=a0_remediation(course,private,plans=a0_plans)
    pending_token=session.pending_mobile_a0_close_token(profile) if profile is not None else None
    return {"memory":list_facts(session,profile),"version":course.version,"level":level,"available_levels":levels,"profile":profile,"profiles":profiles,
            "phase":phase,"totals":totals,"phases":phases,"current":active or {},
            "vocabulary":sorted(words.values(),key=lambda x:x["expression"].casefold()),
            "lexical_coverage":coverage,"learning":learning,
            "mastery_status":"not_validated",
            "pending_a0_check":pending_token is not None,"pending_a0_check_token":pending_token,
            "diagnostic_pairs":sum(len(entry["outcomes"]) for entry in course.trajectory[level]),
            "a0_assessment":assessment}


def completed_replay_lesson(session,level,phase,lesson_id):
    """Replay only a completed authored lesson of the active level/profile."""
    if not isinstance(phase,str) or not isinstance(lesson_id,str):
        raise ValueError("Выбери завершённый урок.")
    dashboard=dashboard_for_session(session,level=level)
    lesson=next((lesson for row in dashboard["phases"] if row["id"]==phase
                 for lesson in row["lessons"] if lesson["id"]==lesson_id),None)
    if (not any(p["id"]==dashboard["profile"] and p["study_level"]==level for p in dashboard["profiles"])
            or lesson is None or lesson["status"]!="complete"):
        raise ValueError("Повторить можно только завершённый урок.")
    if level=="A0" and dashboard["a0_assessment"]["blocked_by_active_attempt"]:
        raise ValueError("Сначала заверши активную независимую проверку или практику.")
    return lesson


def completed_remediation_lesson(session,profile,level,phase,lesson_id):
    """Revalidate the recommendation for the current profile, under worker lock.

    The client can select only an ordinary completed lesson currently
    recommended for a real gap. Do not accept outcome/task IDs or answer keys.
    """
    if level!="A0" or not all(isinstance(v,str) and v for v in (profile,phase,lesson_id)):
        raise ValueError("Выбери рекомендованный урок A0.")
    active,profiles=list_profiles(session)
    if active!=profile or not any(p["id"]==profile and p["study_level"]=="A0" for p in profiles):
        raise ValueError("Профиль или уровень изменился. Обнови прогресс.")
    private=session.a0_assessment(profile)
    options=a0_remediation(session.practice.course,private)
    if options["status"]=="blocked":
        raise ValueError("Сначала заверши активную независимую проверку или практику.")
    match=next((lesson for lesson in options["lessons"]
                if (lesson["phase_id"],lesson["lesson_id"])==(phase,lesson_id)),None)
    if match is None:
        raise ValueError("Рекомендация изменилась. Обнови прогресс.")
    return match
