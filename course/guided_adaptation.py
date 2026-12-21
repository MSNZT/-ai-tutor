"""Bounded formative recovery from completed, taught guided material.

This is a deterministic scheduler, not FSRS, a placement test or an acoustic
score. The original guided route remains mandatory and ordered. One optional
opening slot is shared with the existing written bank review. No raw answers,
audio, provider calls or independent mastery are recorded by this scheduler.
"""
if __package__:
    from .learning import REVIEW_DAYS, iso, parse
    from .lesson_planner import input_mode
    from .guided_review import RETENTION_LESSON
    from .guided_review_schedule import REASONS, schedule_review
else:
    from learning import REVIEW_DAYS, iso, parse
    from lesson_planner import input_mode
    from guided_review import RETENTION_LESSON
    from guided_review_schedule import REASONS, schedule_review

KINDS=frozenset({"recall","respond","personal","number","read_choice","listen_choice","write","dictation"})
MODES=frozenset({"spoken_production","written_reception","written_production","synthesized_listening"})
SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_difficulties(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, last_at TEXT NOT NULL,
 help_count INTEGER NOT NULL DEFAULT 0 CHECK(help_count>=0),
 verified_mismatch_count INTEGER NOT NULL DEFAULT 0 CHECK(verified_mismatch_count>=0),
 board_mismatch_count INTEGER NOT NULL DEFAULT 0 CHECK(board_mismatch_count>=0),
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_requested_reviews(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, requested_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_adaptive_reviews(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
 route_hash TEXT NOT NULL, skill_id TEXT NOT NULL, mode TEXT NOT NULL,
 source_route TEXT NOT NULL, source_step TEXT NOT NULL, source_hash TEXT NOT NULL,
 exercise_route TEXT NOT NULL, exercise_step TEXT NOT NULL, exercise_hash TEXT NOT NULL,
 reason TEXT NOT NULL,
 presented_at TEXT NOT NULL, completed_at TEXT,
 result TEXT CHECK(result IN ('recalled','recalled_assisted','needs_review','skipped','unavailable')),
 transcript_reviewed INTEGER CHECK(transcript_reviewed IN (0,1)),
 PRIMARY KEY(profile,route_id,lesson_id),
 CHECK((completed_at IS NULL)=(result IS NULL))
);
CREATE TABLE IF NOT EXISTS guided_review_assistance(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
 route_hash TEXT NOT NULL, exercise_hash TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,lesson_id)
);
"""

LEARNING_MODES=(("spoken_production","Речь"),("synthesized_listening","Аудирование"),
                ("written_reception","Чтение"),("written_production","Письмо"))

def learning_summary(exposed,states,now):
    """Count skill/modality pairs, not steps or distinct mastered words."""
    modes=[]
    for mode,title in LEARNING_MODES:
        counts={"verified":0,"unverified":0,"needs_review":0,"recovery_due":0}
        for (_,observed_mode),state in states.items():
            if observed_mode!=mode:
                continue
            if state["reason"]!="scheduled":
                counts["needs_review"]+=1
                counts["recovery_due"]+=int(bool(state["candidates"]) and state["when"]<=now)
            elif state["verified"]:
                counts["verified"]+=1
            else:
                counts["unverified"]+=1
        modes.append({"id":mode,"title":title,**counts})
    return {"introduced_skills":len(exposed),"modes":modes,"mastery_status":"not_validated"}

class GuidedAdaptation:
    def __init__(self,planner):
        self.planner=planner
        self.store=planner.store
        self.contract=self.store.course.guided_skills

    @staticmethod
    def _supported(step,binding):
        return bool(binding and binding.evidence=="application" and
                    binding.mode in MODES and step["kind"] in KINDS)

    def note(self,step_id,reason,*,confirmed=False,response=None,transcript_reviewed=None):
        """Only explicit help or real confirmed mismatches, never silence/ASR uncertainty.

        The response is used only to validate the signal; it is not stored.
        Help is a request for support, not a proven incorrect answer.
        """
        if reason not in ("help_requested","verified_mismatch","board_mismatch"):
            raise ValueError("Unknown difficulty signal")
        if confirmed is not True:
            return False
        with self.store._transaction() as db:
            step=self.planner._pending_step(db,step_id)
            binding=self.planner.skill_bindings.get(step_id)
            if not self._supported(step,binding):
                return False
            if reason!="help_requested":
                if (not isinstance(response,str) or not response.strip() or len(response)>1000
                        or self.planner.plan.matches(step,response)):
                    return False
                if reason=="verified_mismatch":
                    if input_mode(step)!="speech" or transcript_reviewed is not True:
                        return False
                elif input_mode(step)!="written" or step.get("options") and response not in step["options"]:
                    return False
            key=(self.planner.profile,self.planner.plan.route_id,step_id)
            row=db.execute("SELECT binding_hash FROM guided_difficulties WHERE profile=? AND route_id=? AND step_id=?",key).fetchone()
            if row and row["binding_hash"]!=binding.fingerprint:
                raise ValueError("Difficulty binding changed; explicit migration required")
            counts=(int(reason=="help_requested"),int(reason=="verified_mismatch"),int(reason=="board_mismatch"))
            db.execute("INSERT INTO guided_difficulties VALUES (?,?,?,?,?,?,?,?) "
                       "ON CONFLICT(profile,route_id,step_id) DO UPDATE SET last_at=excluded.last_at,"
                       "help_count=help_count+excluded.help_count,"
                       "verified_mismatch_count=verified_mismatch_count+excluded.verified_mismatch_count,"
                       "board_mismatch_count=board_mismatch_count+excluded.board_mismatch_count",
                       (*key,binding.fingerprint,iso(self.store._now()),*counts))
            return True

    @staticmethod
    def request_skills(binding):
        # Unlike a graded answer, a voluntary request can concern any
        # taught variant of an activity. The scheduler still requires a
        # real application and a suitable, unambiguous review candidate.
        # Phonetic rehearsal is not a text-based pronunciation diagnosis.
        if not binding or binding.mode not in MODES or not binding.variants:
            return set()
        return set().union(*binding.variants.values())

    def request_review(self,current_step,route_id,step_id,*,confirmed=False):
        """Remember a voluntary request, not an error or completion.

        The requested step must be the one actually being presented or a
        previously observed exercise in the active prerequisite chain.
        No provider-supplied skills, answer, grade or schedule are accepted.
        """
        p=self.planner
        if confirmed is not True or getattr(self.store,"disposable_replay",False):
            return False
        with self.store._transaction() as db:
            if current_step is not None:
                p._pending_step(db,current_step)
            else:
                p._state(db)
            plan=next((plan for plan in self._plans() if plan.route_id==route_id),None)
            if plan is None or step_id not in plan.steps:
                return False
            binding=self.contract.bindings.get(route_id,{}).get(step_id)
            if not self.request_skills(binding):
                return False
            if (route_id,step_id)!=(p.plan.route_id,current_step):
                done=p._completed_for(db,plan)
                if not any(row["step_id"]==step_id for row in p._observations(db,done,plan)):
                    return False
            existing=db.execute("SELECT binding_hash FROM guided_requested_reviews "
                                "WHERE profile=? AND route_id=? AND step_id=?",
                                (p.profile,route_id,step_id)).fetchone()
            if existing and existing["binding_hash"]!=binding.fingerprint:
                raise ValueError("Requested review binding changed; explicit migration required")
            db.execute("INSERT INTO guided_requested_reviews VALUES (?,?,?,?,?) "
                       "ON CONFLICT(profile,route_id,step_id) DO UPDATE SET requested_at=excluded.requested_at",
                       (p.profile,route_id,step_id,binding.fingerprint,iso(self.store._now())))
            return True

    def request_signals(self,db,now):
        """Typed, local, modality-specific requests; no transcript or fact value."""
        signals={}
        for plan in self._plans():
            bindings=self.contract.bindings.get(plan.route_id,{})
            for row in db.execute("SELECT * FROM guided_requested_reviews WHERE profile=? AND route_id=?",
                                  (self.planner.profile,plan.route_id)):
                binding=bindings.get(row["step_id"])
                if row["step_id"] not in plan.steps or not binding or row["binding_hash"]!=binding.fingerprint:
                    raise ValueError("Requested review binding changed; explicit migration required")
                at=parse(row["requested_at"])
                if at<=now:
                    for skill in self.request_skills(binding):
                        key=(skill,binding.mode)
                        signals[key]=max(at,signals.get(key,at))
        return signals

    def _plans(self):
        plans=[]
        plan=self.planner.plan
        while plan is not None:
            plans.append(plan)
            plan=plan.previous
        return list(reversed(plans))

    def _inventory(self,db):
        """Runtime observations only, not the fact that a lesson is listed."""
        observed={}
        exposed=set()
        applications=[]
        difficulties={}
        for plan in self._plans():
            done=self.planner._completed_for(db,plan)
            rows=self.planner._observations(db,done,plan)
            skills=self.planner._skill_observations(db,rows,plan)
            bindings=self.contract.bindings.get(plan.route_id,{})
            for row in db.execute("SELECT * FROM guided_difficulties WHERE profile=? AND route_id=?",
                                  (self.planner.profile,plan.route_id)):
                binding=bindings.get(row["step_id"])
                if binding is None or row["binding_hash"]!=binding.fingerprint:
                    raise ValueError("Difficulty binding changed; explicit migration required")
                difficulties[(plan.route_id,row["step_id"])]=dict(row)
            by_step={}
            for skill in skills:
                by_step.setdefault(skill["step_id"],set()).add(skill["skill_id"])
                if skill["evidence"]=="exposure":
                    exposed.add(skill["skill_id"])
            for index,row in enumerate(rows):
                sid=row["step_id"]
                step=plan.steps[sid][1]
                binding=bindings.get(sid)
                if not self._supported(step,binding) or not by_step.get(sid):
                    continue
                key=(plan.route_id,sid)
                record={"key":key,"plan":plan,"step":step,"binding":binding,
                        "observation":row,"skills":by_step[sid],"order":len(applications),
                        "difficulty":difficulties.get(key)}
                observed[key]=record
                applications.append(record)
        return observed,exposed,applications

    def _usable(self,record,exposed):
        step,binding=record["step"],record["binding"]
        mode=input_mode(step)
        required=set(binding.context).union(*binding.variants.values())
        required.update(prior for sid in tuple(required) for prior in self.contract.skills[sid].requires)
        capability="speech_recording" if mode=="speech" else "written_response"
        return capability in getattr(self.store,"capabilities",()) and required<=exposed

    @staticmethod
    def _reason(record):
        d=record["difficulty"] or {}
        if d.get("verified_mismatch_count"):
            return "verified_mismatch"
        if d.get("board_mismatch_count"):
            return "board_mismatch"
        if record["observation"]["source"]!=input_mode(record["step"]):
            return "written_rehearsal"
        if d.get("help_count"):
            return "help_requested"
        if record["observation"]["assisted"]:
            return "assisted_application"
        return "scheduled"

    def _history(self,db):
        history={}
        for row in db.execute("SELECT skill_id,mode,exercise_step,presented_at,completed_at,result,transcript_reviewed FROM guided_adaptive_reviews "
                              "WHERE profile=? ORDER BY presented_at,rowid",(self.planner.profile,)):
            if row["skill_id"] not in self.contract.skills or row["mode"] not in MODES:
                raise ValueError("Unknown adaptive history skill or mode")
            history.setdefault((row["skill_id"],row["mode"]),[]).append(dict(row))
        # A written bank response can influence only the same written
        # modality. It cannot settle an oral or listening gap.
        for row in db.execute("SELECT task_id,binding_hash,presented_at,completed_at,result FROM guided_bank_reviews "
                              "WHERE profile=? ORDER BY presented_at,rowid",(self.planner.profile,)):
            card=self.contract.reviews.get(row["task_id"])
            if card is None or card.fingerprint!=row["binding_hash"]:
                raise ValueError("Guided review history requires explicit migration")
            mode="written_reception" if card.options else "written_production"
            history.setdefault((card.target,mode),[]).append(dict(row))
        for rows in history.values():
            rows.sort(key=lambda r:parse(r["completed_at"] or r["presented_at"]))
        return history

    def _review_states(self,db,now):
        observed,exposed,applications=self._inventory(db)
        candidates={}
        latest={}
        application_history={}
        for record in applications:
            binding=record["binding"]
            at=parse(record["observation"]["observed_at"])
            if at>now:
                continue
            for skill in record["skills"]:
                key=(skill,binding.mode)
                application_history.setdefault(key,[]).append(record)
                previous=latest.get(key)
                if previous is None or (at,record["order"])>(parse(previous["observation"]["observed_at"]),previous["order"]):
                    latest[key]=record
            if self._usable(record,exposed):
                # Any accepted answer to this review must exercise the
                # chosen skill; never treat an optional variant as evidence.
                common=set.intersection(*(set(v) for v in binding.variants.values()))
                for skill in common:
                    candidates.setdefault((skill,binding.mode),[]).append(record)
        history=self._history(db)
        requested=self.request_signals(db,now)
        states={}
        for key,source in latest.items():
            records=sorted(application_history[key],key=lambda r:(parse(r["observation"]["observed_at"]),r["order"]))
            events=[]
            for record in records:
                row=record["observation"]
                signal=self._reason(record)
                verified=(signal=="scheduled" and
                          (key[1]!="spoken_production" or row.get("transcript_reviewed")==1))
                events.append((parse(row["observed_at"]),"application",signal,verified))
            first_at=events[0][0]
            if key in requested:
                # A request about a freshly introduced construction only
                # becomes schedulable after an actual application exists.
                # Later independent evidence can resolve the gap normally.
                events.append((max(first_at,requested[key]),"request","help_requested",False))
            attempts=[r for r in history.get(key,[]) if first_at<=parse(r["completed_at"] or r["presented_at"])<=now]
            for row in attempts:
                result=row["result"]
                verified=(result=="recalled" and
                          (key[1]!="spoken_production" or row.get("transcript_reviewed")==1))
                if result=="needs_review":
                    signal="verified_mismatch" if key[1]=="spoken_production" else "board_mismatch"
                elif result=="recalled_assisted":
                    signal="assisted_application"
                else:
                    signal="scheduled"
                events.append((parse(row["completed_at"] or row["presented_at"]),"review",signal,verified))
            reason,when=schedule_review(events,REVIEW_DAYS)
            states[key]={"source":source,"candidates":candidates.get(key,[]),
                         "attempts":attempts,"reason":reason,"when":when,
                         "verified":any(event[3] for event in events)}
        return exposed,states

    def learning_snapshot(self):
        """Formative evidence only; never infer CEFR or acoustic mastery."""
        with self.store._connection() as db:
            db.execute("BEGIN")
            now=self.store._now()
            exposed,states=self._review_states(db,now)
            return learning_summary(exposed,states,now)

    def _select(self,db,now,urgent_only):
        _,states=self._review_states(db,now)
        due=[]
        for key,state in states.items():
            source=state["source"]
            reason,when=state["reason"],state["when"]
            attempts=state["attempts"]
            if not state["candidates"]:
                continue
            if urgent_only and reason=="scheduled":
                continue
            if when>now:
                continue
            # Prefer a different already practiced context; otherwise revisit
            # the same exact task. Stable tie-breaks allow reproducible tests.
            def context(r):
                step=r["step"]
                return (step["kind"],step["instruction"],step.get("cue",""),step.get("stimulus",""))
            used=state["candidates"]
            if attempts:
                last_exercise=attempts[-1].get("exercise_step")
            else:
                last_exercise=None
            chosen=min(used,key=lambda r:(context(r)==context(source),
                                           r["step"]["id"]==last_exercise,-r["order"]))
            due.append((REASONS.index(reason),when,key,source,chosen,reason))
        return min(due,key=lambda x:x[:3]) if due else None

    def _row(self,db,lesson):
        row=db.execute("SELECT * FROM guided_adaptive_reviews WHERE profile=? AND route_id=? AND lesson_id=?",
                       (self.planner.profile,self.planner.plan.route_id,lesson)).fetchone()
        return dict(row) if row else None

    def occupied(self,db,lesson):
        return self._row(db,lesson) is not None

    def _validate_row(self,db,row):
        plan=self.planner.plan
        valid={self.planner.review._lesson_hash(row["lesson_id"])}
        if row["lesson_id"].startswith(RETENTION_LESSON):
            valid.add(plan.base_digest)
        if row["route_hash"] not in valid or row["reason"] not in REASONS:
            raise ValueError("Adaptive review opening changed; explicit migration required")
        records,exposed,_=self._inventory(db)
        source=records.get((row["source_route"],row["source_step"]))
        exercise=records.get((row["exercise_route"],row["exercise_step"]))
        if (source is None or exercise is None or source["binding"].fingerprint!=row["source_hash"]
                or exercise["binding"].fingerprint!=row["exercise_hash"]
                or source["binding"].mode!=row["mode"] or exercise["binding"].mode!=row["mode"]
                or row["skill_id"] not in source["skills"]
                or not all(row["skill_id"] in v for v in exercise["binding"].variants.values())
                or not self._usable(exercise,exposed)):
            raise ValueError("Adaptive review binding changed or unavailable")
        return exercise

    @staticmethod
    def _public(row,exercise):
        step=exercise["step"]
        return {"lesson":row["lesson_id"],"task":"adaptive."+row["exercise_route"]+"."+row["exercise_step"],
                "instruction":step["instruction"],"prompt":step.get("stimulus","") or
                    (step["cue"] if step["kind"] in ("personal","respond") else ""),
                "options":list(step.get("options",[])),"input":input_mode(step),
                "has_audio":bool(step.get("cue")) and input_mode(step)=="written",
                "reason":row["reason"]}

    def offer(self,expected_lesson,*,urgent_only=False):
        with self.store._transaction() as db:
            lesson=self.planner.review._opening_lesson(db)
            if lesson is None or ((expected_lesson is None and not lesson.startswith(RETENTION_LESSON))
                                  or (expected_lesson is not None and lesson!=expected_lesson)):
                return None
            if self.planner.review._current(db,lesson):
                return None
            row=self._row(db,lesson)
            if row:
                if row["completed_at"]:
                    return None
                return self._public(row,self._validate_row(db,row))
            now=self.store._now()
            selected=self._select(db,now,urgent_only)
            if selected is None:
                return None
            _,_,(skill,mode),source,exercise,reason=selected
            db.execute("INSERT INTO guided_adaptive_reviews VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)",
                       (self.planner.profile,self.planner.plan.route_id,lesson,self.planner.review._lesson_hash(lesson),
                        skill,mode,*source["key"],source["binding"].fingerprint,
                        *exercise["key"],exercise["binding"].fingerprint,reason,iso(now)))
            row=self._row(db,lesson)
            return self._public(row,exercise)

    def exercise_context(self,card):
        """Internal runtime only: the original route owns matching and content."""
        with self.store._connection() as db:
            db.execute("BEGIN")
            row=self._row(db,card["lesson"])
            if not row or row["completed_at"] or self.planner.review._opening_lesson(db)!=card["lesson"]:
                raise ValueError("Adaptive review is no longer active")
            exercise=self._validate_row(db,row)
            if self._public(row,exercise)!=card:
                raise ValueError("Adaptive review card changed")
            return exercise["plan"],exercise["plan"].steps[exercise["step"]["id"]][0],exercise["step"]

    def exercise(self,card):
        return self.exercise_context(card)[2]

    def mark_assisted(self,card):
        """Commit before replay or explanation; survives closing the application."""
        with self.store._transaction() as db:
            row=self._row(db,card["lesson"])
            if not row or row["completed_at"] or self.planner.review._opening_lesson(db)!=card["lesson"]:
                return False
            if self._public(row,self._validate_row(db,row))!=card:
                return False
            db.execute("INSERT OR IGNORE INTO guided_review_assistance VALUES (?,?,?,?,?)",
                       (self.planner.profile,self.planner.plan.route_id,card["lesson"],
                        row["route_hash"],row["exercise_hash"]))
            return True

    def resolve(self,card,*,answer=None,skip=False,unavailable=False,confirmed=False,
                transcript_reviewed=None,assisted=False):
        if (type(skip) is not bool or type(unavailable) is not bool or type(assisted) is not bool
                or type(confirmed) is not bool or transcript_reviewed is not None and type(transcript_reviewed) is not bool
                or skip and unavailable or (skip or unavailable) and answer is not None):
            raise ValueError("Invalid adaptive review response")
        with self.store._transaction() as db:
            lesson=card["lesson"]
            if self.planner.review._opening_lesson(db)!=lesson:
                return "stale"
            row=self._row(db,lesson)
            if not row or row["completed_at"]:
                return "stale"
            exercise=self._validate_row(db,row)
            if self._public(row,exercise)!=card:
                return "stale"
            step,plan=exercise["step"],exercise["plan"]
            key=(self.planner.profile,self.planner.plan.route_id,lesson)
            support=db.execute("SELECT route_hash,exercise_hash FROM guided_review_assistance "
                               "WHERE profile=? AND route_id=? AND lesson_id=?",key).fetchone()
            if support:
                if (support["route_hash"],support["exercise_hash"])!=(row["route_hash"],row["exercise_hash"]):
                    raise ValueError("Adaptive review assistance contract changed")
                assisted=True
            mode=input_mode(step)
            if mode!="speech" and transcript_reviewed is not None:
                raise ValueError("Transcript review applies only to speech")
            if skip:
                result="skipped"
            elif unavailable:
                result="unavailable"
            else:
                if (not confirmed or not isinstance(answer,str) or not answer.strip() or len(answer)>1000
                        or step.get("options") and answer not in step["options"]):
                    return "invalid_input"
                if plan.matches(step,answer):
                    result="recalled_assisted" if assisted else "recalled"
                else:
                    # An unreviewed ASR mismatch is a technical uncertainty,
                    # not a negative language observation.
                    result="unavailable" if mode=="speech" and transcript_reviewed is not True else "needs_review"
            now=self.store._now()
            if now<parse(row["presented_at"]):
                raise ValueError("Adaptive response predates presentation")
            db.execute("UPDATE guided_adaptive_reviews SET completed_at=?,result=?,transcript_reviewed=? "
                       "WHERE profile=? AND route_id=? AND lesson_id=?",
                       (iso(now),result,None if transcript_reviewed is None else int(transcript_reviewed),
                        self.planner.profile,self.planner.plan.route_id,lesson))
            db.execute("DELETE FROM guided_review_assistance WHERE profile=? AND route_id=? AND lesson_id=?",key)
            return result

    def snapshot(self):
        """No prompts, expected answers, transcripts or inferred mastery."""
        with self.store._connection() as db:
            rows=db.execute("SELECT skill_id,mode,source_step,exercise_step,lesson_id,reason,presented_at,completed_at,result,transcript_reviewed "
                            "FROM guided_adaptive_reviews WHERE profile=? AND route_id=? ORDER BY presented_at,rowid",
                            (self.planner.profile,self.planner.plan.route_id))
            return [dict(row,route_id=self.planner.plan.route_id,independent_mastery=False,acoustic_evidence=False) for row in rows]

    def difficulty_snapshot(self):
        with self.store._connection() as db:
            rows=db.execute("SELECT step_id,last_at,help_count,verified_mismatch_count,board_mismatch_count "
                            "FROM guided_difficulties WHERE profile=? AND route_id=? ORDER BY last_at,step_id",
                            (self.planner.profile,self.planner.plan.route_id))
            return [dict(row,route_id=self.planner.plan.route_id) for row in rows]
