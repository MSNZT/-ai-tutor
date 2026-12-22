"""Private, bounded A0 spoken-content protocol. No acoustic assessment."""
import re

if __package__:
    from .a0_reserve_recipes import BY_TASK as RESERVE_RECIPES
else:
    from a0_reserve_recipes import BY_TASK as RESERVE_RECIPES

OUTCOMES=frozenset((
    "en.a0.speaking.01.o01","en.a0.speaking.01.o02","en.a0.speaking.01.o03",
    "en.a0.speaking.02.o01","en.a0.speaking.02.o02","en.a0.speaking.02.o03",
    "en.a0.pragmatics.02.o01","en.a0.integration.01.o01",
))
MODALITIES=frozenset(("say","hear_say","dialogue"))
CAPABILITY="a0_spoken_content"
POLICY="a0_spoken_content_v1"
CONTENT_DIMS=frozenset(("task_fulfilment","language_control","coherence","interaction",
                        "appropriateness","source_fidelity","interaction_or_mediation"))
# Actual authored role lines, not LLM-generated role prompts. Each tuple
# contains the audible interlocutor cue before one learner response.
# None means a single response after the public prompt/reviewed clip.
SCRIPTS={
 "exam.a0a.speaking":(None,),
 "delayed.en.a0.speaking.01.o01.v1":(None,),
 "exam.a0b.speaking":(None,),
 "delayed.en.a0.speaking.01.o02.v1":(None,),
 "checkpoint.en.a0.speaking.01.o03.v1":("What's your name?",),
 "delayed.en.a0.speaking.01.o03.v1":("Where do you live?",),
 "checkpoint.en.a0.speaking.02.o01.v1":("My name is Faye.",),
 "delayed.en.a0.speaking.02.o01.v1":("Your room is sixteen.",),
 "checkpoint.en.a0.speaking.02.o02.v1":("Could you tell me your surname?",),
 "delayed.en.a0.speaking.02.o02.v1":("Please sign here.",),
 "checkpoint.en.a0.speaking.02.o03.v1":("Hi!","How are you?","Where do you live?","See you later!"),
 "delayed.en.a0.speaking.02.o03.v1":("Hi! What's your name?","Where are you from?","Do you like music?","See you later!"),
 "checkpoint.en.a0.pragmatics.02.o01.v1":("Hello!","Her name is Rosa. She's from Italy."),
 "delayed.en.a0.pragmatics.02.o01.v1":("Hello!","I'm Nora. I'm from Ireland."),
 "exam.a0b.integration":("Hi, I'm Kim.","Where are you from?","@answer"),
 "delayed.en.a0.integration.01.o01.v1":("Good afternoon, I'm Ruby.","Where do you live?","@answer"),
}

SCRIPTS.update({tid:tuple(row["cues"]) for tid,row in RESERVE_RECIPES.items() if row["kind"]=="spoken"})

def supported(task):
    return task["outcome_id"] in OUTCOMES and task["modality"] in MODALITIES and task["id"] in SCRIPTS


def dimensions(key):
    """Exclude intelligibility; actual capture, not LLM, proves the modality."""
    dims=tuple(d for d in key["dimensions"] if d in CONTENT_DIMS)
    if not dims or set(key["dimensions"])-CONTENT_DIMS-{"intelligibility","modality_evidence"}:
        raise ValueError("Unsupported spoken-content rubric")
    return dims


def requirements(task):
    if not supported(task):
        raise ValueError("Unsupported A0 spoken task")
    return (set(task["requirements"])-{"acoustic_or_human_review","speech_recording","turn_history"})|{CAPABILITY}


