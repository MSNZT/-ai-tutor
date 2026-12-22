"""Optional immediate A0 lexical retrieval, separate from delayed evidence.

One reviewed cloze per presented sense. No provider, database write, grade,
or completion is implied by using these cards. The private key remains on
the trusted runtime; a correct response only confirms this controlled task.
"""
import hashlib
import json
import re
from typing import NamedTuple
if __package__:
    from .lesson_planner import normalize
    from .validate import read,load
else:
    from lesson_planner import normalize
    from validate import read,load


class PackCard(NamedTuple):
    task: str
    sense: str
    prompt: str
    reference: str
    filled: str
    written_only: bool


def has_phrase(text,phrase):
    return " "+normalize(phrase)+" " in " "+normalize(text)+" "


def split_prompt(prompt):
    match=re.fullmatch(r"Заполни пропуск по смыслу \((.+?)\)\. (.+)",prompt)
    if not match or match[2].count("___")!=1:
        raise ValueError("Unsupported A0 lexical production prompt")
    return match[1],match[2]


class A0PackPractice:
    def __init__(self,course):
        self.course=course
        root=course.package.root
        manifest=load(root,"manifest.json")
        entry=next(e for e in manifest["lexical_scoring"] if e["level"]=="A0")
        raw=read(root,entry["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
            raise ValueError("A0 lexical scoring key changed")
        self.keys={k["task_id"]:k for k in json.loads(raw)["keys"]}
        self.materials={}
        data=load(root,"authoring/lessons/a0_pack_practice.json")
        if set(data)!={"schema_version","overrides"} or data["schema_version"]!=1 or not isinstance(data["overrides"],list):
            raise ValueError("Invalid A0 pack practice overrides")
        self.overrides={}
        for row in data["overrides"]:
            if (not isinstance(row,dict) or set(row)!={"pack","sense","source_cloze","cloze"}
                    or any(not isinstance(v,str) or not v.strip() or len(v)>300 for v in row.values())
                    or row["cloze"].count("___")!=1 or row["cloze"]==row["source_cloze"]
                    or row["sense"] in self.overrides):
                raise ValueError("Invalid or duplicate A0 pack practice override")
            self.overrides[row["sense"]]=row

    def cards(self,pack):
        if not pack["id"].startswith("a0.") or not 1<=len(pack["items"])<=5:
            raise ValueError("Only one bounded A0 pack can be practiced")
        results=[]
        shown=[pack["context"],pack["question"],*(x["example"] for x in pack["items"])]
        for item in pack["items"]:
            sid=item["target"]
            target=self.course.targets.get(sid)
            if (not target or target["level"]!="A0" or target["kind"]!="lexical_unit"
                    or target["sense_id"]!=sid):
                raise ValueError("Invalid A0 lexical practice target")
            mid=target["material_id"]
            if mid not in self.materials:
                self.materials[mid]={s["id"]:s for s in self.course.package.material(mid)["senses"]}
            sense=self.materials[mid][sid]
            if any(sense[k]!=item[k] for k in ("expression","meaning_ru","example")):
                raise ValueError("A0 practice must use its taught sense")
            if sense["learning_target"]!="productive_target":
                continue
            tasks=[t for t in target["tasks"] if t["phase"]=="production" and t["modality"]=="text" and t["sense_id"]==sid]
            if len(tasks)!=1:
                raise ValueError("Expected one A0 initial production task")
            task=tasks[0]
            key=self.keys.get(task["id"])
            if not key or key["sense_id"]!=sid or normalize(key["reference"])!=normalize(item["expression"]):
                raise ValueError("Unreviewed A0 lexical reference")
            meaning,cloze=split_prompt(task["prompt"])
            override=self.overrides.get(sid)
            if override:
                if override["pack"]!=pack["id"] or override["source_cloze"]!=cloze:
                    raise ValueError("Stale pack practice context override")
                cloze=override["cloze"]
            reference=key["reference"]
            prompt="Нужное значение: «"+meaning+"». "+cloze
            filled=cloze.replace("___",reference)
            delayed=self.course.review_tasks.get(sid)
            if (has_phrase(prompt,reference) or any(has_phrase(sample,filled) for sample in shown)
                    or not delayed or delayed["phase"]!="production"
                    or has_phrase(delayed["prompt"],cloze)):
                raise ValueError("A0 initial context repeats a shown/delayed example or reveals its key: "+sid)
            # Regional written spelling and explicitly requested contraction
            # form cannot be established by a possibly normalized transcript.
            written_only=sense["pos"]=="contraction" or bool(re.search(r"\((?:BrE|AmE)\)",cloze))
            results.append(PackCard("task.lexical.practice."+sid,sid,prompt,reference,filled,written_only))
        # Change the presentation order. The gap, not the list position,
        # determines the expression. No answers/options are sent to the UI.
        return results[1::2]+results[::2]


def input_mode(card,capabilities):
    if not card.written_only and "speech_recording" in capabilities:
        return "speech"
    if "written_response" in capabilities:
        return "written"
    return None


def feedback(card,value,*,source,reviewed=False):
    """A local narrow comparison, not language or pronunciation assessment."""
    if not isinstance(value,str) or not value.strip() or len(value)>300:
        return None
    if source not in ("speech","written") or card.written_only and source!="written":
        return None
    # Compare before intent detection: "I don't know" can itself be the
    # explicitly requested phrase. Other help/skip commands are not answers.
    shown=card.reference if card.reference.endswith((".","!","?")) else card.reference+"."
    actual=normalize(value)
    if actual and actual in (normalize(card.reference),normalize(card.filled)):
        if source=="speech":
            return "Распознано нужное выражение: "+shown
        return "Верно: "+shown
    if __package__:
        from .desktop_lesson import speech_intent
    else:
        from desktop_lesson import speech_intent
    if ("?" in value or re.search(r"[А-Яа-яЁё]",value) or not re.search(r"[A-Za-z0-9]",value)
            or speech_intent(value)!="answer"):
        return None
    if source=="speech" and reviewed is not True:
        return "Не удалось уверенно подтвердить выражение. В этом примере: "+shown
    return "В этом примере вспоминаем: "+shown+" Другой ответ может быть уместным."
