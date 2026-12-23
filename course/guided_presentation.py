"""Presentation-only copy; learner completion hashes stay unchanged."""
import json
if __package__:
    from .lesson_planner import spoken_equivalent,spoken_normalize
else:
    from lesson_planner import spoken_equivalent,spoken_normalize

PATH="authoring/lessons/presentation.json"

def _load_presentation_document(root):
    path=root/PATH
    if not path.is_file():
        return {"routes":{},"summaries":{}}
    data=json.loads(path.read_bytes())
    if not isinstance(data,dict):
        raise ValueError("Invalid guided presentation")
    version=data.get("schema_version")
    fields={1:{"schema_version","routes"},2:{"schema_version","routes","summaries"}}
    if type(version) is not int or version not in fields or set(data)!=fields[version]:
        raise ValueError("Invalid guided presentation")
    routes=data["routes"]
    if not isinstance(routes,dict):
        raise ValueError("Invalid guided presentation routes")
    for route,lessons in routes.items():
        if not isinstance(route,str) or not route or not isinstance(lessons,dict):
            raise ValueError("Invalid guided presentation route")
        if any(not isinstance(lid,str) or not lid or not isinstance(text,str)
               or not 30<=len(text)<=500 or text!=text.strip() or "\n" in text
               for lid,text in lessons.items()):
            raise ValueError("Invalid guided introduction")
    summaries=data.get("summaries",{})
    if version==2:
        if not isinstance(summaries,dict) or set(summaries)!=set(routes):
            raise ValueError("Guided summaries must cover presentation routes")
        for route,lessons in summaries.items():
            if not isinstance(lessons,dict) or set(lessons)!=set(routes[route]):
                raise ValueError("Guided summaries must cover every presented lesson")
            if any(not isinstance(text,str) or not 20<=len(text)<=500
                   or text!=text.strip() or "\n" in text
                   for text in lessons.values()):
                raise ValueError("Invalid guided summary")
    return {"routes":routes,"summaries":summaries}


def load_presentation(root):
    return _load_presentation_document(root)["routes"]


def load_lesson_summaries(root):
    return _load_presentation_document(root)["summaries"]


def lesson_closing(summaries,plan,lesson,*,next_lesson=None):
    """Recall the taught rule, without claiming mastery or a perfect answer."""
    recap=summaries.get(plan.route_id,{}).get(lesson["id"])
    if recap:
        text="На сегодня всё. "+recap
    else:
        text="На сегодня закончим. Мы разобрали тему «"+lesson["title"]+"»."
    if next_lesson is not None:
        text+=" В следующий раз — "+next_lesson["title"]+"."
    return text


def check_coverage(routes,plans):
    expected={p.route_id:{l["id"] for l in p.lessons} for p in plans}
    if set(routes)!=set(expected) or any(set(routes[r])!=ids for r,ids in expected.items()):
        raise ValueError("Guided presentation must cover every authored lesson exactly")
    texts=[text for lessons in routes.values() for text in lessons.values()]
    if len(set(texts))!=len(texts):
        raise ValueError("Repeated guided introduction")
    return len(texts)

def personalize_greeting(text,name):
    if not name:
        return text
    import re
    # Replace the authored greeting instead of speaking a second one.
    match=re.match(r"^(Привет|Здравствуйте)[!,.](?:\s+|$)",text)
    if match:
        tail=text[match.end():]
        return match[1]+", "+name+"!"+(" "+tail[0].upper()+tail[1:] if tail else "")
    return "Привет, "+name+"! "+text

def introduction(routes,plan,lesson,*,resuming=False,progress=None,name=None):
    if resuming:
        return personalize_greeting("Привет! "+resume_introduction(lesson,progress),name)
    # Fresh desktop runs currently open one lesson per call. Keep one greeting
    # at that boundary, while authored lesson openings focus on the topic.
    # A legacy fallback may already have its own greeting; leave it unchanged.
    authored=routes.get(plan.route_id,{}).get(lesson["id"])
    if authored is None:
        return personalize_greeting(lesson["intro"],name)
    return personalize_greeting(authored if authored.startswith(("Привет!","Привет,","Здравствуйте!")) else "Привет! "+authored,name)

