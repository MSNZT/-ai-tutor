"""Typed evidence compiled from pinned number and letter lesson templates."""
import re

if __package__:
    from .guided_templates import cardinal_senses
    from .lesson_planner import cardinal_words, normalize
else:
    from guided_templates import cardinal_senses
    from lesson_planner import cardinal_words, normalize


OUTCOME = "en.a0.lexis.02.o01"
COMPOSITION = "skill.a0.cardinal.tens_units"


def letter_skill(letter):
    return "skill.a0.letter_name."+letter.lower()


def number_bindings(course, lessons):
    senses = cardinal_senses(course)
    canonical = {cardinal_words(n): n for n in senses}
    definitions = {}
    bindings = {}

    def atomic(n):
        sense = senses[n]
        if normalize(sense["expression"]) != cardinal_words(n):
            raise ValueError("Cardinal skill changed its authored form")
        definitions[sense["id"]] = ("cardinal", OUTCOME, sense["expression"], ())
        return sense["id"]

    def used(n):
        if 20 < n < 100 and n % 10:
            definitions[COMPOSITION] = ("construction", OUTCOME, "Составить число из десятка и единицы", ())
            return [COMPOSITION, atomic(n-n % 10), atomic(n % 10)]
        return [atomic(n)]

    for lesson in lessons:
        if OUTCOME not in lesson["outcomes"]:
            raise ValueError("Cardinal bindings outside their objective")
        for step in lesson["steps"]:
            kind = step["kind"]
            mode = "spoken_production"
            if kind == "study":
                mode = "written_reception"
                numbers = []
                for line in step["stimulus"].splitlines():
                    value, sep, word = line.partition(" — ")
                    if not sep or not value.isascii() or not value.isdecimal():
                        raise ValueError("Invalid cardinal evidence table")
                    n = int(value)
                    if n not in senses or word != senses[n]["expression"]:
                        raise ValueError("Invalid cardinal evidence table entry")
                    numbers.append(n)
                # Atomic models precede the examples in the table. Mark the
                # composition rule as introduced, even when the example uses
                # earlier units. Those units keep their original observations.
                atomic_values = {n for n in numbers if n <= 20 or n % 10 == 0}
                parts = {skill for n in numbers for skill in used(n)}
                bound = {atomic(n) for n in atomic_values}
                context = sorted(parts - bound - {COMPOSITION})
                skills = sorted(bound | (parts & {COMPOSITION}))
            elif kind in ("listen_choice", "number", "model", "recall"):
                if kind == "listen_choice":
                    mode = "synthesized_listening"
                    n = canonical.get(normalize(step["cue"]))
                    if n is None or step["accept"] != [str(n)]:
                        raise ValueError("Cardinal listening evidence disagrees with choice")
                else:
                    n = canonical.get(step["accept"][0].removeprefix("number "))
                    if n is None or any(a not in (cardinal_words(n),"number "+cardinal_words(n))
                                        for a in step["accept"]):
                        raise ValueError("Cardinal evidence disagrees with spoken form")
                skills = used(n)
                context = []
            else:
                raise ValueError("Unsupported cardinal evidence step")
            bindings[step["id"]] = {"step":step["id"], "mode":mode,
                                    "variants":{answer:skills for answer in step["accept"]},
                                    "context":context}
    return definitions, bindings


def letter_bindings(course, lessons):
    alphabet = {row["letter"] for row in course.lesson(OUTCOME)["alphabet_reference"]}
    definitions = {}
    bindings = {}
    for lesson in lessons:
        if OUTCOME not in lesson["outcomes"] or lesson["steps"][0]["kind"] != "study":
            raise ValueError("Letter bindings outside their objective")
        for step in lesson["steps"]:
            letters = step["cue"].split(", ")
            if not all(re.fullmatch(r"[A-Z]", letter) for letter in letters) or not set(letters) <= alphabet:
                raise ValueError("Invalid letter evidence cue")
            if step["kind"] == "study":
                if step["stimulus"].split() != letters:
                    raise ValueError("Letter evidence table differs from audio")
                for letter in letters:
                    definitions[letter_skill(letter)] = ("letter_name", OUTCOME, letter, ())
                context = []
            elif step["kind"] == "listen_choice" and step["accept"] == letters and len(letters) == 1:
                context = [letter_skill(letter) for letter in step["options"]]
            else:
                raise ValueError("Unsupported letter evidence step")
            bindings[step["id"]] = {"step":step["id"], "mode":"synthesized_listening",
                                    "variants":{answer:[letter_skill(letter) for letter in letters]
                                                for answer in step["accept"]},
                                    "context":context}
    return definitions, bindings


def cardinal_exposure_snapshot(course, observations):
    """Only recorded atomic teaching evidence, never inferred compound mastery."""
    skills=course.guided_skills.skills
    result={}
    for row in observations:
        sid=row["skill_id"]
        skill=skills.get(sid)
        if row["evidence"]!="exposure" or not skill or skill.kind!="cardinal":
            continue
        target=course.targets.get(sid)
        if not target or target["sense_id"]!=sid or target["level"]!="A0":
            continue
        item=result.setdefault(sid,{"target":sid,"exposure_steps":[],
            "last_exposure_at":None,"status":"cardinal_exposure_only","independent_mastery":False})
        item["exposure_steps"].append(row["step_id"])
        stamp=row["observed_at"]
        item["last_exposure_at"]=max(stamp,item["last_exposure_at"] or stamp)
    return sorted(result.values(),key=lambda x:x["target"])
