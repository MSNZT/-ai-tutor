"""Bounded same-level lexical catch-up, independent of mastery and route progress.

A reservation records an offer, not an exposure. A skipped or interrupted
pack remains in the manual library. The normal pack manager alone records
acknowledged exposure; its existing profile/route/fingerprint checks apply.
"""
from datetime import datetime,timedelta
if __package__:
    from .guided_lexical_packs import library_groups,load_all_packs
    from .guided_templates import cardinal_senses
    from .a0_lexical_core import pack_ids as a0_core_pack_ids,progress as a0_core_progress
else:
    from guided_lexical_packs import library_groups,load_all_packs
    from guided_templates import cardinal_senses
    from a0_lexical_core import pack_ids as a0_core_pack_ids,progress as a0_core_progress

LEVELS=("A0","A1","A2","B1","B2","C1")
COOLDOWN=timedelta(days=1)
SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_lexical_catchup_offers(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, opening TEXT NOT NULL,
 owner_route_id TEXT NOT NULL, pack_id TEXT NOT NULL, offered_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,opening)
);
CREATE INDEX IF NOT EXISTS guided_lexical_catchup_history
 ON guided_lexical_catchup_offers(profile,pack_id,offered_at);
CREATE TABLE IF NOT EXISTS guided_contextual_recall(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, opening TEXT NOT NULL,
 sense_id TEXT NOT NULL, task_id TEXT NOT NULL, binding_hash TEXT NOT NULL,
 presented_at TEXT NOT NULL, completed_at TEXT,
 result TEXT CHECK(result IN ('recalled','not_confirmed','skipped')),
 PRIMARY KEY(profile,route_id,opening),
 CHECK((completed_at IS NULL)=(result IS NULL))
);
CREATE INDEX IF NOT EXISTS guided_contextual_recall_history
 ON guided_contextual_recall(profile,sense_id,presented_at);