def resume_introduction(lesson,progress):
    """Use actual saved route progress, not an invented previous conversation."""
    if not progress:
        return "Продолжим урок «"+lesson["title"]+"»."
    if progress.get("revisiting_deferred"):
        return "Вернёмся к отложенному заданию."
    return "Продолжим с того места, где остановились."


def success_feedback(plan,step,answer,*,assisted=False,written=False):
    """Only call after committed success; never claim acoustic correctness."""
    kind=step["kind"]
    if kind=="study":
        return "Хорошо, попробуем дальше."
    if written:
        return "Верно, письменный ответ подходит." if not assisted else "Да, теперь письменный ответ верный."
    if kind=="listen_choice":
        return "Верно, ты правильно понял услышанное." if not assisted else "Да, теперь правильно."
    if kind=="dictation":
        return "Верно, это правильный ответ." if not assisted else "Да, теперь правильно."
    if kind=="model":
        return "Да, это нужная фраза." if not assisted else "Да, теперь получилась нужная фраза."
    feedback="Верно!" if not assisted else "Да, теперь верно."
    # No personal prefixes, strict drills, hidden audio, or role interruptions.
    if kind not in ("recall","respond") or step.get("strict_form") or step.get("reply"):
        return feedback
    matched=plan.matched_answer(step,answer)
    if matched is None:
        return feedback
    others=[]
    for variant in step["accept"]:
        if spoken_normalize(variant) in (spoken_normalize(matched),spoken_normalize(answer)):
            continue
        if any(spoken_equivalent(v)==spoken_equivalent(variant) for v in others):
            continue
        if not 1<=len(variant.split())<=8 or len(variant)>70:
            continue
        others.append(variant)
        if len(others)==2:
            break
    if others:
        feedback+=" Можно также сказать: "+_answer_examples(plan,others)
    return feedback


def transition_feedback(plan,step,feedback,next_action):
    """The next authored prompt owns the transition, not the acknowledgement.

    Keep correctness feedback, without announcing a second instruction.
    """
    return feedback


STEP_PATH="authoring/lessons/step_presentation.json"

def load_step_presentation(root):
    path=root/STEP_PATH
    if not path.is_file():
        return {}
    data=json.loads(path.read_bytes())
    if not isinstance(data,dict) or set(data)!={"schema_version","steps"} or data["schema_version"]!=1:
        raise ValueError("Invalid guided step presentation")
    patches=data["steps"]
    if not isinstance(patches,dict):
        raise ValueError("Invalid guided step patches")
    for sid,patch in patches.items():
        if (not isinstance(sid,str) or not sid or not isinstance(patch,dict) or not patch
                or not set(patch)<={"instruction","hint","stimulus","cue_order","retry_explanation"}
                or ("cue_order" in patch and patch["cue_order"]!="before_instruction")
                or any(not isinstance(value,str) or not value.strip() or len(value)>2000
                       for value in patch.values())):
            raise ValueError("Invalid guided step patch")
    return patches

def check_step_presentation(patches,plans):
    steps={}
    for plan in plans:
        for sid,(_,step) in plan.steps.items():
            if sid in steps:
                raise ValueError("Ambiguous guided step presentation")
            steps[sid]=step
    for sid,patch in patches.items():
        if sid not in steps or not set(patch)-{"cue_order","retry_explanation"}<=set(steps[sid]):
            raise ValueError("Unknown guided presentation step or field: "+sid)
        if "retry_explanation" in patch and steps[sid]["kind"] not in ("read_choice","write"):
            raise ValueError("Worked corrections are only available for visible reading and writing tasks")
        if "stimulus" in patch and steps[sid]["kind"]!="study":
            raise ValueError("Only study-board explanatory text may be edited")
        if "cue_order" in patch and (steps[sid]["kind"]!="respond" or not steps[sid]["cue"]):
            raise ValueError("Cue ordering is only available for contextual spoken response drills")
    if set(patches)!=set(steps):
        raise ValueError("Guided step presentation must cover every authored step")
    return len(patches)

