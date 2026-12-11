"""Reusable formative conversation contract, independent of desktop and LLM vendor.

Routes reference existing course cases and rubric keys rather than enumerate
accepted sentences. Fixed beginner cues and adaptive later-level roleplay
share the same confirmed-turn/evidence boundary. No diagnostic credit.
"""
if __package__:
    from .voice_policy import policy,MIN_LEARNER_TURNS
else:
    from voice_policy import policy,MIN_LEARNER_TURNS

def validate_step(course,level,lesson,step,known,normalize):
    fields={"id","kind","instruction","target","task_id","cues","closing","hint","min_turns","max_turns"}
    if set(step)!=fields or step["kind"]!="conversation" or not isinstance(step["id"],str) or not step["id"].startswith(lesson["id"]+"."):
        raise ValueError("Invalid guided conversation")
    if any(not isinstance(step[k],str) or not step[k].strip() for k in ("instruction","target","task_id","hint")) or not isinstance(step["closing"],str):
        raise ValueError("Missing guided conversation instruction")
    target=course.targets.get(step["target"])
    if not target or target["kind"]!="skill_case" or target["level"]!=level or target["outcome_id"] not in lesson["outcomes"]:
        raise ValueError("Conversation target must reference a scoped course case")
    if step["task_id"] not in {t["id"] for t in target["tasks"]}:
        raise ValueError("Unknown guided conversation task")
    task=course.public_task(step["target"],step["task_id"])
    if task["modality"]!="speech" or task["assistance"]!="allowed_recorded" or course.lesson(step["target"]).get("context_kind")!="interlocutor_policy":
        raise ValueError("Conversation must reference a supported formative dialogue case")
    lo,hi=step["min_turns"],step["max_turns"]
    if type(lo) is not int or type(hi) is not int or not MIN_LEARNER_TURNS.get(step["task_id"],1)<=lo<=hi<=policy(level)["turn_budget"]:
        raise ValueError("Invalid guided conversation turn bounds")
    cues=step["cues"]
    if not isinstance(cues,list) or any(not isinstance(c,str) or not c.strip() or len(c)>500 for c in cues):
        raise ValueError("Invalid guided conversation cues")
    if cues and not lo==hi==len(cues):
        raise ValueError("Fixed conversation cues must match turn bounds")
    if level=="A0":
        if not cues or any(normalize(c) not in known for c in cues) or step["closing"] and normalize(step["closing"]) not in known:
            raise ValueError("A0 dialogue must use previously modeled cues")

def public_turns(turns):
    return [{"role":t["role"],"text":t["text"]} for t in turns]

def confirmed_history(step,turns):
    """Only paired, confirmed learner utterances may reach the rubric."""
    if not isinstance(turns,list) or len(turns)%2 or not 2*step["min_turns"]<=len(turns)<=2*step["max_turns"]:
        raise ValueError("Invalid guided conversation history")
    for i,turn in enumerate(turns):
        role="interlocutor" if i%2==0 else "learner"
        fields={"role","text"}|({"confirmed"} if role=="learner" else set())
        if not isinstance(turn,dict) or set(turn)!=fields or turn["role"]!=role or not isinstance(turn["text"],str) or not turn["text"].strip() or len(turn["text"])>1000:
            raise ValueError("Invalid guided conversation turn")
        if role=="learner" and turn["confirmed"] is not True:
            raise ValueError("Confirmed learner turn required")
    if step["cues"] and [t["text"] for t in turns[::2]]!=step["cues"]:
        raise ValueError("Fixed conversation cues changed")
    return public_turns(turns)

def grade_conversation(store,step,turns,evaluate,*,level):
    if __package__:
        from .voice_practice import formative_feedback
    else:
        from voice_practice import formative_feedback
    history=confirmed_history(step,turns)
    task=store.course.public_task(step["target"],step["task_id"])
    contract=store.task_contract(step["task_id"])
    if contract["target"]!=step["target"] or not {"speech_recording","turn_history"}<=set(contract["requirements"]) or contract["clip_id"] or "task_fulfilment" not in contract["dimensions"]:
        raise ValueError("Invalid formative dialogue contract")
    reference=store.scorer_reference(step["task_id"])
    criterion=reference["criterion"]+"\nТекущая учебная цель: "+step["instruction"]
    transcript="\n".join(t["text"] for t in history if t["role"]=="learner")
    # Use the existing rubric judge and its evidence-quote validation.
    # Task fulfilment advances formative dialogue; other skills and acoustic
    # observations are deliberately not inferred from this result.
    dims=[d for d in ("task_fulfilment","language_control") if d in contract["dimensions"]]
    result=formative_feedback(evaluate,task,criterion,dims,transcript,history,level=level)
    return {**result,"accepted":result["ratings"].get("task_fulfilment")=="demonstrated"}
