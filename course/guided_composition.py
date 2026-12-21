"""Ограниченный самостоятельный перенос уже предъявленных конструкций A0.

Это контракт автора курса, а не генератор ожидаемой реплики из ответа ученика.
Источники — только предшествующие шаги model. Новые сочетания не считаются
предъявленными образцами и сами по себе не доказывают освоение грамматики.
"""
import re

_AGREEMENT = {"i": "am", "you": "are", "we": "are", "they": "are",
              "he": "is", "she": "is"}


def _regular(verb):
    # Разрешаем только простой случай добавления s. Irregular verbs, -es
    # и -ies требуют отдельного явно преподанного правила.
    return (re.fullmatch(r"[a-z]+", verb) is not None
            and verb not in {"be", "am", "is", "are", "have", "do", "go", "say", "can", "may", "will", "must"}
            and not verb.endswith(("s", "x", "z", "ch", "sh", "o"))
            and re.search(r"[^aeiou]y$", verb) is None)


def validate_composition(step, prior_models):
    contract = step.get("composition")
    if (step.get("kind") != "recall" or step.get("cue") != ""
            or not isinstance(contract, dict)
            or set(contract) != {"rule", "frame", "source"}
            or any(not isinstance(value, str) for value in contract.values())
            or contract["frame"] == contract["source"]):
        raise ValueError("Invalid guided composition contract")
    models = {model["id"]: model["accept"][0] for model in prior_models
              if model["kind"] == "model" and len(model["accept"]) == 1}
    if not {contract["frame"], contract["source"]} <= models.keys():
        raise ValueError("Composition requires prior modeled sources")
    frame = models[contract["frame"]].split()
    source = models[contract["source"]].split()
    rule = contract["rule"]
    answer = None
    if rule == "object" and len(frame) == len(source) == 3:
        # Два образца I + смысловой глагол + существительное.
        if (frame[0] == source[0] == "i" and frame[1] != source[1]
                and frame[1] not in {"am", "can"} and source[1] not in {"am", "can"}):
            answer = " ".join(frame[:2] + source[2:])
    elif rule == "action" and len(frame) == 2 and len(source) in (2, 3):
        subject, demonstrated = frame
        base = source[1]
        if source[0] == "i" and subject in _AGREEMENT and subject != "i":
            third = subject in {"he", "she"}
            # Должен быть прежний образец I + исходный глагол рамки:
            # иначе нельзя подтвердить наблюдавшееся согласование.
            for model in models.values():
                parts = model.split()
                if len(parts) != 2 or parts[0] != "i":
                    continue
                verb = parts[1]
                if not _regular(verb) or not _regular(base):
                    continue
                if demonstrated == verb + ("s" if third else ""):
                    answer = " ".join([subject, base + ("s" if third else ""), *source[2:]])
                    break
    elif rule == "state" and len(frame) == len(source) == 3:
        if (frame[0] in _AGREEMENT and _AGREEMENT[frame[0]] == frame[1]
                and source[0] in _AGREEMENT and _AGREEMENT[source[0]] == source[1]):
            answer = " ".join(frame[:2] + source[2:])
    if answer is None or step.get("accept") != [answer] or answer in models.values():
        raise ValueError("Composition must derive a new exact response from prior models")
    return answer