def presented_step(patches,step):
    # This copy is for the desktop's spoken and visible instructional text.
    # The planner still evaluates the immutable original authored contract.
    edited=dict(step,**patches.get(step["id"],{}))
    return edited


def spoken_prompt_parts(step):
    """Order the authored spoken cue and instruction without altering either."""
    instruction,cue=step["instruction"],step["cue"]
    if step.get("cue_order")=="before_instruction":
        return (cue,instruction)
    return (instruction,cue) if cue else (instruction,)


def upcoming_speech(plan,patches,step_id):
    """At most four already-authored spoken parts, within the current lesson.

    No hidden stimuli, diagnostic/listening/dictation, future dialogue
    generation, hints, answers, or conditional feedback are pre-rendered.
    """
    if step_id not in plan.steps:return ()
    lesson,step=plan.steps[step_id]
    steps=lesson["steps"]
    index=next((i for i,s in enumerate(steps) if s["id"]==step_id),None)
    if index is None:return ()
    parts=[]
    for future in steps[index+1:index+3]:
        if future.get("kind") not in ("model","respond","personal","recall","number"):
            break
        for part in spoken_prompt_parts(presented_step(patches,future)):
            if part and len(part)<=400 and part not in parts:parts.append(part)
    return tuple(parts[:4])


# Curated surface forms, never used for scoring. The normalized accepted answer
# is the key, not the text a beginner should imitate.
_DISPLAY_FORMS={
    "a pen please":"A pen, please.",
    "can i have a pen please":"Can I have a pen, please?",
    "sorry i don't understand":"Sorry, I don't understand.",
    "water please":"Water, please.",
    "tea please":"Tea, please.",
    "say that again please":"Say that again, please.",
    "i'm fine thanks":"I'm fine, thanks.",
    "and you":"And you?",
}
_PROPER_NAMES=("Sam","Anna","Alex","Mia","Ben","Tom","Emma","Nora","Kim","Rosa",
               "Faye","Ruby","Berlin","London","Germany","Poland","Canada","Italy","Ireland","Russia","France","Spain")

def _display_answer(value,plan=None):
    value=value.strip()
    if not value:
        return value
    # Spelling practice needs capital letters, not a string of lower-case
    # syllables. Keep complete authored phrases and the pronoun I.
    if all(len(word)==1 and word.isascii() and word.isalpha() for word in value.split()):
        return ", ".join(word.upper() for word in value.split())
    import re
    normalized=spoken_normalize(value)
    if normalized in _DISPLAY_FORMS:
        return _DISPLAY_FORMS[normalized]
    if plan is not None:
        # A taught exact surface form supplies punctuation/capitalization.
        # Only model cues may be reused, never a hidden listening stimulus.
        for _,model in plan.steps.values():
            cue=model.get("cue","")
            if model["kind"]=="model" and cue and spoken_normalize(cue)==normalized:
                value=cue.strip()
                break
    value=re.sub(r"\bi(?=\b|')","I",value)
    for name in _PROPER_NAMES:
        value=re.sub(r"\b"+name.lower()+r"\b",name,value)
    return value[0].upper()+value[1:]

def _answer_examples(plan,answers):
    """Display complete examples while preserving questions and punctuation."""
    import re
    examples=[]
    for answer in answers:
        value=_display_answer(answer,plan)
        if value and value[-1] not in ".!?":
            question=re.match(r"^(?:what|where|who|how|when|is|are|am|do|does|can|could)\b",value,re.I)
            value+="?" if question else "."
        if value:
            examples.append(value)
    return " Или: ".join(examples)