"""

def eligible_order(candidates,history,now,*,preferred=()):
    """Unseen first; rotate previously offered/skipped items after cooldown.

    Candidate triples are (manager, pack, last manual interaction or None).
    Prefer designated teaching packs among equally fresh offers. A skipped
    pack never outranks an unseen offer or bypasses its cooldown; no inferred
    proficiency from a skip.
    """
    ranked=[]
    preferred=set(preferred)
    for i,(manager,pack,manual) in enumerate(candidates):
        dates=[datetime.fromisoformat(x) for x in
               (history.get(pack["id"]),manual) if x is not None]
        last=max(dates) if dates else None
        if last is not None and last+COOLDOWN>now:
            continue
        ranked.append((last is not None,last or now,pack["id"] not in preferred,i,manager,pack))
    return [(manager,pack) for _,_,_,_,manager,pack in sorted(ranked,key=lambda r:r[:4])]

class LexicalCatchup:
    def __init__(self,planner,packs=None):
        self.planner=planner
        self.store=planner.store
        self.packs=packs
        if planner.plan.level in LEVELS:
            with self.store._connection() as db:
                db.executescript(SCHEMA)

    def _opening(self,db,lesson):
        # Reuse the guarded boundary used by delayed review. In particular,
        # avoid paused/provider-resume, assisted or drafted dialogue steps.
        opening=self.planner.review._opening_lesson(db)
        if lesson is None:
            return opening if opening and opening.startswith("retention/") else None
        return opening if opening==lesson else None

    def _reserved(self,db,opening,*,kind):
        scope=(self.planner.profile,self.planner.plan.route_id,opening)
        if kind not in ("catchup","recall"):
            raise ValueError("Invalid lexical opening slot")
        pack="SELECT 1 FROM guided_lexical_catchup_offers WHERE profile=? AND route_id=? AND opening=?"
        recall="SELECT 1 FROM guided_contextual_recall WHERE profile=? AND route_id=? AND opening=?"
        if self.planner.plan.level!="A0":
            # Other levels retain the single shared slot.
            return db.execute(pack+" UNION ALL "+recall,scope+scope).fetchone()
        if kind=="recall":
            return db.execute(recall,scope).fetchone()
        # A0 reserves retrieval separately. An interrupted or skipped recall
        # is a request to stop extras, not a reason to offer more new words.
        # Recovery/bank review is the alternative to catch-up, including
        # completed reservations when the learner reopens the same lesson.
        return db.execute(pack+" UNION ALL "+recall+" AND (completed_at IS NULL OR result='skipped')"
                          " UNION ALL SELECT 1 FROM guided_adaptive_reviews "
                          "WHERE profile=? AND route_id=? AND lesson_id=? "
                          "UNION ALL SELECT 1 FROM guided_bank_reviews "
                          "WHERE profile=? AND route_id=? AND lesson_id=?",scope*4).fetchone()

    def claim(self,lesson):
        """Reserve at most one offer per fresh lesson or final retention day."""
        if self.planner.plan.level not in LEVELS:
            return None
        with self.store._connection() as db:
            db.execute("BEGIN")
            opening=self._opening(db,lesson)
            if opening is None or self._reserved(db,opening,kind="catchup"):
                return None
            if self.planner.plan.previous is None and lesson is not None:
                return None
            history={}
            for row in db.execute("SELECT pack_id,offered_at FROM guided_lexical_catchup_offers "
                                  "WHERE profile=? ORDER BY offered_at,rowid",(self.planner.profile,)):
                history[row["pack_id"]]=row["offered_at"]
        if self.packs is None:
            self.packs=load_all_packs(self.store.course,level=self.planner.plan.level)
        candidates=[]
        for _,manager,choices in library_groups(self.planner,self.packs):
            # For a manually skipped or interrupted pack, respect its most
            # recent interaction too, even if it has no automatic offer yet.
            rows={r["pack_id"]:r for r in manager.snapshot()}
            for pack in choices:
                row=rows.get(pack["id"],{})
                manual=row.get("resolved_at") or row.get("presented_at")
                candidates.append((manager,pack,manual))
        core=a0_core_pack_ids(self.store.course) if self.planner.plan.level=="A0" else None
        if core is not None:
            # Broader A0 extension is learner-initiated. A skipped core
            # pack remains eligible after the normal cooldown, but an
            # extension must not displace a due core pack.
            candidates=[entry for entry in candidates if entry[1]["id"] in core]
        preferred={pack["id"] for _,pack,_ in candidates
                   if core is None and self.planner.plan.level=="A0" and pack["id"].startswith("a0.lex.")}
        ranked=eligible_order(candidates,history,self.store._now(),preferred=preferred)
        for manager,pack in ranked:
            with self.store._transaction() as db:
                if self._opening(db,lesson)!=opening or self._reserved(db,opening,kind="catchup"):
                    return None
                if not manager._opening(db,pack["lesson"]):
                    continue
                row=manager._row(db,pack)
                if not manager._can_present(row):
                    continue
                # Check recent attempts again under the write lock; a new
                # offer/manual skip must not bypass the cooldown.
                recent=[r["offered_at"] for r in db.execute(
                    "SELECT offered_at FROM guided_lexical_catchup_offers "
                    "WHERE profile=? AND pack_id=?",
                    (self.planner.profile,pack["id"]))]
                if row:
                    recent.extend(x for x in (row["resolved_at"],row["presented_at"]) if x)
                now=self.store._now()
                if any(datetime.fromisoformat(x)+COOLDOWN>now for x in recent):
                    continue
                db.execute("INSERT INTO guided_lexical_catchup_offers VALUES (?,?,?,?,?,?)",
                           (self.planner.profile,self.planner.plan.route_id,opening,
                            manager.planner.plan.route_id,pack["id"],now.isoformat()))
                return manager,pack
        return None

def lexical_coverage(course,exposed,*,recalls=None,packs=None):
    """Counts of observed introduction only, including unvisited phases.

    Never interpret an unintroduced target as an unknown word or award
    proficiency from an introduced target. Input is profile-local sense IDs.
    """
    exposed=set(exposed)
    result={}
    by_outcome={}
    for sid,target in course.targets.items():
        if target.get("kind")=="lexical_unit" and target.get("sense_id")==sid:
            by_outcome.setdefault(target["outcome_id"],set()).add(sid)
    numbers=cardinal_senses(course) if "A0" in course.trajectory else {}
    composed={s["id"] for n,s in numbers.items() if 20<n<100 and n%10}
    for level,phases in course.trajectory.items():
        rows=[]
        for phase in phases:
            ids=set().union(*(by_outcome.get(oid,set()) for oid in phase["outcomes"]))
            count=len(ids&exposed)
            row={"phase":phase["id"],"authored_senses":len(ids),
                 "introduced_senses":count,"not_observed_senses":len(ids)-count}
            if level=="A0":
                # Preserve raw inventory counts, but provide an honest
                # denominator for individual introduction. A composition
                # record is not a missing word or a mastery observation.
                eligible=ids-composed
                row.update({"individual_introduction_records":len(eligible),
                            "observed_individual_records":len(eligible&exposed),
                            "unobserved_individual_records":len(eligible-exposed),
                            "composed_number_records":len(ids&composed)})
            rows.append(row)
        result[level]={"phases":rows,
                       "authored_senses":sum(r["authored_senses"] for r in rows),
                       "introduced_senses":sum(r["introduced_senses"] for r in rows),
                       "not_observed_senses":sum(r["not_observed_senses"] for r in rows),
                       "independent_mastery_established":False}
        if level=="A0":
            for key in ("individual_introduction_records","observed_individual_records",
                        "unobserved_individual_records","composed_number_records"):
                result[level][key]=sum(r[key] for r in rows)
            result[level]["core_program"]=a0_core_progress(course,exposed,recalls=recalls,packs=packs)
    return result
