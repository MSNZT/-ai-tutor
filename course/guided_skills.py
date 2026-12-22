"""Versioned authoring assertions for precise, formative guided evidence."""
from hashlib import sha256
import json
import re
from typing import NamedTuple

if __package__:
    from .guided_alignment import load_alignment
    from .guided_conversation import load_components
    from .guided_recipe_skills import letter_bindings, number_bindings
    from .guided_templates import cardinal_senses
    from .lesson_planner import LessonPlan, normalize, route_registry
else:
    from guided_alignment import load_alignment
    from guided_conversation import load_components
    from guided_recipe_skills import letter_bindings, number_bindings
    from guided_templates import cardinal_senses
    from lesson_planner import LessonPlan, normalize, route_registry


class Skill(NamedTuple):
    kind: str
    outcome: str
    label: str
    requires: tuple[str, ...]


class Binding(NamedTuple):
    mode: str
    evidence: str
    variants: dict[str, tuple[str, ...]]
    context: tuple[str, ...]
    fingerprint: str


class ReviewTask(NamedTuple):
    task: str
    target: str
    requires: tuple[str, ...]
    fingerprint: str
    owner: str | None = None
    options: tuple[str, ...] = ()
    expected: str | None = None


class ConversationBinding(NamedTuple):
    components: tuple
    fingerprint: str


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def ids(values):
    if (not isinstance(values, list) or not all(isinstance(value, str) and value for value in values)
            or len(set(values)) != len(values)):
        raise ValueError("Invalid guided skill list")
    return tuple(values)


def fields(row, required, optional=()):
    if not isinstance(row, dict) or not set(required) <= row.keys() <= set(required) | set(optional):
        raise ValueError("Invalid guided skill contract fields")


