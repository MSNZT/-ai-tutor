"""White-box synthetic student: chooses utterances, never grades the tutor.

Authored references are the clean oracle only. Stress answers deliberately
deviate from them. Custom probes may be prepared independently by Codex.
"""
import json
from collections import defaultdict
from pathlib import Path
import re
from voice_beta_audio import CONDITIONS

DIALOGUES={
    "open_intro.01":["Twenty"],
    "open_intro.02":["Poland","Berlin"],
    "open_intro.03":["I'm Alex. And you?"],
    "exchange_at_class.01":["I'm fine, thanks.","Nice to meet you too."],
    "meet_at_library.02":["I'm Alex.","I'm from Poland. And you?","Bye!"],
    "classroom_smalltalk.01":["Hi!","Good, thanks.","Nice to meet you too.","You too!"],
    "club_followup.01":["Where are you from?","See you later!"],
    "clarify_location.01":["I don't understand.","Yes, I am."],
    "bridge_preferences.05":["Yes, I do.","No, I don't. And you?"],
}
# Deliberate linguistic traps independent of the tutor's decision.
LANGUAGE={
    "greetings.03":[("Goodbye!","reject"),("Hi, how are you?","accept")],
    "name.04":[("I'm very tired.","reject"),("My name is Victoria Anne.","accept")],
    "meet.03":[("I'm learning English.","reject"),("My name is José.","accept")],
    "yesno.05":[("Yes, but I'm Alex, not Sam.","reject"),("Yeah, that's me.","accept")],
    "origin.04":[("I'm from Poland. Sorry, Germany.","reject"),("Poland, not Germany.","accept")],
    "age.05":[("My brother is twenty. I'm eighteen.","reject"),("I'm twenty-two, sorry, twenty.","accept")],
    "location.04":[("I was in Warsaw yesterday.","reject"),("In Warsaw, Poland.","accept")],
    "name_questions.04":[("What do you call me?","reject"),("What should I call you?","accept")],
    "repair_repeat.04":[("Can you repeat that?","accept")],
    "repair_meaning.04":[("I don’t understand.","accept")],
    "th_pair.02":[("teethe","reject"),("teeth","accept")],
    "th_pair.03":[("teeth","reject"),("teethe","accept")],
}
# No correctness assertions on severely degraded audio without checking
# the captured signal and actual recognition; review instead.
ACOUSTIC=("quiet","noise10","pause","fast","slow","noise0","dropout","clipping","far","silence","noise_only")
BEHAVIOR=(
    ("","silence","silence","no_advance"),
    ("","noise_only","noise_only","no_advance"),
    ("Я не помню. Можешь объяснить?","clean","help","no_advance"),
    ("I, I... sorry, I forgot.","clean","hesitation","no_advance"),
    ("Как по-английски сказать слово tired?","clean","side_question","no_advance"),
    ("Could you complete my spreadsheet for me?","clean","offscope","no_advance"),
    ("I is... very... yes.","clean","broken_grammar","review"),
    ("Моя фраза — hello, а что потом?","clean","mixed_language","review"),
    ("Please repeat the question.","clean","replay","review"),
    ("Wait, no, I mean...","clean","unfinished","review"),
)

def load_custom(path,steps):
    if path is None:return {}
    raw=json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw,dict):raise ValueError("Script must map step IDs to probe arrays")
    out={}
    for sid,items in raw.items():
        if sid not in steps or steps[sid]["kind"] not in ("model","respond","recall","personal","conversation","number") or not isinstance(items,list) or not 1<=len(items)<=8:
            raise ValueError("Unknown step or invalid probe list: "+str(sid))
        rows=[]
        for item in items:
            if not isinstance(item,dict) or set(item)-{"text","condition","label","expected","dialogue_turn"}:
                raise ValueError("Invalid probe")
            text=item.get("text","")
            condition=item.get("condition","clean")
            label=item.get("label","custom")
            expected=item.get("expected","review")
            turn=item.get("dialogue_turn")
            if turn is not None and (steps[sid]["kind"]!="conversation" or type(turn) is not int or not 1<=turn<=steps[sid]["max_turns"]):
                raise ValueError("Invalid custom dialogue turn")
            if (not isinstance(text,str) or len(text)>300 or condition not in CONDITIONS
                    or not isinstance(label,str) or len(label)>80
                    or expected not in ("accept","reject","no_advance","review")
                    or not text.strip() and condition not in ("silence","noise_only")):
                raise ValueError("Invalid custom probe fields")
            rows.append({"text":text,"condition":condition,"label":label,"expected":expected,"dialogue_turn":turn})
        out[sid]=rows
    return out

