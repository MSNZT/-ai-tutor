"""Authored lesson planner: bounded, explicit teaching sequence, no target rotation.

Guided exposure is NOT independent practice, pronunciation scoring or mastery.
The route is versioned independently of the course data and progress is pinned
to the exact route bytes. New clients use this planner, not the exercise bank.
"""
from pathlib import Path
from datetime import datetime,timezone
import hashlib
import json
import re
import unicodedata

def normalize(text):
    text=unicodedata.normalize("NFKC",text).casefold().replace("’","'")
    return " ".join(re.sub(r"[^\w\s']"," ",text).split())

_ONES=("zero","one","two","three","four","five","six","seven","eight","nine","ten",
       "eleven","twelve","thirteen","fourteen","fifteen","sixteen","seventeen","eighteen","nineteen")
_TENS=("","","twenty","thirty","forty","fifty","sixty","seventy","eighty","ninety")

def cardinal_words(n):
    if type(n) is not int or not 0<=n<=100:
        raise ValueError("Unsupported cardinal")
    if n<20:
        return _ONES[n]
    if n==100:
        return "one hundred"
    return _TENS[n//10]+(" "+_ONES[n%10] if n%10 else "")

# English ordinals are a separate grammatical form. Preserve the ordinal
# distinction, including irregular forms and compound ordinals.
_ORDINAL_ONES=("", "first","second","third","fourth","fifth","sixth",
               "seventh","eighth","ninth","tenth","eleventh","twelfth",
               "thirteenth","fourteenth","fifteenth","sixteenth",
               "seventeenth","eighteenth","nineteenth")

def ordinal_words(n):
    if type(n) is not int or not 1<=n<=100:
        raise ValueError("Unsupported ordinal")
    if n<20:
        return _ORDINAL_ONES[n]
    if n==100:
        return "one hundredth"
    tens,remainder=divmod(n,10)
    if remainder:
        return _TENS[tens]+" "+_ORDINAL_ONES[remainder]
    return _TENS[tens][:-1]+"ieth"

def ordinal_suffix(n):
    if 11<=n%100<=13:
        return "th"
    return {1:"st",2:"nd",3:"rd"}.get(n%10,"th")

_SPOKEN_SPELLINGS={"color":"colour","colors":"colours","colored":"coloured",
                   "coloring":"colouring","colorful":"colourful"}

def spoken_normalize(text,*,include_spelling=True):
    """Canonicalize English ASR number formatting, never the expected answer.

    Both digits and valid ordinal notation represent spoken words. A wrong
    value, malformed suffix or cardinal/ordinal mismatch stays distinct.
    Not a writing/dictation rule; no correction toward an expected answer.
    """
    def number(word):
        if re.fullmatch(r"0|[1-9][0-9]?|100",word):
            return cardinal_words(int(word))
        m=re.fullmatch(r"([1-9][0-9]?|100)(st|nd|rd|th)",word)
        if m and m[2]==ordinal_suffix(int(m[1])):
            return ordinal_words(int(m[1]))
        return word
    words=(number(word) for word in normalize(text).split())
    return " ".join(_SPOKEN_SPELLINGS.get(word,word) if include_spelling else word for word in words)

_UNAMBIGUOUS_CONTRACTIONS={
    "i'm":"i am","you're":"you are","we're":"we are","they're":"they are",
    "isn't":"is not","aren't":"are not",
}
def spoken_equivalent(text):
    """Only deterministic grammatical equivalences, not fuzzy ASR matching."""
    return " ".join(_UNAMBIGUOUS_CONTRACTIONS.get(word,word) for word in spoken_normalize(text).split())

def written_normalize(text):
    """Preserve spelling, punctuation and case; only normalize whitespace."""
    return " ".join(unicodedata.normalize("NFC",text).split())

def known_number_phrase(text,known):
    value=normalize(text)
    for n in range(101):
        if cardinal_words(n)==value:
            parts=value.split() if 20<n<100 else [value]
            return all(part in known or "number "+part in known for part in parts)
    return False

def elementary_audio(text):
    words=normalize(text).split()
    if not words:
        return False
    if all(re.fullmatch(r"[a-z]",w) for w in words):
        return True
    if len(words)==1 and words[0] in (*_ONES,*_TENS[2:]):
        return True
    if len(words)==2 and ((words[0] in _TENS[2:] and words[1] in _ONES[1:10]) or words==["one","hundred"]):
        return True
    return False

def input_mode(step):
    kind=step["kind"]
    if kind=="study":
        return "acknowledgement"
    if kind in ("listen_choice","read_choice","write","dictation"):
        return "written"
    return "speech"

def route_registry(course):
    """Registry is a contiguous authored prefix per level, not a promotion rule."""
    root=course.package.root/"authoring"/"lessons"
    index=json.loads((root/"index.json").read_bytes())
    if set(index)!={"schema_version","routes"} or index["schema_version"] not in (1,2,3,4) or not isinstance(index["routes"],list):
        raise ValueError("Invalid guided route registry")
    fields={"route_id","level","phase","path"}
    if index["schema_version"]>=2:
        fields.add("requires")
    routes=[]
    for row in index["routes"]:
        permitted=fields|({"extension"} if index["schema_version"]>=3 else set())|({"supplement","addenda","late_addenda"} if index["schema_version"]>=4 else set())
        if not isinstance(row,dict) or not fields<=set(row)<=permitted or not all(isinstance(row[k],str) and row[k] for k in ("route_id","level","phase","path")) or Path(row["path"]).name!=row["path"]:
            raise ValueError("Invalid guided route entry")
        if "extension" in row and (not isinstance(row["extension"],str) or not row["extension"] or Path(row["extension"]).name!=row["extension"] or row["extension"]==row["path"]):
            raise ValueError("Invalid guided route extension")
        if "supplement" in row:
            name=row["supplement"]
            if (not isinstance(name,str) or not name or Path(name).name!=name
                    or name in (row["path"],row.get("extension"))):
                raise ValueError("Invalid guided route supplement")
        if "addenda" in row:
            names=row["addenda"]
            if ("supplement" not in row or not isinstance(names,list) or not names
                    or any(not isinstance(n,str) or not n or Path(n).name!=n for n in names)
                    or len(set(names))!=len(names) or set(names)&{row["path"],row.get("extension"),row["supplement"]}):
                raise ValueError("Invalid guided route addenda")
        if "late_addenda" in row:
            names=row["late_addenda"]
            if (not isinstance(names,list) or not names
                    or any(not isinstance(n,str) or not n or Path(n).name!=n for n in names)
                    or len(set(names))!=len(names)
                    or set(names)&({row["path"],row.get("extension"),row.get("supplement")}|set(row.get("addenda",[])))):
                raise ValueError("Invalid guided late addenda")
        course.phase_outcomes(row["level"],row["phase"])
        routes.append({**row,"requires":row.get("requires")})
    by_phase={(r["level"],r["phase"]):r for r in routes}
    if len(by_phase)!=len(routes) or len({r["route_id"] for r in routes})!=len(routes):
        raise ValueError("Duplicate guided route")
    for row in routes:
        phases=[p["id"] for p in course.trajectory[row["level"]]]
        i=phases.index(row["phase"])
        previous=by_phase.get((row["level"],phases[i-1])) if i else None
        if (i and previous is None) or row["requires"]!=(previous["route_id"] if previous else None):
            raise ValueError("Guided route prerequisite must be the preceding authored phase")
    return by_phase

class LessonPlan:
    def __init__(self,course,level="A0",phase="a0.phase.01"):
        self.course=course
        root=course.package.root/"authoring"/"lessons"
        course.phase_outcomes(level,phase)
        registry=route_registry(course)
        entry=registry.get((level,phase))
        if entry is None:
            raise ValueError("No authored guided route for this level/phase")
        phases=course.trajectory[level]
        i=next(i for i,p in enumerate(phases) if p["id"]==phase)
        self.previous=LessonPlan(course,level,phases[i-1]["id"]) if i else None
        self.next_phase=phases[i+1] if i+1<len(phases) and (level,phases[i+1]["id"]) in registry else None
        raw=(root/entry["path"]).read_bytes()
        # Preserve the original first-route hash. A later route is pinned to
        # its entire prerequisite chain, not only its own JSON.
        # A0 uses the legacy literal backslash-zero delimiter; A1+ authored
        # hashes use a NUL byte. Preserve A0 step and supplement identities.
        separator=bytes((92,48)) if level=="A0" else bytes(1)
        self.digest=hashlib.sha256(self.previous.digest.encode("ascii")+separator+raw if self.previous else raw).hexdigest()
        self.data=json.loads(raw)
        if set(self.data)!={"schema_version","route_id","level","phase","status","lessons"} or self.data["schema_version"] not in (1,2,3) or self.data["status"]!="draft":
            raise ValueError("Invalid guided lesson route")
        self.route_id=self.data["route_id"]
        self.level=self.data["level"]
        self.phase=self.data["phase"]
        if (self.route_id,self.level,self.phase)!=(entry["route_id"],level,phase):
            raise ValueError("Guided route identity mismatch")
        scope=course.phase_outcomes(self.level,self.phase)
        prior_outcomes=frozenset(oid for p in phases[:i] for oid in p['outcomes'])
        self.lessons=list(self.data["lessons"])
        self.base_digest=self.digest
        self.base_step_ids={s["id"] for l in self.lessons for s in l["steps"]}
        base_lesson_count=len(self.lessons)
        if "extension" in entry:
            extension_raw=(root/entry["extension"]).read_bytes()
            extension=json.loads(extension_raw)
            if extension.get("schema_version")==4:
                if __package__:
                    from .guided_templates import compile_extension
                else:
                    from guided_templates import compile_extension
                extension=compile_extension(course,extension)
                # The expanded lesson bytes also pin the compiler/material
                # output. Changes require an explicit progress migration.
                extension_raw+=separator+json.dumps(extension,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
            if set(extension)!={"schema_version","route_id","level","phase","status","lessons"} or extension["schema_version"]!=3 or extension["status"]!="draft" or (extension["route_id"],extension["level"],extension["phase"])!=(self.route_id,level,phase) or not extension["lessons"]:
                raise ValueError("Invalid guided route extension")
            self.lessons.extend(extension["lessons"])
            self.digest=hashlib.sha256(self.base_digest.encode("ascii")+separator+extension_raw).hexdigest()
        # The original digest is the legacy prerequisite-chain identity.
        # Supplements extend only the end of their phase; old per-step and
        # downstream hashes must remain stable. New steps have their own
        # content-pinned digest and the full chain is visible in the audit.
        self.supplement_step_ids=set()
        self.supplement_digest=None
        self.supplement_hashes={}
        self.addendum_digests=[]
        prior_content=self.previous.compatibility_content_digest if self.previous else ""
        self.content_digest=self.digest
        if self.previous and prior_content!=self.previous.digest:
            self.content_digest=hashlib.sha256((prior_content+":"+self.digest).encode("ascii")).hexdigest()
        supplemental_sources=([entry["supplement"]] if "supplement" in entry else [])+entry.get("addenda",[])
        late_sources=entry.get("late_addenda",[])
        # Append to older phases without changing downstream legacy identities.
        for name in supplemental_sources+late_sources:
            if late_sources and name==late_sources[0]:
                self.compatibility_content_digest=self.content_digest
            supplement_raw=(root/name).read_bytes()
            supplement=json.loads(supplement_raw)
            if (set(supplement)!={"schema_version","route_id","level","phase","status","lessons"}
                    or supplement["schema_version"]!=3 or supplement["status"]!="draft"
                    or (supplement["route_id"],supplement["level"],supplement["phase"])!=(self.route_id,level,phase)
                    or not isinstance(supplement["lessons"],list) or not supplement["lessons"]):
                raise ValueError("Invalid guided route supplement")
            digest=hashlib.sha256(self.content_digest.encode("ascii")+separator+supplement_raw).hexdigest()
            self.content_digest=digest
            if self.supplement_digest is None:
                self.supplement_digest=digest
            else:
                self.addendum_digests.append(digest)
            ids={s["id"] for l in supplement["lessons"] for s in l["steps"]}
            if ids & self.supplement_step_ids:
                raise ValueError("Duplicate supplemental step")
            self.supplement_step_ids.update(ids)
            self.supplement_hashes.update({sid:digest for sid in ids})
            self.lessons.extend(supplement["lessons"])
        if not late_sources:
            self.compatibility_content_digest=self.content_digest
        if self.previous and self.previous.content_digest!=self.previous.compatibility_content_digest:
            self.content_digest=hashlib.sha256((self.previous.content_digest+":"+self.content_digest).encode("ascii")).hexdigest()
        self.steps={}
        known=set(self.previous.known) if self.previous else set()
        prefixes=set(self.previous.prefixes) if self.previous else set()
        known_letters=set(self.previous.known_letters) if self.previous else set()
        self.prior_models=list(self.previous.models) if self.previous else []
        self.models=list(self.prior_models)
        lesson_ids=set()
        for lesson_index,lesson in enumerate(self.lessons):
            schema=self.data["schema_version"] if lesson_index<base_lesson_count else 3
            if set(lesson)!={"id","title","intro","goal","outcomes","steps"} or lesson["id"] in lesson_ids or not lesson["steps"] or not set(lesson["outcomes"])<=scope:
                raise ValueError("Invalid guided lesson")
            lesson_ids.add(lesson["id"])
            if not all(isinstance(lesson[k],str) and lesson[k].strip() for k in ("title","intro","goal")):
                raise ValueError("Missing lesson introduction")
            for step in lesson["steps"]:
                if schema==3 and step.get("kind")=="number":
                    if set(step)!={"id","kind","instruction","cue","accept","value"} or not isinstance(step["id"],str) or not step["id"].startswith(lesson["id"]+".") or step["id"] in self.steps or not isinstance(step["instruction"],str) or not step["instruction"].strip() or step["cue"]:
                        raise ValueError("Invalid guided number step")
                    number=cardinal_words(step["value"])
                    if step["accept"]!=[number,"number "+number]:
                        raise ValueError("Invalid cardinal response")
                    parts=number.split() if 20<step["value"]<100 else [number]
                    if any(part not in known and "number "+part not in known for part in parts):
                        raise ValueError("Number composition before modeled components")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                if schema==3 and step.get("kind")=="conversation":
                    if __package__:
                        from .guided_conversation import validate_step
                    else:
                        from guided_conversation import validate_step
                    validate_step(course,self.level,lesson,step,known,normalize,prior_outcomes=prior_outcomes)
                    if step["id"] in self.steps:
                        raise ValueError("Duplicate guided step")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                if schema==3 and step.get("kind") in ("study","listen_choice","read_choice","write","dictation"):
                    self.validate_board_step(step,lesson,known,known_letters)
                    if step["id"] in self.steps:
                        raise ValueError("Duplicate guided step")
                    self.steps[step["id"]]=(lesson,step)
                    continue
                fields={"id","kind","accept","instruction","cue"}
                if schema>=2 and step.get("kind")=="personal":
                    fields.add("example")
                if schema>=2 and "strict_form" in step:
                    fields.add("strict_form")
                    if type(step["strict_form"]) is not bool or step.get("kind") not in ("recall","respond"):
                        raise ValueError("Invalid guided strict form flag")
                if schema>=2 and "reply" in step:
                    fields.add("reply")
                    if step.get("kind")=="model" or not isinstance(step["reply"],str) or not step["reply"].strip():
                        raise ValueError("Invalid authored dialogue reply")
                if "composition" in step:
                    fields.add("composition")
                    if self.level!="A0" or step.get("kind")!="recall":
                        raise ValueError("Composition requires an A0 recall step")
                if set(step)!=fields or step["id"] in self.steps or not step["id"].startswith(lesson["id"]+"."):
                    raise ValueError("Invalid guided step")
                kind=step["kind"]
                accept=step["accept"]
                if kind not in ("model","recall","respond","personal") or not accept or any(not isinstance(a,str) or not a or normalize(a)!=a for a in accept):
                    raise ValueError("Invalid guided response contract")
                if not isinstance(step["instruction"],str) or not step["instruction"].strip() or not isinstance(step["cue"],str):
                    raise ValueError("Missing guided instruction")
                if kind=="model":
                    if len(accept)!=1 or normalize(step["cue"])!=accept[0]:
                        raise ValueError("Model must explicitly present its response")
                    known.add(accept[0])
                    self.models.append(step)
                    # A personal response is allowed only after a modeled
                    # example containing that exact prefix plus a name.
                    for prefix in ("i am","i'm","my name is"):
                        if accept[0].startswith(prefix+" "):
                            prefixes.add(prefix)
                elif kind=="personal":
                    if not set(accept)<=prefixes:
                        raise ValueError("Personal response before modeled example")
                    if schema>=2:
                        example=step["example"]
                        if not isinstance(example,str) or example not in known or not any(example.startswith(prefix+" ") for prefix in accept):
                            raise ValueError("Personal step must reference a complete previously modeled example")
                elif "composition" in step:
                    if __package__:
                        from .guided_composition import validate_composition
                    else:
                        from guided_composition import validate_composition
                    validate_composition(step,self.models)
                elif not set(accept)<=known:
                    raise ValueError("Unintroduced expression in retrieval")
                if kind=="respond" and not step["cue"]:
                    raise ValueError("Missing dialogue cue")
                if kind=="recall" and step["cue"]:
                    raise ValueError("Recall must not reveal the answer")
                # New A0 routes also bound the tutor's language. Familiar
                # answers alone are insufficient if the question is unknown.
                if self.level=="A0" and schema>=2:
                    if kind in ("respond","personal") and step["cue"] and normalize(step["cue"]) not in known:
                        raise ValueError("Unintroduced dialogue cue")
                    if step.get("reply") and normalize(step["reply"]) not in known:
                        raise ValueError("Unintroduced dialogue reply")
                self.steps[step["id"]]=(lesson,step)
        if not self.steps:
            raise ValueError("Empty guided lesson route")
        self.known=frozenset(known)
        self.prefixes=frozenset(prefixes)
        self.known_letters=frozenset(known_letters)
        if __package__:
            from .guided_response_policy import load_rules,validate_rules
        else:
            from guided_response_policy import load_rules,validate_rules
        self.response_aliases,self.reply_corrections=validate_rules(self,load_rules(course.package.root),normalize,spoken_equivalent)

    def step_digest(self,step_id):
        if step_id not in self.steps:
            raise ValueError("Unknown guided step")
        if step_id in self.supplement_step_ids:
            return self.supplement_hashes[step_id]
        return self.base_digest if step_id in self.base_step_ids else self.digest

    def accepts_completion_digest(self,step_id,digest):
        if step_id not in self.steps:
            return False
        return digest==self.step_digest(step_id) or (step_id in self.base_step_ids and digest==self.digest)

    @staticmethod
    def validate_board_step(step,lesson,known,known_letters):
        kind=step["kind"]
        fields={"id","kind","instruction","cue","stimulus","accept","hint"}
        if kind in ("listen_choice","read_choice"):
            fields.add("options")
        if kind=="dictation" and "cue_parts" in step:
            fields.add("cue_parts")
        if set(step)!=fields or not isinstance(step["id"],str) or not step["id"].startswith(lesson["id"]+"."):
            raise ValueError("Invalid guided board step")
        if not all(isinstance(step[k],str) for k in ("instruction","cue","stimulus","hint")) or not step["instruction"].strip() or not step["hint"].strip():
            raise ValueError("Missing guided board instruction")
        accept=step["accept"]
        if not isinstance(accept,list) or not accept or any(not isinstance(a,str) or not a.strip() or a!=written_normalize(a) for a in accept) or len(set(accept))!=len(accept):
            raise ValueError("Invalid written response contract")
        if kind in ("listen_choice","dictation"):
            if not step["cue"].strip() or step["stimulus"]:
                raise ValueError("Audio-only task must hide its stimulus")
        elif not step["stimulus"].strip() or (kind!="study" and step["cue"]):
            raise ValueError("Written task must use a visible stimulus")
        if kind=="study" and step["cue"]:
            letters=normalize(step["cue"]).split()
            if letters and all(re.fullmatch(r"[a-z]",letter) for letter in letters):
                known_letters.update(letters)
            elif not known_number_phrase(step["cue"],known):
                raise ValueError("Study audio must use an elementary modeled sequence")
        if kind=="study" and accept!=["continue"]:
            raise ValueError("Study only records explicit acknowledgement")
        if kind in ("listen_choice","read_choice"):
            options=step["options"]
            if not isinstance(options,list) or not 2<=len(options)<=5 or any(not isinstance(o,str) or not o.strip() or o!=written_normalize(o) for o in options) or len(set(options))!=len(options) or len(accept)!=1 or not set(accept)<=set(options):
                raise ValueError("Invalid guided choice contract")
        if kind in ("listen_choice","dictation"):
            if "cue_parts" in step:
                parts=step["cue_parts"]
                if (not isinstance(parts,list) or not 2<=len(parts)<=6
                        or any(not isinstance(part,str) or normalize(part) not in known for part in parts)
                        or step["cue"]!=" ".join(parts) or len(step["cue"])>300):
                    raise ValueError("Unintroduced or changed part in guided dictation")
                return
            cue=normalize(step["cue"])
            letters=cue.split()
            spelling=bool(letters) and all(letter in known_letters for letter in letters)
            if cue not in known and not spelling and not known_number_phrase(cue,known):
                raise ValueError("Unintroduced guided audio cue")

    def personal_example(self,step):
        models=list(self.prior_models)
        for _,previous in self.steps.values():
            if previous["id"]==step["id"]:
                break
            if previous["kind"]=="model":
                models.append(previous)
        for model in reversed(models):
            if step.get("example") is not None:
                if model["accept"][0]==step["example"]:
                    return model["cue"]
            elif any(model["accept"][0].startswith(prefix+" ") for prefix in step["accept"]):
                return model["cue"]
        raise ValueError("Missing previously taught personal example")
    def matched_answer(self,step,text):
        if step["kind"]=="conversation":
            return None
        if step["kind"] in ("study","listen_choice","read_choice","write","dictation"):
            answer=written_normalize(text)
            return answer if answer in step["accept"] else None
        if step["kind"]=="personal":
            # A prefix alone is not evidence that the complement is a name.
            # Keep the cheap path narrow; ambiguous predicates, uncased ASR
            # and multi-word complements require the semantic tutor instead.
            raw=unicodedata.normalize("NFKC",text).replace("’","'").strip().rstrip(".!")
            for prefix in step["accept"]:
                m=re.fullmatch(re.escape(prefix)+r"\s+([^\s]+)",raw,re.I)
                if m is None:
                    continue
                name=m[1]
                parts=re.split(r"[-']",name)
                if not all(p.isalpha() for p in parts) or not name[0].isupper():
                    continue
                if not all(c.isascii() for c in name):
                    continue
                if name.casefold() in (*_ONES,*_TENS[2:],"hundred","here","there","tired","cold","fine","happy","sad","hungry","thirsty","ready","okay","ok","good","well","not","from","in","at","a","an"):
                    continue
                return prefix
            return None
        canonical=spoken_normalize if step["kind"]=="model" or step.get("strict_form",False) else spoken_equivalent
        value=canonical(text)
        # Preserve the actual surface when both a full and a contracted
        # answer are authored. Other accepted equivalents use the same skill.
        surface=spoken_normalize(text)
        # Только в авторском утверждении об одном предмете It's a/an X
        # эквивалентно It is a/an X. Не разворачиваем it's глобально:
        # в других контекстах это может быть it has.
        if (step.get("composition", {}).get("rule")=="referent"
                and surface.startswith("it's ")):
            value="it is "+surface[5:]
        # В целевых утверждениях о профессии и отрицании he/she's
        # перед известным дополнением означает is. Не обобщаем на he has
        # и не засчитываем другую форму в задании на конкретное сокращение.
        if (not step.get("strict_form")
                and step.get("composition", {}).get("rule") in ("negative_be","occupation")):
            for pronoun in ("he","she"):
                if surface.startswith(pronoun+"'s "):
                    value=pronoun+" is "+surface[len(pronoun)+3:]
        if surface in step["accept"]:
            return surface
        matched=next((answer for answer in step["accept"] if canonical(answer)==value),None)
        if matched is not None:
            return matched
        # Repeating the entire imitation twice or three times is still
        # imitation, not a different answer. Do NOT collapse individual
        # repeated words, accept mixed phrases, or alter spelling tasks.
        if step["kind"]=="model" and value:
            for answer in step["accept"]:
                phrase=canonical(answer)
                if (phrase and not re.fullmatch(r"[a-z](?: [a-z])+",phrase)
                        and value in (" ".join([phrase]*2)," ".join([phrase]*3))):
                    return answer
        return self.response_aliases.get(step["id"],{}).get(value) if not step.get("strict_form") and step["kind"] in ("recall","respond") else None

    def matches(self,step,text):
        return self.matched_answer(step,text) is not None

SCHEMA="""
CREATE TABLE IF NOT EXISTS guided_lesson_steps(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, observed_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_deferred_steps(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, deferred_at TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_step_observations(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, observed_at TEXT NOT NULL,
 source TEXT NOT NULL CHECK(source IN ('speech','written','acknowledgement')),
 observation TEXT NOT NULL CHECK(observation IN ('transcript_match','written_match','acknowledged','rubric_task_fulfilled')),
 assisted INTEGER NOT NULL CHECK(assisted IN (0,1)),
 transcript_reviewed INTEGER CHECK(transcript_reviewed IN (0,1)),
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_flexible_observations(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 step_id TEXT NOT NULL, observed_at TEXT NOT NULL,
 decision TEXT NOT NULL CHECK(decision IN ('form_equivalent','provider_alternative')),
 reviewer TEXT NOT NULL,
 assisted INTEGER NOT NULL CHECK(assisted IN (0,1)),
 transcript_reviewed INTEGER CHECK(transcript_reviewed IN (0,1)),
 PRIMARY KEY(profile,route_id,step_id)
);
CREATE TABLE IF NOT EXISTS guided_skill_observations(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, skill_id TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id,skill_id)
);
CREATE TABLE IF NOT EXISTS guided_conversation_observations(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 rubric_hash TEXT NOT NULL, component_id TEXT NOT NULL,
 PRIMARY KEY(profile,route_id,step_id,component_id)
);
CREATE TABLE IF NOT EXISTS guided_pending_reply(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 PRIMARY KEY(profile,route_id)
);
CREATE TABLE IF NOT EXISTS guided_dialogue_drafts(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 route_hash TEXT NOT NULL, rubric_hash TEXT NOT NULL,
 turn_index INTEGER NOT NULL CHECK(turn_index>=0),
 learner_text TEXT NOT NULL CHECK(length(learner_text) BETWEEN 1 AND 1000),
 assisted INTEGER NOT NULL CHECK(assisted IN (0,1)),
 transcript_reviewed INTEGER CHECK(transcript_reviewed IN (0,1)),
 PRIMARY KEY(profile,route_id,step_id,turn_index)
);
CREATE TABLE IF NOT EXISTS guided_provider_resume(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL, route_hash TEXT NOT NULL,
 PRIMARY KEY(profile,route_id)
);
"""

def scoped_replay_plan(plan,lesson_id):
    """Single-lesson view of a validated route; only for disposable storage."""
    from copy import copy
    lesson=next((x for x in plan.lessons if x["id"]==lesson_id),None)
    if lesson is None:
        raise ValueError("Урок не найден.")
    scoped=copy(plan)
    scoped.lessons=[lesson]
    scoped.steps={s["id"]:plan.steps[s["id"]] for s in lesson["steps"]}
    scoped.previous=None
    scoped.next_phase=None
    return scoped


class LessonPlanner:
    WRITTEN_REHEARSAL_KINDS=frozenset({"recall","respond","personal","number"})

    def __init__(self,store,profile,*,level="A0",phase="a0.phase.01",replay_lesson=None):
        if not isinstance(profile,str) or not profile.strip() or len(profile)>128:
            raise ValueError("Invalid guided learner profile")
        if replay_lesson is not None and not getattr(store,"disposable_replay",False):
            raise ValueError("Replay requires disposable learner storage")
        self.store=store
        self.profile=profile
        self.plan=LessonPlan(store.course,level,phase)
        self.skill_bindings=store.course.guided_skills.bindings.get(self.plan.route_id,{})
        self.conversation_bindings=store.course.guided_skills.conversations.get(self.plan.route_id,{})
        if __package__:
            from .guided_review import GuidedReview, SCHEMA as REVIEW_SCHEMA
            from .guided_adaptation import GuidedAdaptation, SCHEMA as ADAPTATION_SCHEMA
            from .guided_reduction import GuidedReduction, SCHEMA as REDUCTION_SCHEMA
            from .guided_pedagogical_memory import GuidedPedagogicalMemory, SCHEMA as MEMORY_SCHEMA
        else:
            from guided_review import GuidedReview, SCHEMA as REVIEW_SCHEMA
            from guided_adaptation import GuidedAdaptation, SCHEMA as ADAPTATION_SCHEMA
            from guided_reduction import GuidedReduction, SCHEMA as REDUCTION_SCHEMA
            from guided_pedagogical_memory import GuidedPedagogicalMemory, SCHEMA as MEMORY_SCHEMA
        self.review=GuidedReview(self)
        self.adaptation=GuidedAdaptation(self)
        self.reduction=GuidedReduction(self)
        self.pedagogical_memory=GuidedPedagogicalMemory(self)
        with store._connection() as db:
            db.executescript(SCHEMA+REVIEW_SCHEMA+ADAPTATION_SCHEMA+REDUCTION_SCHEMA+MEMORY_SCHEMA)
        # Policy constructors above see the original validated route. Replay
        # scopes only the session view, never writes fabricated prerequisites.
        if replay_lesson is not None:
            self.plan=scoped_replay_plan(self.plan,replay_lesson)
        self.completed()  # reject incompatible saved route rather than resetting it
    @staticmethod
    def _can_defer_kind(step):
        # Never bypass a teaching/model step. A later lesson must still
        # wait for ALL steps of the current lesson.
        return step["kind"] in {"recall","respond","personal","number",
                                "listen_choice","read_choice","write","dictation","conversation"}

    def _route_state(self,db,plan):
        rows=list(db.execute("""
            SELECT step_id,route_hash,'done' AS state FROM guided_lesson_steps
            WHERE profile=? AND route_id=?
            UNION ALL
            SELECT step_id,route_hash,'deferred' AS state FROM guided_deferred_steps
            WHERE profile=? AND route_id=?
            """,(self.profile,plan.route_id,self.profile,plan.route_id)))
        if any(not plan.accepts_completion_digest(r["step_id"],r["route_hash"]) for r in rows):
            raise ValueError("Guided route changed; explicit migration required")
        done={r["step_id"] for r in rows if r["state"]=="done"}
        deferred={r["step_id"] for r in rows if r["state"]=="deferred"}
        reduced=self.reduction.validate_rows(db,plan)
        if reduced & (done|deferred):
            raise ValueError("Reduced step cannot have another completion state")
        done|=reduced
        if done & deferred:
            raise ValueError("Completed step cannot remain deferred")
        if any(not self._can_defer_kind(plan.steps[sid][1]) for sid in deferred):
            raise ValueError("Teaching step cannot be deferred")
        covered=done|deferred
        order=list(plan.steps)
        if covered!=set(order[:len(covered)]):
            raise ValueError("Guided lesson history is not a contiguous prefix")
        # Only the first unfinished lesson may contain deferred work;
        # no work in a subsequent lesson may precede its completion.
        unfinished=False
        for lesson in plan.lessons:
            ids={step["id"] for step in lesson["steps"]}
            if unfinished and ids & covered:
                raise ValueError("Progress crossed an unfinished lesson")
            if not ids<=done:
                unfinished=True
        return done,deferred

    def _completed_for(self,db,plan):
        return self._route_state(db,plan)[0]

    def _state(self,db):
        previous=self.plan.previous
        while previous is not None:
            done=self._completed_for(db,previous)
            if len(done)!=len(previous.steps) or self._pending_reply(db,done,previous):
                raise ValueError("Guided prerequisite route is incomplete")
            previous=previous.previous
        return self._route_state(db,self.plan)

    def _completed(self,db):
        return self._state(db)[0]

    def completed(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._completed(db)

    def deferred(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._state(db)[1]

    def _next(self,done,deferred):
        for lesson in self.plan.lessons:
            pending=[s for s in lesson["steps"] if s["id"] not in done]
            if not pending:
                continue
            fresh=[s for s in pending if s["id"] not in deferred]
            step=fresh[0] if fresh else pending[0]
            return {"action":"guided_step","lesson":lesson,"step":step,
                    "lesson_completed_steps":len(lesson["steps"])-len(pending),
                    "lesson_total_steps":len(lesson["steps"]),
                    "completed_steps":len(done),"total_steps":len(self.plan.steps),
                    "deferred_steps":len(deferred),"revisiting_deferred":step["id"] in deferred,
                    "can_defer":len(fresh)>1 and self._can_defer_kind(step)}
        return {"action":"guided_route_complete","completed_steps":len(done),"total_steps":len(self.plan.steps),
                "next_phase":self.plan.next_phase["id"] if self.plan.next_phase else None,
                "next_phase_title":self.plan.next_phase["title"] if self.plan.next_phase else None,
                "deferred_steps":0}

    def next(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._next(*self._state(db))

    def _pending_step(self,db,step_id):
        done,deferred=self._state(db)
        if self._pending_reply(db,done):
            raise ValueError("An authored tutor reply is pending")
        action=self._next(done,deferred)
        if action["action"]!="guided_step" or action["step"]["id"]!=step_id:
            raise ValueError("Guided step is not the next pending step")
        return action["step"]

    def defer(self,step_id):
        """Postpone eligible practice to the end of the SAME lesson.

        Explicit action only. Deferred work is not completion, and cannot
        be postponed again once the lesson reaches its recovery queue.
        """
        with self.store._transaction() as db:
            done,deferred=self._state(db)
            if self._pending_reply(db,done):
                raise ValueError("An authored tutor reply is pending")
            action=self._next(done,deferred)
            if action["action"]!="guided_step" or action["step"]["id"]!=step_id:
                raise ValueError("Guided step is not the next pending step")
            if not action["can_defer"]:
                return False
            digest=self.plan.step_digest(step_id)
            db.execute("INSERT INTO guided_deferred_steps VALUES (?,?,?,?,?)",
                       (self.profile,self.plan.route_id,digest,step_id,self.store._now().isoformat()))
            self._clear_provider_resume(db,step_id)
            return True

    def remember_provider_failure(self,step_id):
        """Pin the pending exercise across sessions, without storing learner input."""
        with self.store._transaction() as db:
            action=self._next(*self._state(db))
            if action["action"]!="guided_step" or action["step"]["id"]!=step_id:
                return
            digest=self.plan.step_digest(step_id)
            db.execute("INSERT INTO guided_provider_resume VALUES (?,?,?,?) "
                       "ON CONFLICT(profile,route_id) DO UPDATE SET step_id=excluded.step_id, "
                       "route_hash=excluded.route_hash",(self.profile,self.plan.route_id,step_id,digest))

    def _provider_resume_matches(self,db,step_id):
        row=db.execute("SELECT step_id,route_hash FROM guided_provider_resume WHERE profile=? AND route_id=?",
                       (self.profile,self.plan.route_id)).fetchone()
        if row is None or row["step_id"]!=step_id:
            return False
        expected=self.plan.step_digest(step_id)
        if row["route_hash"]!=expected:
            raise ValueError("Invalid provider resume step")
        return True

    def _clear_provider_resume(self,db,step_id):
        db.execute("DELETE FROM guided_provider_resume WHERE profile=? AND route_id=? AND step_id=?",
                   (self.profile,self.plan.route_id,step_id))

    @staticmethod
    def _reply_text(plan,step_id):
        step=plan.steps[step_id][1]
        return step.get("closing") if step["kind"]=="conversation" else plan.reply_corrections.get(step_id,step.get("reply"))

    def _pending_reply(self,db,done,plan=None):
        plan=self.plan if plan is None else plan
        row=db.execute("SELECT step_id,route_hash FROM guided_pending_reply WHERE profile=? AND route_id=?",
                       (self.profile,plan.route_id)).fetchone()
        if row is None:
            return None
        step_id=row["step_id"]
        expected=plan.step_digest(step_id)
        text=self._reply_text(plan,step_id) if step_id in done else None
        if row["route_hash"]!=expected or not text:
            raise ValueError("Invalid pending tutor reply")
        return {"step_id":step_id,"text":text}

    def pending_reply(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            return self._pending_reply(db,self._completed(db))

    def acknowledge_reply(self,step_id):
        with self.store._transaction() as db:
            pending=self._pending_reply(db,self._completed(db))
            if pending is None or pending["step_id"]!=step_id:
                return False
            db.execute("DELETE FROM guided_pending_reply WHERE profile=? AND route_id=?",
                       (self.profile,self.plan.route_id))
            return True

    def _record_step(self,db,step_id,*,source,observation,assisted,transcript_reviewed=None,queue_reply=False):
        assisted=self.pedagogical_memory.consume(db,step_id,assisted)
        now=self.store._now().isoformat()
        digest=self.plan.step_digest(step_id)
        db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                   (self.profile,self.plan.route_id,digest,step_id,now))
        db.execute("DELETE FROM guided_deferred_steps WHERE profile=? AND route_id=? AND step_id=?",
                   (self.profile,self.plan.route_id,step_id))
        self._clear_provider_resume(db,step_id)
        db.execute("INSERT INTO guided_step_observations VALUES (?,?,?,?,?,?,?,?,?)",
                   (self.profile,self.plan.route_id,digest,step_id,now,source,observation,
                    int(assisted),None if transcript_reviewed is None else int(transcript_reviewed)))
        self.adaptation.record_form_completion_in(db,step_id,source=source,assisted=assisted,
                                                 transcript_reviewed=transcript_reviewed)
        if queue_reply and self._reply_text(self.plan,step_id):
            db.execute("INSERT INTO guided_pending_reply VALUES (?,?,?,?)",
                       (self.profile,self.plan.route_id,step_id,digest))

    def _record_skills(self,db,step_id,answer):
        binding=self.skill_bindings.get(step_id)
        if binding:
            db.executemany("INSERT INTO guided_skill_observations VALUES (?,?,?,?,?)",
                [(self.profile,self.plan.route_id,step_id,binding.fingerprint,skill_id)
                 for skill_id in binding.variants[answer]])

    @staticmethod
    def _observation_flags(source,assisted,transcript_reviewed):
        if type(assisted) is not bool or transcript_reviewed is not None and type(transcript_reviewed) is not bool:
            raise ValueError("Explicit observation flags required")
        if source!="speech" and transcript_reviewed is not None:
            raise ValueError("Transcript review applies only to speech")

    def observe(self,step_id,*,transcript,confirmed,source="speech",assisted=False,
                transcript_reviewed=None,queue_reply=False):
        # Caller must obtain actual confirmed input in the requested modality.
        # A usable transcript is not necessarily a human-reviewed transcript.
        self._observation_flags(source,assisted,transcript_reviewed)
        if type(confirmed) is not bool or not confirmed or not isinstance(transcript,str) or not transcript.strip() or len(transcript)>1000:
            return False
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            answer=self.plan.matched_answer(step,transcript)
            if source!=input_mode(step) or answer is None:
                return False
            observation={"speech":"transcript_match","written":"written_match","acknowledgement":"acknowledged"}[source]
            self._record_step(db,step_id,source=source,observation=observation,assisted=assisted,
                              transcript_reviewed=transcript_reviewed,queue_reply=queue_reply)
            self._record_skills(db,step_id,answer)
        return True

    def observe_flexible(self,step_id,*,transcript,confirmed,assisted,
                         transcript_reviewed,decision,reviewer="",verdict=None,queue_reply=True):
        """Provisional route completion, distinct from exact skill evidence.

        No raw transcript persisted; no fabricated lexical/phoneme/skill
        observation. Provider alternatives require an explicitly reviewed
        actual transcript and a validated decision bound to that transcript.
        """
        if __package__:
            from .guided_tutor import equivalent_model,form_focused,flexible_response,fixed_age_conflict
            from .guided_self_repair import retracted_act_conflict
            from .tutor_scope import input_issue
        else:
            from guided_tutor import equivalent_model,form_focused,flexible_response,fixed_age_conflict
            from guided_self_repair import retracted_act_conflict
            from tutor_scope import input_issue
        self._observation_flags("speech",assisted,transcript_reviewed)
        if confirmed is not True or not isinstance(transcript,str) or not transcript.strip() or len(transcript)>1000:
            return False
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            if self.plan.matches(step,transcript) or form_focused(step):
                return False
            if decision=="form_equivalent":
                if not equivalent_model(step,transcript):
                    return False
                reviewer="deterministic:form-equivalence-v1"
            elif decision=="provider_alternative":
                if (not flexible_response(step) or transcript_reviewed is not True
                        or not isinstance(verdict,dict) or verdict.get("action")!="accept"
                        or verdict.get("evidence")!=transcript or not reviewer
                        or re.search(r"[а-яё]",transcript,re.I)
                        or input_issue(transcript) is not None
                        or fixed_age_conflict(step,transcript) is not None
                        or retracted_act_conflict(step,transcript) is not None):
                    return False
            else:
                return False
            assisted=self.pedagogical_memory.consume(db,step_id,assisted)
            now=self.store._now().isoformat()
            digest=self.plan.step_digest(step_id)
            db.execute("INSERT INTO guided_lesson_steps VALUES (?,?,?,?,?)",
                       (self.profile,self.plan.route_id,digest,step_id,now))
            db.execute("DELETE FROM guided_deferred_steps WHERE profile=? AND route_id=? AND step_id=?",
                       (self.profile,self.plan.route_id,step_id))
            self._clear_provider_resume(db,step_id)
            db.execute("INSERT INTO guided_flexible_observations VALUES (?,?,?,?,?,?,?,?,?)",
                       (self.profile,self.plan.route_id,digest,step_id,now,decision,reviewer,int(assisted),
                        None if transcript_reviewed is None else int(transcript_reviewed)))
            if queue_reply and self._reply_text(self.plan,step_id):
                db.execute("INSERT INTO guided_pending_reply VALUES (?,?,?,?)",
                           (self.profile,self.plan.route_id,step_id,digest))
        return True

    def acknowledge_model(self,step_id):
        """Record learner acknowledgement of an already presented model."""
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            if step["kind"]!="model":
                raise ValueError("Only a model can be acknowledged without a speech response")
            self._record_step(db,step_id,source="acknowledgement",observation="acknowledged",assisted=False)
            self._record_skills(db,step_id,step["accept"][0])

    def acknowledge_phonetic(self,step_id):
        """Participation only: do not record a matched answer or skill result."""
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            binding=self.skill_bindings.get(step_id)
            if step["kind"] not in ("model","recall") or binding is None or binding.mode!="phonetic_rehearsal":
                raise ValueError("Not a phonetic rehearsal")
            self._record_step(db,step_id,source="acknowledgement",observation="acknowledged",assisted=False)

    def can_rehearse_in_writing(self,step):
        return (step["kind"] in self.WRITTEN_REHEARSAL_KINDS
                and "written_response" in getattr(self.store,"capabilities",()))

    def observe_written_rehearsal(self,step_id,text,*,assisted=False):
        """Allow access to prepared practice when speech capture is unusable."""
        self._observation_flags("written",assisted,None)
        if not isinstance(text,str) or not text.strip() or len(text)>1000:
            return False
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            if not self.can_rehearse_in_writing(step):
                raise ValueError("Written rehearsal unavailable for this step")
            if any(char.isdecimal() for char in text):
                return False
            answer=self.plan.matched_answer(step,text)
            if answer is None:
                return False
            self._record_step(db,step_id,source="written",observation="written_match",assisted=assisted,
                              queue_reply=True)
            self._record_skills(db,step_id,answer)
        return True

    def _dialogue_draft(self,db,step):
        """Read a local, incomplete fixed-cue dialogue; never export its text."""
        rows=[dict(r) for r in db.execute(
            "SELECT route_hash,rubric_hash,turn_index,learner_text,assisted,transcript_reviewed "
            "FROM guided_dialogue_drafts WHERE profile=? AND route_id=? AND step_id=? ORDER BY turn_index",
            (self.profile,self.plan.route_id,step["id"]))]
        binding=self.conversation_bindings.get(step["id"])
        if rows and (not step.get("cues") or binding is None or len(rows)>len(step["cues"])):
            raise ValueError("Invalid pending dialogue")
        for index,row in enumerate(rows):
            if (row["turn_index"]!=index or row["route_hash"]!=self.plan.step_digest(step["id"])
                    or row["rubric_hash"]!=binding.fingerprint
                    or not row["learner_text"].strip()):
                raise ValueError("Pending dialogue contract changed; explicit migration required")
        return rows

    @staticmethod
    def _draft_history(step,rows):
        turns=[]
        for index,row in enumerate(rows):
            turns.extend(({"role":"interlocutor","text":step["cues"][index]},
                          {"role":"learner","text":row["learner_text"],"confirmed":True}))
        return turns

    def dialogue_draft(self,step_id):
        with self.store._connection() as db:
            db.execute("BEGIN")
            step=self._pending_step(db,step_id)
            if step["kind"]!="conversation":
                raise ValueError("Expected a guided conversation step")
            rows=self._dialogue_draft(db,step)
            return {"turns":self._draft_history(step,rows),
                    "reviews":[None if r["transcript_reviewed"] is None else bool(r["transcript_reviewed"]) for r in rows],
                    "assisted":any(r["assisted"] for r in rows)}

    def save_dialogue_turn(self,step_id,index,*,cue,text,confirmed,assisted=False,transcript_reviewed=None):
        """Store only a confirmed learner turn; no raw audio or model output."""
        self._observation_flags("speech",assisted,transcript_reviewed)
        if (confirmed is not True or type(index) is not int or index<0
                or not isinstance(text,str) or not text.strip() or len(text)>1000):
            raise ValueError("Confirmed dialogue turn required")
        with self.store._transaction() as db:
            step=self._pending_step(db,step_id)
            binding=self.conversation_bindings.get(step_id)
            if (step["kind"]!="conversation" or not step.get("cues") or binding is None
                    or index>=len(step["cues"]) or cue!=step["cues"][index]):
                raise ValueError("Invalid fixed dialogue turn")
            rows=self._dialogue_draft(db,step)
            if index!=len(rows):
                raise ValueError("Stale dialogue turn; resume saved conversation")
            db.execute("INSERT INTO guided_dialogue_drafts VALUES (?,?,?,?,?,?,?,?,?)",
                (self.profile,self.plan.route_id,step_id,self.plan.step_digest(step_id),binding.fingerprint,
                 index,text,int(assisted),None if transcript_reviewed is None else int(transcript_reviewed)))

    def _trim_dialogue_draft(self,db,step_id,keep=0):
        db.execute("DELETE FROM guided_dialogue_drafts WHERE profile=? AND route_id=? AND step_id=? AND turn_index>=?",
                   (self.profile,self.plan.route_id,step_id,keep))

    def observe_conversation(self,step_id,*,turns,evaluate,assisted=False,transcript_reviewed=None,queue_reply=False):
        # The provider is not allowed to select a route, step, or DB write.
        # Grade outside the write transaction; check the same pending step
        # again before accepting its formative observation.
        self._observation_flags("speech",assisted,transcript_reviewed)
        if __package__:
            from .guided_conversation import grade_conversation
        else:
            from guided_conversation import grade_conversation
        with self.store._connection() as db:
            db.execute("BEGIN")
            step=self._pending_step(db,step_id)
            if step["kind"]!="conversation":
                raise ValueError("Expected a guided conversation step")
            draft=self._dialogue_draft(db,step)
            if draft:
                if turns!=self._draft_history(step,draft):
                    raise ValueError("Dialogue differs from confirmed draft")
                assisted=assisted or any(r["assisted"] for r in draft)
                flags=[r["transcript_reviewed"] for r in draft]
                transcript_reviewed=False if 0 in flags else True if all(v==1 for v in flags) else None
        binding=self.conversation_bindings.get(step_id)
        components=binding.components if binding else ()
        result=grade_conversation(self.store,step,turns,evaluate,level=self.plan.level,components=components)
        if result["accepted"] or draft and result.get("evaluation_status") in ("evaluated","uncertain"):
            with self.store._transaction() as db:
                current=self._pending_step(db,step_id)
                if self._dialogue_draft(db,current)!=draft:
                    raise ValueError("Dialogue changed during evaluation")
                self.pedagogical_memory.record_dialogue_in(db,step_id,result,transcript_reviewed)
                if result["accepted"]:
                    self._record_step(db,step_id,source="speech",observation="rubric_task_fulfilled",
                                      assisted=assisted,transcript_reviewed=transcript_reviewed,queue_reply=queue_reply)
                    if binding:
                        db.executemany("INSERT INTO guided_conversation_observations VALUES (?,?,?,?,?)",
                            [(self.profile,self.plan.route_id,step_id,binding.fingerprint,component.id)
                             for component in components])
                    self._trim_dialogue_draft(db,step_id)
                elif draft:
                    # Rehearse from the first missing component's turn. The
                    # prefix is provisional, not completion or mastery.
                    # A semantic uncertainty needs a neutral clarification,
                    # not a negative observation or a hint. Invalid provider
                    # evidence takes the other path: keep the complete draft.
                    missing=[c.turn-1 for c in components if result["ratings"].get(c.id)!="demonstrated"]
                    keep=min(missing,default=0)
                    self._trim_dialogue_draft(db,step_id,keep)
                    result["resume_turn"]=keep+1
        return result

    def _observations(self,db,done,plan=None):
        plan=self.plan if plan is None else plan
        rows=[dict(r) for r in db.execute(
            "SELECT step_id,route_hash,observed_at,source,observation,assisted,transcript_reviewed "
            "FROM guided_step_observations WHERE profile=? AND route_id=? ORDER BY observed_at,rowid",
            (self.profile,plan.route_id))]
        for row in rows:
            sid=row["step_id"]
            expected=plan.step_digest(sid)
            if sid not in done or row["route_hash"]!=expected:
                raise ValueError("Invalid guided observation linkage")
            step=plan.steps[sid][1]
            binding=self.store.course.guided_skills.bindings.get(plan.route_id,{}).get(sid)
            rehearsal=step["kind"] in ("model","recall") and binding is not None and binding.mode=="phonetic_rehearsal"
            source=("acknowledgement" if (step["kind"]=="model" or rehearsal) and row["source"]=="acknowledgement"
                    else input_mode(step))
            if row["source"]=="written" and step["kind"] in self.WRITTEN_REHEARSAL_KINDS:
                source="written"
            observation=("rubric_task_fulfilled" if step["kind"]=="conversation" else
                         {"speech":"transcript_match","written":"written_match","acknowledgement":"acknowledged"}[source])
            if row["source"]!=source or row["observation"]!=observation:
                raise ValueError("Invalid guided observation modality")
            if source!="speech" and row["transcript_reviewed"] is not None:
                raise ValueError("Unexpected transcript review")
        flexible=[dict(r) for r in db.execute(
            "SELECT step_id,route_hash,observed_at,decision,reviewer,assisted,transcript_reviewed "
            "FROM guided_flexible_observations WHERE profile=? AND route_id=? ORDER BY observed_at,rowid",
            (self.profile,plan.route_id))]
        if __package__:
            from .guided_tutor import flexible_response,form_focused
        else:
            from guided_tutor import flexible_response,form_focused
        seen={r["step_id"] for r in rows}
        for row in flexible:
            sid=row["step_id"]
            if sid not in done or sid in seen or row["route_hash"]!=plan.step_digest(sid):
                raise ValueError("Invalid flexible observation linkage")
            step=plan.steps[sid][1]
            if (form_focused(step) or
                    (row["decision"]=="form_equivalent" and (step["kind"]!="model" or row["reviewer"]!="deterministic:form-equivalence-v1")) or
                    (row["decision"]=="provider_alternative" and (not flexible_response(step) or row["transcript_reviewed"]!=1))):
                raise ValueError("Invalid flexible observation contract")
            row["source"]="speech"
            row["observation"]="flexible_practice"
            rows.append(row)
        return sorted(rows,key=lambda row:row["observed_at"])

    def observations(self):
        """Read only typed formative observations, never infer missing history."""
        with self.store._connection() as db:
            db.execute("BEGIN")
            done,_=self._state(db)
            return self._observations(db,done)

    def vocabulary_observations(self):
        """Read model and typed cardinal exposure from one consistent snapshot."""
        with self.store._connection() as db:
            db.execute("BEGIN")
            done,_=self._state(db)
            observations=self._observations(db,done)
            cardinal=[]
            if self.plan.level=="A0":
                if __package__:
                    from .guided_recipe_skills import cardinal_exposure_snapshot
                else:
                    from guided_recipe_skills import cardinal_exposure_snapshot
                cardinal=cardinal_exposure_snapshot(self.store.course,
                    self._skill_observations(db,observations))
            return observations,cardinal

    def _skill_observations(self,db,observations,plan=None):
        plan=self.plan if plan is None else plan
        bindings=self.store.course.guided_skills.bindings.get(plan.route_id,{})
        by_step={row["step_id"]:row for row in observations}
        recorded={}
        for row in db.execute(
                "SELECT step_id,binding_hash,skill_id FROM guided_skill_observations "
                "WHERE profile=? AND route_id=? ORDER BY step_id,skill_id",
                (self.profile,plan.route_id)):
            step_id=row["step_id"]
            binding=bindings.get(step_id)
            if step_id not in by_step or binding is None or row["binding_hash"]!=binding.fingerprint:
                raise ValueError("Guided skill binding changed or observation is missing")
            recorded.setdefault(step_id,set()).add(row["skill_id"])
        result=[]
        for row in observations:
            step_id=row["step_id"]
            if step_id not in recorded:
                continue  # Older observations contain no evidence of the selected variant.
            binding=bindings[step_id]
            skills=recorded[step_id]
            if not any(skills==set(variant) for variant in binding.variants.values()):
                raise ValueError("Invalid observed guided skill variant")
            mode=("model_presentation" if row["source"]=="acknowledgement" and plan.steps[step_id][1]["kind"]=="model"
                  else binding.mode)
            if row["source"]=="written" and input_mode(plan.steps[step_id][1])=="speech":
                mode="written_rehearsal"
            result.extend({"skill_id":sid,"step_id":step_id,"route_id":plan.route_id,
                           "observed_at":row["observed_at"],"mode":mode,"evidence":binding.evidence,
                           "source":row["source"],
                           "assisted":bool(row["assisted"]),"transcript_reviewed":row["transcript_reviewed"],
                           "independent_mastery":False,"acoustic_evidence":False}
                          for sid in sorted(skills))
        return result

    def history_snapshot(self):
        with self.store._connection() as db:
            db.execute("BEGIN")
            done,deferred=self._state(db)
            observations=self._observations(db,done)
            reduced=self.reduction.validate_rows(db,self.plan)
            progress=self._progress(done,deferred,observations,reduced)
            pending=self._pending_reply(db,done)
            progress["pending_tutor_reply"]=pending is not None
            progress["pending_tutor_reply_step_id"]=pending["step_id"] if pending else None
            return (progress,observations,
                    self._skill_observations(db,observations),self._conversation_observations(db,observations))

    def _conversation_observations(self,db,observations):
        complete={row["step_id"]:row for row in observations if row["observation"]=="rubric_task_fulfilled"}
        recorded={}
        for row in db.execute(
                "SELECT step_id,rubric_hash,component_id FROM guided_conversation_observations "
                "WHERE profile=? AND route_id=? ORDER BY step_id,component_id",(self.profile,self.plan.route_id)):
            step_id=row["step_id"]
            binding=self.conversation_bindings.get(step_id)
            if step_id not in complete or binding is None or row["rubric_hash"]!=binding.fingerprint:
                raise ValueError("Guided conversation rubric changed or observation is missing")
            recorded.setdefault(step_id,set()).add(row["component_id"])
        result=[]
        for step_id,ids in recorded.items():
            components=self.conversation_bindings[step_id].components
            if ids!={c.id for c in components}:
                raise ValueError("Incomplete saved conversation component evidence")
            row=complete[step_id]
            result.extend({"route_id":self.plan.route_id,"step_id":step_id,"component_id":c.id,
                           "learner_turn":c.turn,"observed_at":row["observed_at"],
                           "assisted":bool(row["assisted"]),"transcript_reviewed":row["transcript_reviewed"],
                           "evidence":"formative_task_fulfilment"}
                          for c in components)
        return result

    def _progress(self,done,deferred,observations,reduced=()):
        return {"route_id":self.plan.route_id,"level":self.plan.level,"phase":self.plan.phase,
                "completed_steps":len(done),"total_steps":len(self.plan.steps),
                "deferred_steps":len(deferred),
                "typed_observations":len(observations),
                "flexible_practice_observations":sum(r["observation"]=="flexible_practice" for r in observations),
                "adaptively_reduced_steps":len(reduced),
                "legacy_completion_without_observation":len(done)-len(observations)-len(reduced),
                "assisted_observations":sum(r["assisted"] for r in observations),
                "human_reviewed_transcripts":sum(r["transcript_reviewed"]==1 for r in observations),
                "acoustic_evidence":0,"mastery_status":"not_validated"}

    def progress_snapshot(self):
        return self.history_snapshot()[0]


def select_guided_phase(store,profile,level="A0"):
    """Resume the first unfinished authored phase, never infer level mastery.

    If the authored prefix is complete, return its last phase so the client
    can show a completed-route summary rather than launch a random exercise.
    """
    course=store.course
    registry=route_registry(course)
    if level not in course.trajectory:
        raise ValueError("Unknown level")
    last=None
    for phase in course.trajectory[level]:
        pid=phase["id"]
        if (level,pid) not in registry:
            break
        planner=LessonPlanner(store,profile,level=level,phase=pid)
        last=pid
        if planner.pending_reply() or planner.next()["action"]!="guided_route_complete":
            return pid
    if last is None:
        raise ValueError("No authored guided route for this level")
    return last
