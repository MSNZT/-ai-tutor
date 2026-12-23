"""Conservative shortening of authored redundant warmups, not mastery.

Only the desktop runtime invokes this optional path. Direct assessment and
full-route test runners still see the complete authored sequence. Never infer
ability from a model demonstration, a skipped step or a written rehearsal.
"""
import json
from datetime import timedelta

if __package__:
    from .learning import parse
    from .guided_reduction_policy import load_policy, validate_policy, plan_chain, eligible_target
else:
    from learning import parse
    from guided_reduction_policy import load_policy, validate_policy, plan_chain, eligible_target

SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_reduced_steps(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 route_hash TEXT NOT NULL, binding_hash TEXT NOT NULL,
 reduced_at TEXT NOT NULL, evidence_json TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
"""
MAX_AGE=timedelta(days=7)

class GuidedReduction:
    def __init__(self,planner):
        self.planner=planner
        self.store=planner.store
        # Validate only the active prerequisite chain here; system_audit
        # validates every declared rule against all registered routes.
        plans=plan_chain(planner.plan)
        rules=load_policy(self.store.course.package.root)
        self.policy=validate_policy(
            {key: rule for key, rule in rules.items() if key[0] in plans},
            plans.values(), self.store.course.guided_skills.bindings)

    _plans=staticmethod(plan_chain)

    def _binding(self,route,step):
        return self.store.course.guided_skills.bindings.get(route,{}).get(step)

    _eligible_target=staticmethod(eligible_target)

    def _proof(self,db,plan,step,binding,source,now):
        route,sid=source
        previous=self._plans(plan).get(route)
        if previous is None or sid not in previous.steps:
            return None
        if route==plan.route_id and list(plan.steps).index(sid)>=list(plan.steps).index(step["id"]):
            return None
        prior=self._binding(route,sid)
        if not prior or prior.mode!=binding.mode or prior.evidence!="application" or prior.context:
            return None
        key=(self.planner.profile,route,sid)
        row=db.execute("SELECT * FROM guided_step_observations WHERE profile=? AND route_id=? AND step_id=?",key).fetchone()
        done=db.execute("SELECT route_hash FROM guided_lesson_steps WHERE profile=? AND route_id=? AND step_id=?",key).fetchone()
        if (row is None or done is None or row["route_hash"]!=previous.step_digest(sid)
                or not previous.accepts_completion_digest(sid,done["route_hash"])
                or row["source"]!="speech" or row["observation"]!="transcript_match"
                or row["assisted"] or row["transcript_reviewed"]!=1):
            return None
        at=parse(row["observed_at"])
        if not timedelta(0)<=now-at<=MAX_AGE:
            return None
        actual=list(db.execute("SELECT skill_id,binding_hash FROM guided_skill_observations WHERE profile=? AND route_id=? AND step_id=?",key))
        skills=frozenset(r["skill_id"] for r in actual)
        if (not skills or any(r["binding_hash"]!=prior.fingerprint for r in actual)
                or not any(skills==frozenset(v) for v in prior.variants.values())
                or not any(skills==frozenset(v) for v in binding.variants.values())):
            return None
        if db.execute("SELECT 1 FROM guided_difficulties WHERE profile=? AND route_id=? AND step_id=?",key).fetchone():
            return None
        return {"route":route,"step":sid,"binding":prior.fingerprint,"at":row["observed_at"],
                "skills":sorted(skills)}

    def _has_unresolved_difficulty(self,db,plan,step,binding,sources):
        # A known difficulty anywhere in the vetted source pool or target
        # keeps the normal exercise. Do not mask a later mismatch with old successes.
        for route,sid in (*sources,(plan.route_id,step["id"])):
            if db.execute("SELECT 1 FROM guided_difficulties WHERE profile=? AND route_id=? AND step_id=?",
                          (self.planner.profile,route,sid)).fetchone():
                return True
        skills=set().union(*binding.variants.values())
        # Reuse the same chain-scoped, revision-checked evidence as the
        # review scheduler. A difficulty on another activity for the same
        # skill/modality also blocks shortening; future/out-of-route rows
        # and mere presentations are not evidence.
        now=self.store._now()
        adaptation=self.planner.adaptation
        relevant={(skill,binding.mode) for skill in skills}
        requests=adaptation.request_signals(db,now)
        _,states=adaptation._review_states(db,now)
        for key in relevant:
            state=states.get(key)
            if (state is None and key in requests) or (state and state["reason"]!="scheduled"):
                return True
            if state:
                last=next((r for r in reversed(state["attempts"]) if r.get("exercise_route")),None)
                if last and (last["result"]!="recalled" or
                             binding.mode=="spoken_production" and last["transcript_reviewed"]!=1):
                    return True
        return False

    def _record_proof(self,db,plan,step,when):
        rule=self.policy.get((plan.route_id,step["id"]))
        binding=self._binding(plan.route_id,step["id"])
        if rule is None or not self._eligible_target(plan,step,binding):
            return None
        sources,required=rule
        if self._has_unresolved_difficulty(db,plan,step,binding,sources):
            return None
        proofs=[p for source in sources if (p:=self._proof(db,plan,step,binding,source,when))]
        keys={(p["route"],p["step"]) for p in proofs}
        if len(proofs)<2 or not set(required)<=keys:
            return None
        # Distinct authored prompts, not repeated attempts at a single step.
        return binding,proofs

    def reduce(self,step_id):
        """Atomically cover only the current optional step; no observation."""
        plan=self.planner.plan
        if (plan.route_id,step_id) not in self.policy:
            return False
        with self.store._transaction() as db:
            done,deferred=self.planner._state(db)
            action=self.planner._next(done,deferred)
            if (action["action"]!="guided_step" or action["step"]["id"]!=step_id
                    or step_id in deferred or self.planner._pending_reply(db,done)
                    or self.planner._provider_resume_matches(db,step_id)
                    or self.planner.pedagogical_memory.state_in(db,step_id)["assisted"]):
                return False
            now=self.store._now()
            proof=self._record_proof(db,plan,action["step"],now)
            if proof is None:return False
            binding,rows=proof
            db.execute("INSERT INTO guided_reduced_steps VALUES (?,?,?,?,?,?,?)",
                       (self.planner.profile,plan.route_id,step_id,plan.step_digest(step_id),
                        binding.fingerprint,now.isoformat(),json.dumps(rows,separators=(",",":"))))
            return True

    def validate_rows(self,db,plan):
        result=set()
        for row in db.execute("SELECT * FROM guided_reduced_steps WHERE profile=? AND route_id=?",
                              (self.planner.profile,plan.route_id)):
            sid=row["step_id"]
            rule=self.policy.get((plan.route_id,sid))
            binding=self._binding(plan.route_id,sid)
            if (rule is None or sid not in plan.steps or not self._eligible_target(plan,plan.steps[sid][1],binding)
                    or row["route_hash"]!=plan.step_digest(sid) or row["binding_hash"]!=binding.fingerprint):
                raise ValueError("Reduced step contract changed; explicit migration required")
            try:
                evidence=json.loads(row["evidence_json"])
                keys=[(p["route"],p["step"]) for p in evidence]
                valid=(len(keys)>=2 and len(set(keys))==len(keys) and set(keys)<=set(rule[0])
                       and set(rule[1])<=set(keys))
                if not valid:raise ValueError("Invalid reduced step proof")
                # Revalidate the actual observations at the time of reduction;
                # a later difficulty does not retrospectively undo route coverage.
                when=parse(row["reduced_at"])
                for p,key in zip(evidence,keys):
                    if p!=self._proof(db,plan,plan.steps[sid][1],binding,key,when):
                        raise ValueError("Invalid reduced step source evidence")
            except (TypeError,KeyError,ValueError) as exc:
                raise ValueError("Invalid reduced step proof") from exc
            if db.execute("SELECT 1 FROM guided_step_observations WHERE profile=? AND route_id=? AND step_id=?",
                          (self.planner.profile,plan.route_id,sid)).fetchone():
                raise ValueError("Reduced step cannot have a fabricated observation")
            result.add(sid)
        return result

    def snapshot(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            self.planner._state(db)
            return [{"route_id":r["route_id"],"step_id":r["step_id"],"reduced_at":r["reduced_at"],
                     "source_steps":[p["step"] for p in json.loads(r["evidence_json"])],
                     "reason":"recent_verified_redundant_practice","independent_mastery":False,
                     "acoustic_evidence":False}
                    for r in db.execute("SELECT * FROM guided_reduced_steps WHERE profile=? AND route_id=? ORDER BY reduced_at,rowid",
                                        (self.planner.profile,self.planner.plan.route_id))]
