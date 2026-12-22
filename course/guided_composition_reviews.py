"""Авторские альтернативы для существующего адаптивного слота.

Каждая проверяется на основе ранее предъявленных образцов. Она не добавляет
шаг маршрута и не изменяет критерий/ID базового навыка.
"""
import hashlib
import json
if __package__:
    from .guided_composition import validate_composition
    from .guided_form_errors import categories,target
else:
    from guided_composition import validate_composition
    from guided_form_errors import categories,target

def load_reviews(plan,contract,root):
    path=root/"authoring"/"lessons"/"composition_reviews.json"
    if not path.is_file():
        return {}
    data=json.loads(path.read_bytes())
    if (not isinstance(data,dict) or set(data)!={"schema_version","reviews"}
            or data["schema_version"]!=1 or not isinstance(data["reviews"],list)):
        raise ValueError("Invalid composition review bank")
    plans={}
    current=plan
    while current is not None:
        plans[current.route_id]=current
        current=current.previous
    result={}
    seen=set()
    for row in data["reviews"]:
        if (not isinstance(row,dict) or set(row)!={"route","source","instruction","accept","composition"}
                or any(not isinstance(row[k],str) or not row[k].strip() for k in ("route","source","instruction"))
                or len(row["instruction"])>500):
            raise ValueError("Invalid composition review")
        key=(row["route"],row["source"])
        if key in seen:
            raise ValueError("Duplicate composition review")
        seen.add(key)
        if key[1] not in contract.bindings.get(key[0],{}):
            raise ValueError("Unknown composition review binding")
        owner_plan=plans.get(key[0])
        if owner_plan is None:
            continue
        if key[1] not in owner_plan.steps:
            raise ValueError("Unknown composition review source")
        lesson,owner=owner_plan.steps[key[1]]
        binding=contract.bindings.get(key[0],{}).get(key[1])
        if (not categories(owner) or not binding or binding.mode!="spoken_production"
                or binding.evidence!="application" or len(binding.variants)!=1):
            raise ValueError("Composition review needs a reviewed application")
        step={"id":owner["id"]+".review","kind":"recall","cue":"",
              "instruction":row["instruction"],"accept":row["accept"],"composition":row["composition"]}
        # Вариант не должен ослаблять авторскую проверку сокращения.
        if owner.get("strict_form"):
            step["strict_form"]=True
        prior=list(owner_plan.prior_models)
        for sid,(_,authored) in owner_plan.steps.items():
            if sid==owner["id"]:
                break
            if authored["kind"]=="model":
                prior.append(authored)
        validate_composition(step,prior)
        before,after=target(owner),target(step)
        if (not after or before[0]!=after[0] or categories(owner)!=categories(step)
                or owner["accept"]==step["accept"]
                or (before[0]=="action" and before[1][0]!=after[1][0])
                or (before[0]=="state" and before[1][1]!=after[1][1])
                or (before[0]=="noun_object" and before[1][:2]!=after[1][:2])
                or (before[0] in ("referent","possessive","regular_plural","demonstrative")
                    and before[1][0]!=after[1][0])
                or (before[0] in ("negative_be","occupation","be_question")
                    and before[1][:2]!=after[1][:2])
                or step["id"] in owner_plan.steps):
            raise ValueError("Review must exercise the same construction in a new phrase")
        # Contract and source binding are both pinned. A variant cannot acquire
        # new skills or context. The virtual task never appears in route steps.
        source_skills=next(iter(binding.variants.values()))
        # A virtual grammar review may change the noun or colour. It must
        # not inherit lexical credit from the original response automatically.
        grammar=tuple(sid for sid in source_skills if contract.skills[sid].kind!="lexical_sense")
        if not grammar:
            raise ValueError("Composition review needs a construction skill")
        variants={step["accept"][0]:grammar}
        payload=[1,binding.fingerprint,step]
        if grammar!=source_skills:
            payload.append({"variants":variants})
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,
                                        ensure_ascii=False).encode()).hexdigest()
        result[key]={"step":step,"binding":binding._replace(
            variants=variants,fingerprint=digest),
            "owner":owner,"lesson":lesson}
    return result
