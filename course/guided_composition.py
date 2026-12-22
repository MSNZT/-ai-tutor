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



# Закрытая область правила -s первого блока A0: знакомые исчисляемые
# предметы без исключений в написании. Для новых слов расширять контракт
# вместе с авторами, а не угадывать часть речи по английской строке.
_COUNT_NOUNS = frozenset({"pen", "book", "cup", "door", "apple"})
_REGULAR_PLURALS = _COUNT_NOUNS


def _noun(parts):
    if len(parts) == 1 and parts[0] in _COUNT_NOUNS:
        return parts[0]
    if (len(parts) == 2 and parts[1] in _COUNT_NOUNS
            and parts[0] == ("an" if parts[1] == "apple" else "a")):
        return parts[1]
    if len(parts) == 2 and parts[0] == "two" and parts[1].endswith("s"):
        base = parts[1][:-1]
        if base in _REGULAR_PLURALS:
            return base
    return None


def _object_answer(rule, frame, source, models):
    noun = _noun(source)
    if noun is None:
        return None
    if rule == "referent" and len(frame) == 4 and frame[:2] == ["it", "is"]:
        if _noun(frame[2:]) and len(source) == 2 and source[0] in ("a", "an"):
            return " ".join(frame[:2] + source)
    if rule == "coloured_noun" and len(frame) == 3:
        if (frame[0] == "a" and frame[1] in ("red", "blue")
                and frame[2] in _COUNT_NOUNS and len(source) == 2
                and source[0] in ("a", "an")):
            # Артикль относится к первому звуку всей именной группы:
            # a red book, a blue pen, даже a red apple.
            return " ".join(frame[:2] + [noun])
    if rule == "possessive" and len(frame) == 2:
        if frame[0] in ("my", "your", "his", "her") and frame[1] in _COUNT_NOUNS:
            return frame[0] + " " + noun
    if rule == "noun_object" and len(frame) == 4:
        if (frame[0] == "i" and frame[1] in ("have", "need")
                and _noun(frame[2:]) and len(source) == 2 and source[0] in ("a", "an")):
            return " ".join(frame[:2] + source)
    if rule in ("regular_plural", "demonstrative") and noun in _REGULAR_PLURALS:
        # Нужны два ранее предъявленных образца суффикса -s, а не один
        # случайный пример. Источник целевого существительного также предъявлен.
        examples = {parts[1][:-1] for value in models.values()
                    if len(parts := value.split()) == 2 and parts[0] == "two"
                    and parts[1].endswith("s") and parts[1][:-1] in _REGULAR_PLURALS}
        if (len(examples) >= 2 and len(frame) == 2
                and frame[1].endswith("s") and frame[1][:-1] in examples
                and (rule == "regular_plural" and frame[0] == "two"
                     or rule == "demonstrative" and frame[0] in ("these", "those"))):
            return frame[0] + " " + noun + "s"
    return None



def _person_answer(rule, step, frame, source):
    # Только уже показанные сочетания личных местоимений, to be и
    # дополнения. Не конструируем произвольный вопрос из отдельных слов.
    if rule == "occupation":
        professions = {"doctor", "teacher", "student"}
        if (len(frame) == len(source) == 4
                and all(parts[0] in _AGREEMENT and _AGREEMENT[parts[0]] == parts[1]
                        and parts[2] == "a" and parts[3] in professions
                        for parts in (frame, source))
                and not step.get("strict_form")):
            return " ".join(frame[:2] + source[2:])
        return None
    if (len(source) != 3 or source[0] not in _AGREEMENT
            or source[1] != _AGREEMENT[source[0]]):
        return None
    complement = source[2]
    # Знакомые состояния/имя в первом и втором блоках. Каждое должно
    # быть предъявлено в полном положительном образце, не просто в словаре.
    if complement not in {"here", "tired", "sam"}:
        return None
    if rule == "negative_be" and frame[0] in ("he", "she"):
        if (len(frame) == 4 and frame[1:3] == ["is", "not"]
                and not step.get("strict_form")):
            return " ".join(frame[:3] + [complement])
        if len(frame) == 3 and frame[1] == "isn't" and step.get("strict_form") is True:
            return " ".join(frame[:2] + [complement])
    if (rule == "be_question" and len(frame) == 3
            and frame[:2] == ["are", "you"] and not step.get("strict_form")):
        return "are you " + complement
    return None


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
    elif rule == "family_intro":
        # A reviewed family-photo introduction, not a generic noun generator.
        if (frame == ["this", "is", "my", "brother"] and len(source)==1
                and source[0] in {"mother","father","sister"}):
            answer = " ".join(frame[:3] + source)
    elif rule in ("negative_be", "be_question", "occupation"):
        answer = _person_answer(rule, step, frame, source)
    elif rule in ("referent", "coloured_noun", "possessive", "noun_object", "regular_plural", "demonstrative"):
        answer = _object_answer(rule, frame, source, models)
    if answer is None or step.get("accept") != [answer] or answer in models.values():
        raise ValueError("Composition must derive a new exact response from prior models")
    return answer
