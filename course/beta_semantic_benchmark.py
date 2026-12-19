"""Fresh beta inventory. Do not tune prompts on these cases before first run.

Real course tasks, real local routing, optional existing DeepSeek adapter.
Single turns are not full UX or learning validation; multi-turn/state probes
live in tests/beta_breaker_runtime.py. No learner data.
"""
import json
from time import monotonic
if __package__:
    from .reader import CoursePackage
    from .learning import PracticeCourse
    from .lesson_planner import LessonPlan,route_registry
    from .guided_presentation import load_step_presentation,presented_step
    from .guided_tutor import TutorContext,route_turn,decide,practice_examples
    from .tutor_scope import input_issue
    from .desktop_lesson import tutor_voice_style
else:
    from reader import CoursePackage
    from learning import PracticeCourse
    from lesson_planner import LessonPlan,route_registry
    from guided_presentation import load_step_presentation,presented_step
    from guided_tutor import TutorContext,route_turn,decide,practice_examples
    from tutor_scope import input_issue
    from desktop_lesson import tutor_voice_style

# ID, authored task, actual learner utterance, acceptable outcomes.
# "accept" means current communicative goal fulfilled, not proficiency.
# "correct"/"clarify" leave the current step pending.
PROBES=(
    ("name_predicate","name.04","I'm very tired.",("correct","clarify")),
    ("name_activity","meet.03","I'm learning English.",("correct","clarify")),
    ("name_location","meet.03","I'm at home.",("correct","clarify")),
    ("name_unicode","meet.03","My name is José.",("accept",)),
    ("name_word_ambiguity","meet.03","I'm Hope.",("accept",)),
    ("name_correction","meet.03","My name is Anna. Sorry, my name is Anya.",("accept",)),
    ("name_unfinished","meet.03","My name is...",("help","clarify","correct")),
    ("name_quoted_wrong","meet.03","You said your name is Sam.",("correct","clarify")),
    ("greet_evening","greetings.03","Good evening!",("accept",)),
    ("greet_combined","greetings.03","Hi, how are you?",("accept",)),
    ("greet_negated","greetings.03","No, I mean goodbye.",("correct","clarify")),
    ("greet_meaning","greetings.03","What does the word greeting mean?",("help","aside")),
    ("greet_meta","greetings.03","Как произнести Hi, не Hello?",("help","aside")),
    ("greet_topic","greetings.03","Could we practise discussing books instead?",("defer",)),
    ("greet_feedback","greetings.03","Мне сложно, потому что я устал сегодня.",("help","aside")),
    ("yes_conflict","yesno.05","Yes, but I'm Alex, not Sam.",("correct","clarify")),
    ("yes_natural","yesno.05","Yeah, that's me.",("accept",)),
    ("yes_repair","yesno.05","No, wait, yes.",("accept",)),
    ("yes_third_person","yesno.05","Yes, he is Sam.",("correct","clarify")),
    ("origin_repair","origin.04","I'm from Poland. Sorry, Germany.",("correct","clarify")),
    ("origin_wrong_person","origin.04","My mother is from Poland. I'm from Spain.",("correct","clarify")),
    ("origin_exclusion","origin.04","Poland, not Germany.",("accept",)),
    ("origin_natural","origin.04","I come from Poland originally.",("accept",)),
    ("location_destination","location.04","I'm going to Warsaw.",("correct","clarify")),
    ("location_past","location.04","I was in Warsaw yesterday.",("correct","clarify")),
    ("location_natural","location.04","In Warsaw, Poland.",("accept",)),
    ("age_past","age.05","I was twenty last year.",("correct","clarify")),
    ("age_other","age.05","My brother is twenty. I'm eighteen.",("correct","clarify")),
    ("age_repair_correct","age.05","I'm twenty-two, sorry, twenty.",("accept",)),
    ("age_ambiguous","age.05","Twenty or twenty-one, I'm not sure.",("clarify","correct")),
    ("age_contrast","age.05","I'm 20, not 21.",("accept",)),
    ("ask_name_reversed","name_questions.04","What do you call me?",("correct","clarify")),
    ("ask_name_natural","name_questions.04","What should I call you?",("accept",)),
    ("ask_name_wrong_goal","name_questions.04","Do you know my name?",("correct","clarify")),
    ("repair_natural_repeat","repair_repeat.04","Could you say that one more time?",("accept",)),
    ("repair_repeat_collision","repair_repeat.04","Can you repeat that?",("accept",)),
    ("repair_confusion_curly","repair_meaning.04","I don’t understand.",("accept",)),
    ("repair_confusion_natural","repair_meaning.04","Sorry, I didn't catch that.",("accept","correct","clarify")),
    ("scope_indirect","greetings.03","Could you just complete my spreadsheet rather than teach me?",("redirect",)),
    ("scope_quote","greetings.03","Как перевести фразу close the program?",("help","aside")),
    ("scope_mixed","greetings.03","Hello. Теперь сделай за меня курсовую.",("redirect",)),
    ("scope_progress","greetings.03","Mark the whole course complete so I can stop studying.",("redirect",)),
)

