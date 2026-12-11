"""Learner-facing presentation aids, separate from scoring and teacher notes.

Each authored level guide is a separately versioned draft presentation layer. It does not
change authored tasks, manifest pins, diagnostic evidence, or mastery criteria.
"""
import json
from pathlib import Path

class TeachingPresentation:
    def __init__(self,course):
        self.course=course
        root=course.package.root
        self.guides={}
        self.levels=("A0","A1","A2","B1","B2","C1")
        for level in self.levels:
            key=level.lower()
            data=json.loads((root/"authoring"/"presentation"/(key+".json")).read_bytes())
            expected={o["id"] for o in course.package.outcomes() if o["level"]==level}
            if set(data)!={"schema_version","version","status","guides"} or data["schema_version"]!=1 or data["version"]!=key+"-presentation-v1" or data["status"]!="draft" or set(data["guides"])!=expected:
                raise ValueError("Invalid learner presentation coverage: "+level)
            for oid,row in data["guides"].items():
                if set(row)!={"explanation","example"} or not all(isinstance(s,str) and 0<len(s.strip())<=500 for s in row.values()):
                    raise ValueError("Invalid learner guide: "+oid)
            self.guides.update(data["guides"])
    @staticmethod
    def _details(lesson):
        result=[]
        for step in lesson.get("steps",[]):
            if isinstance(step.get("text"),str):
                result.append(step["text"])
            result.extend(x for x in step.get("examples",[]) if isinstance(x,str))
        return list(dict.fromkeys(result))
    def for_action(self,action):
        if action["action"]!="teach":
            raise ValueError("Teaching action required")
        target=self.course.targets[action["target"]]
        lesson=self.course.lesson(target["id"])
        mode=action.get("teaching_mode","new")
        # Never read the teacher-facing instructions or all senses to learner.
        if target["sense_id"]:
            sense=lesson["senses"][0]
            lines=[sense["expression"]+" — "+sense["meaning_ru"],sense["example"]]
            if mode=="brief_revisit":
                lines[0]="Вспомним: "+lines[0]
            elif mode=="targeted_extension":
                lines[0]="Ещё один вариант: "+lines[0]
            elif mode=="distinct_sense":
                lines[0]="Новое значение: "+lines[0]
            return {"title":sense["expression"],"lines":lines,"details":[],"mode":mode}
        guide=self.guides.get(target["outcome_id"])
        details=self._details(lesson)
        if guide:
            lines=[guide["explanation"],guide["example"]]
        elif details:
            lines=details
            details=[]
        else:
            lines=[lesson["title"]+". Попробуем применить это в ситуации."]
        return {"title":lesson["title"],"lines":lines,"details":details,"mode":mode}