def answer_question(text,*,name="Kim",country="Canada",city="Toronto",reciprocal=None):
    """Respond to common A0 questions without producing an answer for the student.

    The learner's own question is graded, regardless of which safe fictional
    reply is selected. Unknown/ambiguous questions get a natural clarification.
    """
    t=" ".join(re.findall(r"[a-z]+",text.casefold()))
    if re.search(r"\b(what is|what s|what) your name\b|\byour name\b",t):
        return "I'm "+name+"."
    if re.search(r"\bwhere (are|r) you from\b|\bwhere you from\b",t):
        return "I'm from "+country+"."
    if re.search(r"\bwhere (do|did) you live\b|\bwhere you live\b",t):
        return "I live in "+city+"."
    if re.search(r"\bhow are you\b",t):
        return "I'm fine, thanks."
    if re.search(r"\bhow old are you\b|\byour age\b",t):
        return "I'm twenty."
    if re.search(r"\bdo you like (tea|music|coffee|books)\b",t):
        return "Yes, I do."
    if re.search(r"\band you\b|\bwhat about you\b",t):
        return reciprocal or ("I'm from Canada." if name=="Kim" else "I live in Toronto.")
    return "Sorry, I don't understand the question."


def resolve_cue(task_id,index,previous):
    cue=SCRIPTS[task_id][index]
    if cue=="@answer":
        profile=RESERVE_RECIPES.get(task_id,{}).get("answer_profile")
        if profile is not None:
            return answer_question(previous,**profile)+" See you later!"
        name="Ruby" if task_id.startswith("delayed.") else "Kim"
        return answer_question(previous,name=name)+" See you later!"
    return cue


def closing_cue(task_id,previous):
    reserve=RESERVE_RECIPES.get(task_id)
    if reserve is not None:
        if "closing_profile" in reserve:
            return answer_question(previous,**reserve["closing_profile"])
        return reserve.get("closing")
    if task_id=="checkpoint.en.a0.speaking.01.o03.v1":
        # The model asks for a real name in role, but the learner is told
        # to use fictional details and the interlocutor never stores them.
        if re.search(r"\band you\b|\bwhat about you\b",previous.casefold()):
            return "I'm Alex."
        return answer_question(previous,name="Alex")
    if task_id=="delayed.en.a0.speaking.01.o03.v1":
        if re.search(r"\band you\b|\bwhat about you\b",previous.casefold()):
            return "I live in Toronto."
        return answer_question(previous,name="Alex")
    return {
        "checkpoint.en.a0.speaking.02.o01.v1":"My name is Faye.",
        "delayed.en.a0.speaking.02.o01.v1":"Your room is sixteen.",
        "checkpoint.en.a0.speaking.02.o02.v1":"What's your last name?",
        "delayed.en.a0.speaking.02.o02.v1":"Write your name here.",
    }.get(task_id)


def validate_turns(task,turns):
    """Enforce exact private interlocutor sequence and bounded learner turns."""
    if not supported(task) or not isinstance(turns,list):
        raise ValueError("Invalid spoken dialogue")
    tid=task["id"]
    expected=SCRIPTS[tid]
    pos=0
    previous=""
    learner=[]
    for i in range(len(expected)):
        cue=resolve_cue(tid,i,previous)
        if cue is not None:
            if pos>=len(turns) or turns[pos]!={"role":"interlocutor","text":cue}:
                raise ValueError("Unexpected interlocutor cue")
            pos+=1
        if pos>=len(turns):
            raise ValueError("Missing spoken response")
        row=turns[pos]
        if (not isinstance(row,dict) or set(row)!={"role","text"} or row["role"]!="learner"
                or not isinstance(row["text"],str) or not 1<=len(row["text"])<=1000 or not row["text"].strip()
                or not any(c.isalnum() for c in row["text"])):
            raise ValueError("Invalid learner response")
        previous=row["text"]
        learner.append(previous)
        pos+=1
    close=closing_cue(tid,previous)
    if close:
        if pos>=len(turns) or turns[pos]!={"role":"interlocutor","text":close}:
            raise ValueError("Missing closing cue")
        pos+=1
    if pos!=len(turns):
        raise ValueError("Unexpected additional dialogue")
    return learner