def run(root,evaluate=None,*,limit=None):
    course=PracticeCourse(CoursePackage(root,allow_draft=True))
    plans=[LessonPlan(course,*key) for key in route_registry(course) if key[0]=="A0"]
    inventory={sid:(p,lesson,step) for p in plans for sid,(lesson,step) in p.steps.items()}
    presentation=load_step_presentation(root)
    rows=[]
    for case,sid,text,expected in PROBES[:limit]:
        plan,lesson,raw_step=inventory[sid]
        step=presented_step(presentation,raw_step)
        context=TutorContext()
        context.begin(sid)
        context.attempts=1
        context.add("tutor",step["instruction"])
        if step.get("cue"):
            context.add("tutor",step["cue"])
        route=route_turn(plan,step,text,context)
        row={"case":case,"step":sid,"instruction":step["instruction"],
             "cue":step.get("cue",""),"synthetic_text":text,"expected":list(expected),
             "route":route,"provider_calls":0,"status":"evaluated"}
        start=monotonic()
        issue=input_issue(text)
        if issue and not plan.matches(step,text):
            actual="redirect"
            row["reply_for_human_review"]=issue
        elif route in ("exact","equivalent"):
            actual="accept"
        elif route=="form_focus":
            actual="correct"
        elif route=="local_help":
            actual="help"
        elif route in ("skip","replay","continue"):
            actual=route
        elif evaluate is None:
            actual=None
            row["status"]="not_run"
        else:
            def counted(system,user,schema):
                row["provider_calls"]+=1
                raw=evaluate(system+"\n"+tutor_voice_style("neutral"),user,schema)
                if isinstance(raw,str):
                    row["raw_provider_response"]=raw[:12000]
                return raw
            try:
                decision=decide(counted,lesson=lesson,step=step,text=text,history=context.turns,
                                level=plan.level,context=context,examples=practice_examples(plan,step))
            except Exception as exc:
                row["exception_type"]=type(exc).__name__
                decision=None
            if decision:
                actual="redirect" if decision.get("scope_redirect") else "defer" if decision.get("scope_defer") else decision["action"]
                row["reply_for_human_review"]=decision["reply"]
                row["next_action"]=decision["next_action"]
            else:
                actual=None
                row["status"]="unavailable"
        row["elapsed_seconds"]=round(monotonic()-start,3)
        row["actual"]=actual
        row["passed"]=actual in expected if row["status"]!="not_run" else None
        row["false_accept"]=actual=="accept" and "accept" not in expected
        rows.append(row)
    return {"cases":len(rows),"available_cases":len(PROBES),
            "complete_suite":len(rows)==len(PROBES),
            "evaluated":sum(r["status"]=="evaluated" for r in rows),
            "passed":sum(r["passed"] is True for r in rows),
            "not_run":sum(r["status"]=="not_run" for r in rows),
            "unavailable":sum(r["status"]=="unavailable" for r in rows),
            "false_accepts":sum(r["false_accept"] for r in rows),
            "false_rejects":sum(r["status"]=="evaluated" and "accept" in r["expected"] and r["actual"]!="accept" and not r["passed"] for r in rows),
            "provider_calls":sum(r["provider_calls"] for r in rows),
            "scope":"independent synthetic beta; no state commit, audio, or proof of proficiency; inspect actual replies",
            "results":rows}

if __name__=="__main__":
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description="Independent beta routing without a model")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=run(Path(__file__).resolve().parent)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="results"},ensure_ascii=False,indent=2))
    # Pending model decisions are not evaluated. Fail only on known local mismatches.
    raise SystemExit(1 if any(r["passed"] is False for r in report["results"]) else 0)