def phonetic_example(lesson,step):
    """Reuse an authored model in the same lesson, never a bare scoring key."""
    if step["kind"]=="model":
        return step["cue"]
    for prior in lesson["steps"]:
        if prior["id"]==step["id"]:
            break
        if (prior["kind"]=="model" and prior.get("cue")
                and spoken_normalize(prior["cue"])==spoken_normalize(step["accept"][0])):
            return prior["cue"]
    raise ValueError("Phonetic rehearsal needs a prior authored model: "+step["id"])


def requested_negative_feedback(step,heard):
    """Точное грамматическое совпадение, но не заданное сокращение.

    Это только подсказка, а не новый вариант допустимого ответа. Не
    применяем к вопросам/дополнительным репликам и чужим конструкциям.
    """
    if (not isinstance(heard,str) or heard.strip().endswith("?")
            or not step.get("strict_form")
            or step.get("composition",{}).get("rule")!="negative_be"):
        return None
    surface=spoken_normalize(heard)
    if not surface or surface in step["accept"]:
        return None
    value=spoken_equivalent(heard)
    for pronoun in ("he","she"):
        if value.startswith(pronoun+"'s "):
            value=pronoun+" is "+value[len(pronoun)+3:]
    if any(value==spoken_equivalent(a) for a in step["accept"]):
        return ("По смыслу всё правильно. Полная форма тоже грамматически верна. "
                "Сейчас потренируем именно сокращение isn't: объедини is и not и попробуй ещё раз.")
    return None

def retry_feedback(plan,step,heard=None,*,forgot=False):
    """Specific formative correction, not an acoustic assessment.

    The caller has reviewed a mismatching ASR candidate before using it.
    Model targets are already visible; retrieval answers are revealed only
    here, after a mistake or an explicit request for help.
    """
    kind=step["kind"]
    prefix="Давай подскажу. " if forgot else ""
    if heard is not None:
        heard=" ".join(heard.split())
        if len(heard)>100:
            heard=heard[:97]+"…"
        prefix="Мне послышалось "+heard.rstrip(".!?")+". Здесь нужен другой ответ. "
        alternative=requested_negative_feedback(step,heard)
        if alternative:
            return alternative
        if spoken_normalize(heard)=="how" and set(step.get("accept",()))&{"hello","hi"}:
            prefix="Мне послышалось How. Это другое слово: how означает «как». "
    if kind=="personal":
        example=plan.personal_example(step)
        return prefix+"Например: "+example.rstrip(".!?")+". В этой фразе подставь своё имя или вымышленное."
    if kind=="model":
        return prefix+("Просто повтори фразу за мной: " if heard is None else "Повтори за мной: ")+step["cue"].rstrip(".!?")+". " + ("Попробуй ещё раз." if heard is not None else "Ничего переводить не нужно.")
    answers=step.get("accept",[])[:2]
    if not answers:
        return prefix+step.get("hint","Попробуй ещё раз.")
    if set(step["accept"])<={"hello","hi"}:
        displayed=" или ".join(_display_answer(a,plan).rstrip(".!?") for a in answers)
        if heard is None:
            example=_display_answer(step["accept"][0])
            return prefix+example+" — это «привет». Попробуй поздороваться со мной."
        return prefix+"Для приветствия скажи "+displayed+". Попробуй ещё раз."
    return prefix+"Здесь можно сказать: "+_answer_examples(plan,answers)+" Попробуй ещё раз."


def board_retry_feedback(step,*,attempts=1):
    """Escalate from a hint to a worked correction on visible tasks only."""
    if step["kind"] in ("listen_choice","dictation"):
        return "Пока не получилось. Послушай запись ещё раз и "+("выбери ответ на экране." if step["kind"]=="listen_choice" else "введи ответ в поле.")
    if step["kind"] in ("read_choice","write") and attempts>=2 and step.get("retry_explanation"):
        return step["retry_explanation"]+" Теперь попробуй ещё раз."
    return "Пока не получилось. "+step["hint"]