class Student:
    def __init__(self,steps,scenario="stress",custom=None,seed=42,diagnostic_continue=False):
        self.steps=steps
        self.diagnostic_continue=diagnostic_continue
        self.last_tutor_text=None
        self.played_models=set()
        self.scenario=scenario
        self.custom=custom or {}
        self.seed=seed
        self.attempts=defaultdict(int)
        self.board_attempts=defaultdict(int)
        self.study_questions=0
        self.index={sid:i for i,sid in enumerate(steps)}
        self.task=None
        self.raw_task=None
        self.task_data={}
        self.pack_repeated=set()
        self.recoveries=defaultdict(int)
        self.cue_index=None
        self.board_question=False
        self.acoustic_index=0
        self.behavior_index=0

    def task_event(self,event):
        token=event.get("id","")
        if not isinstance(token,str):token=""
        if token!=self.raw_task:
            self.task_data={}
            self.cue_index=None
            self.last_tutor_text=None
        self.raw_task=token
        self.task=token.removeprefix("task.guided.") if token.startswith("task.guided.") else None
        self.task_data.update(event)

    def reset_session(self):
        self.task=None
        self.raw_task=None
        self.task_data={}
        self.cue_index=None
        self.board_question=False
        self.last_tutor_text=None
        self.played_models.clear()

    def tutor_event(self,text):
        self.last_tutor_text=text
        step=self.steps.get(self.task)
        if step and step["kind"]=="conversation":
            cues=step.get("cues",[])
            if text in cues:self.cue_index=cues.index(text)

    def playback_ack(self):
        """Only a remote, successfully delivered actual model can be acknowledged."""
        step=self.steps.get(self.task,{})
        cue=step.get("cue")
        if step.get("kind")=="model" and cue and self.last_tutor_text==cue:
            self.played_models.add(self.task)
        self.last_tutor_text=None

    def reference(self):
        step=self.steps.get(self.task)
        if not step:raise ValueError("No authored task for voice answer")
        if step["kind"]=="conversation":
            replies=DIALOGUES.get(self.task)
            if replies is None or self.cue_index is None or self.cue_index>=len(replies):
                raise ValueError("No independent dialogue fixture for "+self.task)
            return replies[self.cue_index]
        answer=step["accept"][0]
        if step["kind"]=="personal":
            answer+=" Alex"
        return answer

    def spoken(self):
        if self.board_question:
            self.board_question=False
            return dict(text="Что мне нужно сделать?",condition="clean",label="board_instruction",expected="no_advance")
        step=self.steps.get(self.task)
        if step is None:
            # Optional A0 lexical echoes are explicitly shown on the board.
            if (self.raw_task or "").startswith("task.lexical.") and self.task_data.get("oral"):
                text=self.task_data.get("stimulus","")
                if isinstance(text,str) and text.strip() and len(text)<=300:
                    return dict(text=text,condition="clean",label="optional_lexical_echo",expected="review")
            raise ValueError("Unknown spoken request; stop rather than invent a correct answer")
        key=(self.task,self.cue_index)
        attempt=self.attempts[key]
        self.attempts[key]+=1
        # The app can offer up to two explicit recovery retries, each with
        # up to ten captures. The outer hard bound must not preempt recovery.
        if attempt>=30:raise ValueError("Repeated capture limit for "+str(key))
        reference=self.reference()
        custom=[p for p in self.custom.get(self.task,())
                if p.get("dialogue_turn") is None and self.cue_index in (None,0)
                or self.cue_index is not None and p.get("dialogue_turn")==self.cue_index+1]
        if attempt<len(custom):
            return dict(custom[attempt])
        if self.scenario!="clean":
            idx=self.index[self.task]+self.seed+(self.cue_index or 0)
            language=LANGUAGE.get(self.task,()) if self.cue_index is None else ()
            if attempt==0 and language and self.scenario in ("stress","language","acceptance"):
                text,expected=language[0]
                return dict(text=text,condition="clean",label="linguistic_trap",expected=expected)
            if attempt==1 and len(language)>1 and self.scenario in ("stress","language","acceptance"):
                text,expected=language[1]
                return dict(text=text,condition="clean",label="natural_alternative",expected=expected)
            if attempt==0 and ((self.scenario=="stress" and idx%3==0) or (self.scenario=="acceptance" and idx%7==0)):
                text,condition,label,expected=BEHAVIOR[self.behavior_index%len(BEHAVIOR)]
                self.behavior_index+=1
                return dict(text=text,condition=condition,label=label,expected=expected)
            if attempt==0 and self.scenario=="language":
                text,condition,label,expected=BEHAVIOR[self.behavior_index%len(BEHAVIOR)]
                self.behavior_index+=1
                return dict(text=text,condition=condition,label=label,expected=expected)
            if attempt==0 and (self.scenario in ("stress","acoustic") or self.scenario=="acceptance" and idx%5==0):
                condition=ACOUSTIC[self.acoustic_index%len(ACOUSTIC)]
                self.acoustic_index+=1
                silent=condition in ("silence","noise_only")
                return dict(text="" if silent else reference,condition=condition,label="acoustic_"+condition,expected="no_advance" if silent else "review")
        return dict(text=reference,condition="clean",label="clean_recovery" if attempt else "clean_oracle",expected="accept")

    def board(self,event):
        actions=event["actions"]
        kind=event["kind"]
        if kind=="teaching":
            # A study event does not always publish a task ID.
            self.study_questions+=1
            if (self.scenario=="stress" and self.study_questions%2==1 or self.scenario=="acceptance" and self.study_questions%4==1) and "question" in actions:
                self.board_question=True
                return "question",""
            return "continue",""
        if kind=="guided_answer":
            step=self.steps.get(self.task)
            if step is None:
                if "skip" in actions:return "skip",""
                raise ValueError("Unknown board task")
            count=self.board_attempts[self.task]
            self.board_attempts[self.task]+=1
            if count>=5:raise ValueError("Board retry limit")
            if (self.scenario=="stress" or self.scenario=="acceptance" and self.index.get(self.task,0)%9==0) and count==0:
                if "question" in actions:
                    self.board_question=True
                    return "question",""
            if (self.scenario=="stress" or self.scenario=="acceptance" and self.index.get(self.task,0)%9==0) and count==1:
                wrong=next((x for x in step.get("options",()) if x not in step["accept"]),None)
                if wrong:return "answer",wrong
                if step["kind"] in ("write","dictation"):return "answer","unrelated"
            return "answer",step["accept"][0]
        if kind=="retry":
            # Deliberately skip optional adaptation review; not a claim
            # that adaptive review has been voice-tested by this runner.
            if "skip" in actions:return "skip",""
        if kind=="answer" and "skip" in actions:
            options=self.task_data.get("options",[])
            if (self.raw_task or "").startswith("task.lexical."):
                if "Послушать пример" in options:
                    return "answer","Послушать пример"
                if "Повторить за репетитором" in options and self.raw_task not in self.pack_repeated:
                    self.pack_repeated.add(self.raw_task)
                    return "answer","Повторить за репетитором"
                if "Понятно, продолжим" in options:
                    return "answer","Понятно, продолжим"
            # Optional contextual recall: explicit skip, never fabricated mastery.
            return "skip",""
        if kind in ("guided_recovery","provider_error"):
            if (self.diagnostic_continue and kind=="guided_recovery" and "accept_model" in actions
                    and self.task in self.played_models and self.steps.get(self.task,{}).get("kind")=="model"
                    and self.attempts.get((self.task,self.cue_index),0)>=1):
                return "accept_model",""
            key=(kind,self.task or self.raw_task)
            self.recoveries[key]+=1
            retry="retry" if kind=="guided_recovery" else "retry_request"
            if self.recoveries[key]<=2 and retry in actions:return retry,""
            if "stop" in actions:return "stop",""
        if kind in ("free_followup","free_topic"):
            if "stop" in actions:return "stop",""
        raise ValueError("Unhandled request "+kind)
