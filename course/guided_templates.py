"""Deterministic guided-lesson recipes derived from existing course content.

Only a small set of explicit templates is accepted; no model-generated
curriculum or hidden fallback. The route loader pins the expanded bytes.
"""
import re

def _exact(value,fields):
    if not isinstance(value,dict) or set(value)!=set(fields):
        raise ValueError("Invalid guided recipe fields")

def _header(recipe):
    lesson={k:recipe[k] for k in ("id","title","intro","goal","outcomes")}
    lesson["steps"]=[]
    return lesson

def _add(lesson,kind,**fields):
    lesson["steps"].append({"id":lesson["id"]+".%02d"%(len(lesson["steps"])+1),
                            "kind":kind,**fields})

def _board(lesson,kind,instruction,*,stimulus="",cue="",accept,hint,options=None):
    fields={"instruction":instruction,"stimulus":stimulus,"cue":cue,"accept":accept,"hint":hint}
    if options is not None:
        fields["options"]=options
    _add(lesson,kind,**fields)

def cardinal_senses(course):
    unit=course.lesson("en.a0.lexis.02.o01")
    senses=unit["senses"]
    special={"ноль":0,"десять":10,"двадцать":20,"сто":100}
    result={}
    for sense in senses:
        if sense["pos"]!="number":
            continue
        meaning=sense["meaning_ru"]
        if meaning.isdecimal():
            n=int(meaning)
        elif meaning in special:
            n=special[meaning]
        else:
            raise ValueError("Unrecognized cardinal source")
        if n in result or not 0<=n<=100:
            raise ValueError("Duplicate or unsupported cardinal")
        result[n]=sense
    if set(result)!=set(range(101)):
        raise ValueError("Incomplete cardinal source")
    return result

def _numbers_lesson(course,recipe):
    _exact(recipe,("type","id","title","intro","goal","outcomes","explanation","models","examples","practice","listening"))
    if __package__:
        from .lesson_planner import cardinal_words,normalize
    else:
        from lesson_planner import cardinal_words,normalize
    words={n:sense["expression"] for n,sense in cardinal_senses(course).items()}
    lesson=_header(recipe)
    def word(n):
        if type(n) is not int or n not in words or normalize(words[n])!=cardinal_words(n):
            raise ValueError("Invalid cardinal recipe")
        return words[n]
    table="\n".join(f"{n} — {word(n)}" for n in recipe["models"]+recipe["examples"])
    _board(lesson,"study",recipe["explanation"],stimulus=table,accept=["continue"],hint="Посмотри на примеры на доске.")
    for n in recipe["models"]:
        w=word(n)
        _add(lesson,"model",instruction=f"Послушай, как звучит число {n} по-английски, и повтори.",
             cue=w,accept=[normalize(w)])
    for n in recipe["practice"]:
        w=word(n)
        canonical=normalize(w)
        _add(lesson,"number",instruction=f"Скажи по-английски число {n}.",cue="",
             value=n,accept=[canonical,"number "+canonical])
    for choices in recipe["listening"]:
        if not isinstance(choices,list) or len(choices)!=3 or len(set(choices))!=3:
            raise ValueError("Invalid cardinal listening options")
        n=choices[0]
        for c in choices:
            word(c)
        # Deterministic varied ordering; no answer position encoded by lesson.
        options=[str(c) for c in sorted(choices)]
        _board(lesson,"listen_choice","Послушай число и выбери, что услышал.",
               cue=word(n),accept=[str(n)],options=options,
               hint="Послушай ещё раз. Обрати внимание на начало и конец числа.")
    return lesson

def _letters_lesson(course,recipe):
    _exact(recipe,("type","id","title","intro","goal","outcomes","letters","checks"))
    unit=course.lesson("en.a0.lexis.02.o01")
    inventory={row["letter"] for row in unit["alphabet_reference"]}
    letters=recipe["letters"]
    if not isinstance(letters,list) or not 3<=len(letters)<=6 or len(set(letters))!=len(letters) or not set(letters)<=inventory:
        raise ValueError("Invalid alphabet group")
    lesson=_header(recipe)
    _board(lesson,"study","Посмотри на буквы и послушай их английские названия. Название буквы не всегда совпадает со звуком в слове.",
           stimulus="   ".join(letters),cue=", ".join(letters),accept=["continue"],hint="Можно повторно послушать названия букв.")
    for choices in recipe["checks"]:
        if not isinstance(choices,list) or len(choices)!=3 or len(set(choices))!=3 or not set(choices)<=set(letters):
            raise ValueError("Invalid alphabet listening options")
        _board(lesson,"listen_choice","Послушай название одной буквы и выбери её.",
               cue=choices[0],accept=[choices[0]],options=sorted(choices),
               hint="Послушай название ещё раз и сравни варианты.")
    return lesson

def _form_lesson(course,recipe):
    _exact(recipe,("type","id","title","intro","goal","outcomes","target","fields"))
    target=recipe["target"]
    if target not in recipe["outcomes"]:
        raise ValueError("Form source must be scoped to its outcome")
    unit=course.lesson(target)
    source=unit["stimulus"]
    if unit["domain"]!="reading":
        raise ValueError("Form template requires a reading case")
    values={}
    for field in re.split(r"\.\s+|\n",source):
        label,separator,value=field.strip().rstrip(".").partition(":")
        if not separator or not value.strip() or label in values:
            raise ValueError("Invalid labeled form material")
        values[label]=value.strip()
    lesson=_header(recipe)
    fields=recipe["fields"]
    for field in fields:
        _exact(field,("label","meaning","instruction","mode"))
        if field["label"] not in values or field["mode"] not in ("choice","write"):
            raise ValueError("Unknown form field")
    _board(lesson,"study","В анкете найди подпись поля, затем прочитай значение рядом с ней.",
           stimulus="\n".join(f'{f["label"]} — {f["meaning"]}' for f in fields),
           accept=["continue"],hint="Сначала запомни подписи полей.")
    for field in fields:
        value=values[field["label"]]
        hint=f'Найди поле {field["label"]} и прочитай значение справа.'
        if field["mode"]=="choice":
            options=sorted(set(values.values()))
            if not 2<=len(options)<=5:
                raise ValueError("Form choice count out of range")
            _board(lesson,"read_choice",field["instruction"],stimulus=source,
                   accept=[value],options=options,hint=hint)
        else:
            _board(lesson,"write",field["instruction"],stimulus=source,
                   accept=[value],hint=hint)
    return lesson

def compile_extension(course,recipe):
    _exact(recipe,("schema_version","route_id","level","phase","status","recipes"))
    if recipe["schema_version"]!=4 or recipe["status"]!="draft" or not isinstance(recipe["recipes"],list) or not recipe["recipes"]:
        raise ValueError("Invalid guided extension recipes")
    builders={"numbers":_numbers_lesson,"letters":_letters_lesson,"form":_form_lesson}
    lessons=[]
    for item in recipe["recipes"]:
        if item.get("type")=="authored":
            _exact(item,("type","lesson"))
            lessons.append(item["lesson"])
        elif item.get("type") in builders:
            lessons.append(builders[item["type"]](course,item))
        else:
            raise ValueError("Unknown guided recipe type")
    return {"schema_version":3,"route_id":recipe["route_id"],"level":recipe["level"],
            "phase":recipe["phase"],"status":"draft","lessons":lessons}
