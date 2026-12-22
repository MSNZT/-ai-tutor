"""Deterministic guided-route fixtures; not real learner/LLM evidence."""
from lesson_planner import input_mode

def create_ui_profile(session):
    """Explicitly create a real profile in an isolated test database."""
    from ui_profiles import mutate,active_profile
    # The fixture owns the temporary database; no concurrent clients.
    mutate(session,"create",name="Тестовый профиль",level="A0")
    return active_profile(session)

def positive_judge(system,user,schema):
    import json
    payload=json.loads(user)
    replies=payload["learner_transcript"].splitlines()
    evidence={d:replies[0] for d in schema["required"]}
    for key,component in payload.get("components",{}).items():
        evidence[key]=replies[component["learner_turn"]-1]
    if "reciprocal_question" in evidence:
        response=evidence["reciprocal_question"]
        answer,_,question=response.partition(". ")
        evidence.update(self_introduction=answer,reciprocal_question=question)
    if "tea_question" in evidence:
        response=evidence["tea_question"]
        answer,_,question=response.partition(". ")
        evidence.update(tea_answer=answer,tea_question=question)
    if "origin_question" in evidence:
        answer,_,question=evidence["origin_question"].partition(". ")
        evidence.update(origin=answer,origin_question=question)
    if "components" in payload:
        return json.dumps({d:{"status":"demonstrated","evidence":evidence[d]}
                           for d in schema["required"]},ensure_ascii=False)
    return json.dumps({d:{"verdict":"correct","target":"demonstrated",
        "evidence":evidence[d],"feedback_ru":"Цель выполнена.","correction":""}
        for d in schema["required"]},ensure_ascii=False)

def dialogue_responses(step):
    return {
            "open_intro.01":["Twenty"],
            "open_intro.02":["Poland","Berlin"],
            "open_intro.03":["I'm Alex. And you?"],
            "exchange_at_class.01":["I'm fine, thanks.","Nice to meet you too."],
            "meet_at_library.02":["I'm Alex.","I'm from Poland. And you?","Bye!"],
            "classroom_smalltalk.01":["Hi!","Good, thanks.","Nice to meet you too.","You too!"],
            "club_followup.01":["Where are you from?","See you later!"],
            "clarify_location.01":["I don't understand.","Yes, I am."],
            "bridge_preferences.05":["Yes, I do.","No, I don't. And you?"],
            "service_cafe.01":["Please repeat.","Water, please.","Thank you."],
            "service_market.01":["How much is it?","Yes, please.","Thanks."],
            "service_market.02":["How much is it?","No, thanks."],
            "service_classroom.01":["Can I have a pen, please?","Thank you."],
    }[step["id"]]


def complete_step_fixture(test,planner,step,personal_name="Alex"):
    if step["kind"]=="conversation":
        responses=dialogue_responses(step)
        turns=[]
        for cue,text in zip(step["cues"],responses):
            turns.extend(({"role":"interlocutor","text":cue},
                          {"role":"learner","text":text,"confirmed":True}))
        test.assertTrue(planner.observe_conversation(step["id"],turns=turns,evaluate=positive_judge)["accepted"])
    else:
        answer=step["accept"][0]+(" "+personal_name if step["kind"]=="personal" else "")
        test.assertTrue(planner.observe(step["id"],transcript=answer,confirmed=True,source=input_mode(step)))