class GuidedSkills:
    def __init__(self, course):
        self.skills = {}
        self.bindings = {}
        self.conversations = {}
        self.reviews = {}
        self.lexical_models = {}
        root = course.package.root / "authoring" / "lessons"
        path = root / "skills.json"
        if not path.is_file():
            return

        data = json.loads(path.read_bytes())
        fields(data, ("schema_version", "skills", "routes", "review_tasks"), ("recognition_reviews",))
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("Unknown guided skill schema")
        if not all(isinstance(data[key], list) for key in ("skills", "routes", "review_tasks")):
            raise ValueError("Invalid guided skill inventory")

        alignment = load_alignment(course)
        self.lexical_models = {route: {step: link["target"] for step, link in links.items()}
                               for route, links in alignment.items()}
        for links in alignment.values():
            for link in links.values():
                target = link["target"]
                sense = course.lesson(target)["senses"][0]
                self.skills[target] = Skill("lexical_sense", course.targets[target]["outcome_id"],
                                            sense["expression"], ())
        outcomes = {o["id"] for o in course.package.outcomes()}
        kinds = {"construction", "pragmatic", "form_field", "phrase", "phonology"}
        for row in data["skills"]:
            fields(row, ("id", "kind", "outcome", "label", "requires"))
            sid, kind, oid, label = (row[k] for k in ("id", "kind", "outcome", "label"))
            if (not all(isinstance(v, str) for v in (sid, kind, oid, label))
                    or not re.fullmatch(r"skill\.[a-z0-9._]+", sid)
                    or sid in self.skills or kind not in kinds or oid not in outcomes or not label.strip()):
                raise ValueError("Invalid or duplicate guided skill")
            self.skills[sid] = Skill(kind, oid, label, ids(row["requires"]))

        registry = route_registry(course)
        source = {}
        for record in data["routes"]:
            fields(record, ("route", "digest", "links"), ("templates", "conversations"))
            rid = record["route"]
            if not isinstance(rid, str) or rid in source or not isinstance(record["links"], list):
                raise ValueError("Invalid or duplicate skill route")
            source[rid] = record

        introduced = set()
        for level, phases in course.trajectory.items():
            introduced.clear()
            for phase in phases:
                key = level, phase["id"]
                if key not in registry:
                    continue
                rid = registry[key]["route_id"]
                if rid not in source and rid not in alignment:
                    continue
                plan = LessonPlan(course, *key)
                record = source.pop(rid, None)
                raw = {}
                if record:
                    if plan.digest != record["digest"]:
                        raise ValueError("Guided skill route digest changed")
                    raw = self.template_bindings(course, plan, record.get("templates", {}))
                    conversations = record.get("conversations", {})
                    if not isinstance(conversations,dict) or not conversations.keys() <= plan.steps.keys():
                        raise ValueError("Invalid conversation component steps")
                    self.conversations[rid] = {}
                    for sid, rows in conversations.items():
                        components=load_components(plan.steps[sid][1],rows)
                        self.conversations[rid][sid] = ConversationBinding(
                            components, fingerprint([1,rid,sid,components]))
                    for row in record["links"]:
                        fields(row, ("step", "mode", "variants"), ("context", "lexical_in_context"))
                        sid = row["step"]
                        if not isinstance(sid, str) or sid not in plan.steps or sid in raw:
                            raise ValueError("Invalid or duplicate guided skill step")
                        raw[sid] = row
                bound = self.bindings[rid] = {}
                for sid, (lesson, step) in plan.steps.items():
                    lexical = alignment.get(rid, {}).get(sid)
                    if sid in raw or lexical:
                        bound[sid] = self.bind(plan, lesson, step, raw.get(sid), lexical, introduced)
        if source:
            raise ValueError("Unknown guided skill route")
        if set(self.skills) - {sid for route in self.bindings.values() for binding in route.values()
                               if binding.evidence == "exposure" for skills in binding.variants.values()
                               for sid in skills}:
            raise ValueError("Guided skill has no teaching step")

        for row in data["review_tasks"]:
            self.add_review(course, row, alignment)
        if any(skill.kind=="cardinal" for skill in self.skills.values()):
            self.add_cardinal_reviews(course)
        if "recognition_reviews" in data:
            self.add_recognition_reviews(course,data["recognition_reviews"])

    def template_bindings(self, course, plan, templates):
        fields(templates, (), ("numbers", "letters"))
        raw = {}
        lessons = {lesson["id"]: lesson for lesson in plan.lessons}
        for key, compile_bindings in (("numbers", number_bindings), ("letters", letter_bindings)):
            selected = ids(templates.get(key, []))
            if not set(selected) <= lessons.keys():
                raise ValueError("Unknown typed recipe lesson")
            definitions, bindings = compile_bindings(course, (lessons[lid] for lid in selected))
            if raw.keys() & bindings.keys():
                raise ValueError("Duplicate typed recipe step")
            for sid, definition in definitions.items():
                skill = Skill(*definition)
                if sid in self.skills and self.skills[sid] != skill:
                    raise ValueError("Conflicting typed recipe skill")
                self.skills[sid] = skill
            raw.update(bindings)
        return raw

    def bind(self, plan, lesson, step, row, lexical, introduced):
        kind = step["kind"]
        allowed_modes = {
            "model": {"spoken_production", "phonetic_rehearsal"}, "personal": {"spoken_production"},
            "respond": {"spoken_production"}, "recall": {"spoken_production", "phonetic_rehearsal"},
            "study": {"written_reception", "written_production", "synthesized_listening"},
            "number": {"spoken_production"}, "read_choice": {"written_reception"},
            "listen_choice": {"synthesized_listening"},
            "write": {"written_reception", "written_production"},
            "dictation": {"synthesized_listening"},
        }
        mode = row["mode"] if row else "spoken_production"
        if not isinstance(mode, str) or mode not in allowed_modes.get(kind, set()):
            raise ValueError("Invalid guided skill modality")
        # A displayed and played pronunciation model is exposure, not recall evidence.
        evidence = "exposure" if kind in ("model", "study") or mode=="phonetic_rehearsal" else "application"
        accepted = row["variants"] if row else {step["accept"][0]: []}
        if not isinstance(accepted, dict) or set(accepted) != set(step["accept"]):
            raise ValueError("Guided skill variants must cover the authored response contract")
        context = ids(row.get("context", [])) if row else ()
        if not set(context) <= introduced:
            raise ValueError("Guided context uses an unintroduced skill")
        contextual_lexis = ids(row.get("lexical_in_context", [])) if row else ()
        if contextual_lexis and (kind not in ("recall", "respond") or
                not set(contextual_lexis) <= introduced or
                not set(contextual_lexis) <= set().union(*(set(ids(v)) for v in accepted.values())) or
                any(self.skills[sid].kind != "lexical_sense" for sid in contextual_lexis)):
            raise ValueError("Invalid explicit contextual lexical application")
        variants = {}
        for answer, values in accepted.items():
            skills = ids(values)
            if lexical:
                if lexical["target"] in skills:
                    raise ValueError("Duplicate lexical model binding")
                skills += (lexical["target"],)
            if not skills or not set(skills) <= self.skills.keys():
                raise ValueError("Empty or unknown guided skill binding")
            for sid in skills:
                skill = self.skills[sid]
                if mode=="phonetic_rehearsal" and skill.kind!="phonology":
                    raise ValueError("Phonetic rehearsal requires a phonology skill")
                if not set(skill.requires) <= introduced:
                    raise ValueError("Guided skill prerequisite has not been introduced")
                if evidence == "exposure" and sid not in introduced and skill.outcome not in lesson["outcomes"]:
                    raise ValueError("Ungrounded guided skill introduction")
                if evidence == "application" and sid not in introduced:
                    raise ValueError("Guided skill practice before teaching")
                if skill.kind=="lexical_sense":
                    label=normalize(skill.label)
                    if kind in ("read_choice","listen_choice"):
                        stimulus=step["stimulus"] if kind=="read_choice" else step["cue"]
                        aligned=f" {label} " in f" {normalize(stimulus)} "
                    else:
                        aligned=(normalize(answer)==label or
                                 sid in contextual_lexis and f" {label} " in f" {normalize(answer)} ")
                    if not aligned:
                        raise ValueError("Guided step does not use its bound lexical sense: "+step["id"])
            variants[answer] = skills
        if evidence == "exposure":
            introduced.update(sid for skills in variants.values() for sid in skills)
        step_hash = plan.step_digest(step["id"])
        definitions = {sid: self.skills[sid] for sid in set(context).union(*variants.values())}
        payload=[1, step_hash, step["id"], mode, evidence, variants, context, definitions]
        if contextual_lexis:
            # Opt-in, reviewed lexical use in a complete authored response.
            # Do not change the identity of pre-existing exact-word links.
            payload.append({"lexical_in_context":contextual_lexis})
        digest = fingerprint(payload)
        return Binding(mode, evidence, variants, context, digest)

    def add_review(self, course, row, alignment):
        fields(row, ("task", "target", "requires", "proper_name", "prompt_sha256"))
        task_id, target, name, digest = (row[key] for key in ("task", "target", "proper_name", "prompt_sha256"))
        if (not all(isinstance(x, str) for x in (task_id, target, name, digest))
                or task_id in self.reviews or target not in self.skills
                or self.skills[target].kind != "lexical_sense" or not re.fullmatch(r"[A-Z][a-z]+", name)):
            raise ValueError("Invalid guided review link")
        # Only the closed single-expression bank template is supported.
        # The entire English context is a single reviewed proper name.
        task = next((t for t in course.targets[target]["tasks"] if t["id"] == task_id), None)
        requirements = ids(row["requires"])
        if (task is None or task["modality"] != "text" or task["phase"] != "production"
                or task["sense_id"] != target
                or not re.fullmatch(r"Заполни пропуск по смыслу \([^\n]+\)\. ___, "+name+r"[!.]", task["prompt"])
                or sha256(task["prompt"].encode()).hexdigest() != digest
                or requirements != (target,)
                or not any(link["target"] == target for links in alignment.values() for link in links.values())):
            raise ValueError("Unreviewed or unsupported guided bank context")
        self.reviews[task_id] = ReviewTask(task_id, target, requirements, fingerprint([1, row, self.skills[target]]))

    def add_cardinal_reviews(self, course):
        # A reviewed template can admit its complete, safe finite family.
        # A compound practiced via the composition rule is not an atomic
        # sense exposure and therefore does not enter this review pool.
        for n, sense in cardinal_senses(course).items():
            target = sense["id"]
            skill = self.skills.get(target)
            if skill is None or skill.kind != "cardinal":
                continue
            task = course.review_tasks.get(target)
            expected = f"На карточке указан номер {n}. Напиши это число английскими словами."
            if (task is None or task["id"] in self.reviews or task["sense_id"] != target
                    or task["modality"] != "text" or task["phase"] != "production"
                    or task["prompt"] != expected):
                raise ValueError("Unreviewed cardinal bank context")
            task_id = task["id"]
            key = fingerprint([1, task_id, target, skill, expected])
            self.reviews[task_id] = ReviewTask(task_id, target, (target,), key)

    def add_recognition_reviews(self,course,rows):
        if __package__:
            from .grading import TextGrader
        else:
            from grading import TextGrader
        if not isinstance(rows,list):
            raise ValueError("Invalid guided recognition reviews")
        grader=TextGrader(course)
        for row in rows:
            fields(row,("task","owner","target","requires","task_sha256"))
            task_id,owner,target,checksum=(row[key] for key in ("task","owner","target","task_sha256"))
            requirements=ids(row["requires"])
            if (not all(isinstance(value,str) for value in (task_id,owner,target,checksum))
                    or task_id in self.reviews or grader.tasks.get(task_id)!=owner
                    or target not in requirements or not set(requirements)<=self.skills.keys()
                    or self.skills[target].outcome!=owner):
                raise ValueError("Invalid guided recognition link")
            task=course.public_task(owner,task_id)
            if (task["modality"]!="text" or task["phase"]!="recognition"
                    or checksum!=fingerprint(task) or "options" not in task):
                raise ValueError("Unreviewed guided recognition task")
            options=tuple(task["options"])
            correct=[item for item in options if grader.grade(task_id,item)["rating"]=="demonstrated"]
            if len(correct)!=1:
                raise ValueError("Guided recognition needs a deterministic bank key")
            review_hash=fingerprint([1,row,{sid:self.skills[sid] for sid in requirements},correct[0]])
            self.reviews[task_id]=ReviewTask(task_id,target,requirements,review_hash,owner,options,correct[0])
