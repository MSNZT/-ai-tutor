"""Contextual A0/A1/A2/B1/B2/C1 vocabulary at lesson openings.

A pack is a presentation, never a bank attempt, guided completion, or CEFR
award. Only an explicit acknowledgement after presentation creates lexical
exposure. Skipping and interrupted playback do not add words to a profile.
"""
import hashlib
import json
import re
if __package__:
    from .lesson_planner import LessonPlan,LessonPlanner,route_registry,normalize
else:
    from lesson_planner import LessonPlan,LessonPlanner,route_registry,normalize

SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_lexical_pack_results(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, pack_id TEXT NOT NULL,
 fingerprint TEXT NOT NULL, presented_at TEXT,
 resolved_at TEXT, result TEXT CHECK(result IN ('acknowledged','skipped')),
 PRIMARY KEY(profile,route_id,pack_id),
 CHECK((resolved_at IS NULL)=(result IS NULL)),
 CHECK(result!='acknowledged' OR presented_at IS NOT NULL)
);
"""
PATH="authoring/lessons/a1_lexical_packs.json"
SUPPLEMENT_PATH="authoring/lessons/a1_lexical_supplement.json"
LIBRARY_ID="a1_lexical_library"
LIBRARY_TITLE="Дополнительная лексика"

def _text(x,n):
    return isinstance(x,str) and bool(x.strip()) and len(x)<=n and not any(
        ord(c)<32 for c in x)

def fingerprint(plan,pack):
    return hashlib.sha256(json.dumps([plan.digest,pack],sort_keys=True,
        ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def load_packs(course,*,supplement=False,level="A1"):
    if level not in ("A0","A1","A2","B1","B2","C1"):
        return {}
    path=course.package.root/("authoring/lessons/"+level.lower()+("_lexical_supplement.json" if supplement else "_lexical_packs.json"))
    if not path.is_file():
        return {}
    raw=json.loads(path.read_bytes())
    if not isinstance(raw,dict) or set(raw)!={"schema_version","level","packs"} or raw["schema_version"]!=1 or raw["level"]!=level or not isinstance(raw["packs"],list):
        raise ValueError("Invalid lexical pack package")
    registry=route_registry(course)
    plans={phase:LessonPlan(course,name,phase) for name,phase in registry if name==level}
    result={}
    used=set()
    materials={}
    for pack in raw["packs"]:
        fields={"id","phase","lesson","title","scene","context","question","items"}
        if not isinstance(pack,dict) or not fields<=set(pack) or set(pack)-fields-{"speaking_prompt_ru"}:
            raise ValueError("Invalid lexical pack")
        if "speaking_prompt_ru" in pack and (level!="A0" or not supplement
                or not _text(pack["speaking_prompt_ru"],400)
                or not re.search(r"[А-Яа-яЁё]",pack["speaking_prompt_ru"])):
            raise ValueError("Invalid A0 speaking prompt")
        if any(not _text(pack[k],400) for k in ("id","phase","lesson","title","scene","context","question")):
            raise ValueError("Invalid lexical pack text")
        phase=pack["phase"]
        plan=plans.get(phase)
        lesson=pack["lesson"]
        if plan is None:
            raise ValueError("Unknown lexical pack phase")
        if supplement:
            if not re.fullmatch(r"extra\.[a-z_]+",lesson) or pack["id"]!=level.lower()+"."+lesson:
                raise ValueError("Invalid supplemental pack identity")
        elif pack["id"]!=level.lower()+".lex."+lesson or not any(l["id"]==lesson for l in plan.lessons):
            raise ValueError("Unknown lexical pack lesson")
        by_lesson=result.setdefault(plan.route_id,{})
        if lesson in by_lesson:
            raise ValueError("Duplicate lexical pack lesson")
        scope=set(course.phase_outcomes(level,phase))
        minimum=1 if supplement else 2
        if not isinstance(pack["items"],list) or not minimum<=len(pack["items"])<=5:
            raise ValueError("Invalid lexical pack size (supplement 1–5, core 2–5)")
        for item in pack["items"]:
            if not isinstance(item,dict):
                raise ValueError("Invalid lexical pack item")
            fields={"target","expression","meaning_ru","example"}
            if phase=="a1.phase.04" and (not supplement or "past" in item):
                fields.add("past")
            if set(item)!=fields or any(not _text(v,300) for v in item.values()):
                raise ValueError("Invalid lexical pack item")
            target=item["target"]
            t=course.targets.get(target)
            if target in used or not t or t["kind"]!="lexical_unit" or t["sense_id"]!=target or t["outcome_id"] not in scope:
                raise ValueError("Duplicate or unscoped lexical sense")
            used.add(target)
            material=t["material_id"]
            if material not in materials:
                materials[material]={s["id"]:s for s in course.package.material(material)["senses"]}
            sense=materials[material].get(target)
            if sense is None or any(item[k]!=sense[k] for k in ("expression","meaning_ru","example")):
                raise ValueError("Lexical pack sense changed")
            if "past" in item and not re.fullmatch(r"[a-z]+",item["past"]):
                raise ValueError("Invalid past form")
            expression=normalize(item.get("past",item["expression"]))
            variants={expression,expression+"s",expression+"es"}
            if expression.endswith("y"):
                variants.add(expression[:-1]+"ies")
            context=" "+normalize(pack["context"])+" "
            if not any(" "+v+" " in context for v in variants):
                raise ValueError("Lexical item missing from spoken context")
        by_lesson[lesson]=pack
    return result

def load_all_packs(course,*,level="A1"):
    """The core opening sequence stays unchanged; library adds its own IDs."""
    base=load_packs(course,level=level)
    extra=load_packs(course,supplement=True,level=level)
    used={i["target"] for route in base.values() for p in route.values() for i in p["items"]}
    for rid,route in extra.items():
        dest=base.setdefault(rid,{})
        for key,pack in route.items():
            targets={i["target"] for i in pack["items"]}
            if key in dest or targets&used:
                raise ValueError("Duplicate core/supplemental pack or lexical sense")
            dest[key]=pack
            used.update(targets)
    return base

class GuidedLexicalPacks:
    def __init__(self,planner,packs=None,*,after_lesson=False):
        self.after_lesson=after_lesson
        self.planner=planner
        self.store=planner.store
        level=planner.plan.level
        if after_lesson and level=="A0" and packs is None:
            if __package__:
                from .a0_lexical_core import schedule
            else:
                from a0_lexical_core import schedule
            # A0's curated closing schedule may use an existing library pack.
            # Its original ID/content survives, and it remains in the library.
            source=schedule(self.store.course)
            if source is None:
                source=load_packs(self.store.course,level=level)
        else:
            source=(load_packs(self.store.course,level=level) if packs is None else packs) if level in ("A0","A1","A2","B1","B2","C1") else {}
        self.packs=source.get(planner.plan.route_id,{})
        if self.packs:
            with self.store._connection() as db:
                db.executescript(SCHEMA)

    def _opening(self,db,lesson):
        done,deferred=self.planner._state(db)
        action=self.planner._next(done,deferred)
        if self.after_lesson:
            # Only the just-completed lesson may open its optional pack.
            # Do not let a pack delay teaching or an outstanding role reply.
            if deferred or self.planner._pending_reply(db,done):
                return False
            lessons=self.planner.plan.lessons
            for index,entry in enumerate(lessons):
                if entry["id"]!=lesson:
                    continue
                if not all(step["id"] in done for step in entry["steps"]):
                    return False
                if index+1==len(lessons):
                    return action["action"]=="guided_route_complete"
                return (action["action"]=="guided_step"
                        and action["lesson"]["id"]==lessons[index+1]["id"]
                        and not action["lesson_completed_steps"])
            return False
        return (action["action"]=="guided_step" and action["lesson"]["id"]==lesson
                and not action["lesson_completed_steps"] and not action["deferred_steps"]
                and not self.planner._pending_reply(db,done))

    def _row(self,db,pack):
        row=db.execute("SELECT * FROM guided_lexical_pack_results WHERE profile=? AND route_id=? AND pack_id=?",
            (self.planner.profile,self.planner.plan.route_id,pack["id"])).fetchone()
        if row and row["fingerprint"]!=fingerprint(self.planner.plan,pack):
            raise ValueError("Lexical pack changed; explicit migration required")
        return row

    def _can_present(self,row):
        return row is None or row["resolved_at"] is None

    def offer(self,lesson):
        pack=self.packs.get(lesson)
        if pack is None:
            return None
        with self.store._connection() as db:
            db.execute("BEGIN")
            if not self._opening(db,lesson):
                return None
            row=self._row(db,pack)
            return pack if self._can_present(row) else None

    def presented(self,lesson):
        pack=self.packs.get(lesson)
        if pack is None:
            return False
        with self.store._transaction() as db:
            if not self._opening(db,lesson):
                return False
            row=self._row(db,pack)
            if not self._can_present(row):
                return False
            now=self.store._now().isoformat()
            if row is None:
                db.execute("INSERT INTO guided_lexical_pack_results VALUES (?,?,?,?,?,NULL,NULL)",
                    (self.planner.profile,self.planner.plan.route_id,pack["id"],
                     fingerprint(self.planner.plan,pack),now))
            else:
                db.execute("UPDATE guided_lexical_pack_results SET presented_at=?,resolved_at=NULL,result=NULL WHERE profile=? AND route_id=? AND pack_id=?",
                    (now,self.planner.profile,self.planner.plan.route_id,pack["id"]))
            return True

    def resolve(self,lesson,result):
        if result not in ("acknowledged","skipped"):
            raise ValueError("Explicit lexical pack decision required")
        pack=self.packs.get(lesson)
        if pack is None:
            return False
        with self.store._transaction() as db:
            if not self._opening(db,lesson):
                return False
            row=self._row(db,pack)
            if row and row["resolved_at"] is not None:
                return False
            if result=="acknowledged" and (row is None or row["presented_at"] is None):
                return False
            now=self.store._now().isoformat()
            if row is None:
                db.execute("INSERT INTO guided_lexical_pack_results VALUES (?,?,?,?,NULL,?,?)",
                    (self.planner.profile,self.planner.plan.route_id,pack["id"],
                     fingerprint(self.planner.plan,pack),now,result))
            else:
                db.execute("UPDATE guided_lexical_pack_results SET resolved_at=?,result=? WHERE profile=? AND route_id=? AND pack_id=?",
                    (now,result,self.planner.profile,self.planner.plan.route_id,pack["id"]))
            return True

    def snapshot(self):
        if not self.packs:
            return []
        rows=[]
        with self.store._connection() as db:
            db.execute("BEGIN")
            for pack in self.packs.values():
                row=self._row(db,pack)
                if row is not None:
                    rows.append({"pack_id":pack["id"],"lesson":pack["lesson"],
                        "presented_at":row["presented_at"],"resolved_at":row["resolved_at"],
                        "result":row["result"],"independent_mastery":False})
        return rows

    def exposures(self):
        by_id={p["id"]:p for p in self.packs.values()}
        return [{"target":item["target"],"exposure_steps":[row["pack_id"]],
            "last_exposure_at":row["resolved_at"],"status":"contextual_exposure_only",
            "independent_mastery":False}
            for row in self.snapshot() if row["result"]=="acknowledged"
            for item in by_id[row["pack_id"]]["items"]]


class LibraryLexicalPacks(GuidedLexicalPacks):
    """Review any unacknowledged pack after its owning phase is complete.

    A previously skipped pack may be opened again; an acknowledged one is
    already in FSRS. A skipped decision is never converted into exposure
    until playback completes and the learner explicitly acknowledges it.
    """
    def _opening(self,db,lesson):
        done,deferred=self.planner._state(db)
        return (not deferred and len(done)==len(self.planner.plan.steps)
                and not self.planner._pending_reply(db,done))

    def _can_present(self,row):
        return super()._can_present(row) or row["result"]=="skipped"

    def choices(self):
        if not self.packs:
            return []
        with self.store._connection() as db:
            db.execute("BEGIN")
            if not self._opening(db,None):
                return []
            return [pack for pack in self.packs.values()
                    if self._can_present(self._row(db,pack))]

def library_groups(planner,packs=None):
    """Only completed same-level phases, in curriculum order; no progress mutation."""
    level=planner.plan.level
    if level not in ("A0","A1","A2","B1","B2","C1"):
        return []
    packs=load_all_packs(planner.store.course,level=level) if packs is None else packs
    completed=[]
    with planner.store._connection() as db:
        db.execute("BEGIN")
        planner._state(db)
        plan=planner.plan
        while plan is not None and plan.level==level:
            done=planner._completed_for(db,plan)
            if len(done)==len(plan.steps) and not planner._pending_reply(db,done,plan):
                completed.append(plan)
            plan=plan.previous
    groups=[]
    for plan in reversed(completed):
        owner=planner if plan.route_id==planner.plan.route_id else LessonPlanner(
            planner.store,planner.profile,level=level,phase=plan.phase)
        manager=LibraryLexicalPacks(owner,packs)
        choices=manager.choices()
        if choices:
            phase=next(p for p in planner.store.course.trajectory[level] if p["id"]==plan.phase)
            groups.append((phase["title"],manager,choices))
    return groups
