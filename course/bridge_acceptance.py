"""Supplementary supervised A0 bridge pilot; no learner DB or level award.

Public tasks and private examiner material are deliberately separate.
Only a human-supervised observation is accepted; this is not desktop routing,
an acoustic scoring engine, or a replacement for the existing 57 pairs.
"""
import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import re
from pathlib import Path

PUBLIC="authoring/assessment/a0_bridge_pilot_public.json"
PRIVATE="authoring/assessment/a0_bridge_pilot_examiner.json"
STAGES=("initial","delayed")
TOPICS=("price","weekday","date","menu","order","interaction")
RATINGS=("demonstrated","not_demonstrated","uncertain")
MIN_DELAY_HOURS=24


def _digest(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,
                                     separators=(",",":")).encode()).hexdigest()


def _fields(obj,expected):
    if not isinstance(obj,dict) or set(obj)!=set(expected):
        raise ValueError("Invalid bridge pilot fields")


def _text(value):
    return isinstance(value,str) and bool(value.strip()) and len(value)<=3000


def _timestamp(value):
    if not isinstance(value,str):
        raise ValueError("Explicit timestamp required")
    result=datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")
    return result


class BridgePilot:
    def __init__(self,root):
        root=Path(root)
        public=json.loads((root/PUBLIC).read_bytes())
        private=json.loads((root/PRIVATE).read_bytes())
        _fields(public,("schema_version","status","scope","forms"))
        _fields(private,("schema_version","status","forms"))
        if any(x["schema_version"]!=1 or x["status"]!="draft" for x in (public,private)) or public["scope"]!="supervised_pre_a1_bridge_pilot":
            raise ValueError("Invalid bridge pilot version/scope")
        if (not isinstance(public["forms"],list) or not isinstance(private["forms"],list)
                or len(public["forms"])!=2 or len(private["forms"])!=2):
            raise ValueError("Two bridge pilot forms required")
        self._forms={}
        self._keys={}
        seen=set()
        prior={}
        for stage,form,key_form in zip(STAGES,public["forms"],private["forms"]):
            _fields(form,("id","stage","tasks"))
            _fields(key_form,("id","keys"))
            fid="a0.bridge."+stage
            if (form["id"]!=fid or form["stage"]!=stage or key_form["id"]!=fid
                    or not isinstance(form["tasks"],list) or not isinstance(key_form["keys"],list)
                    or len(form["tasks"])!=len(TOPICS) or len(key_form["keys"])!=len(TOPICS)):
                raise ValueError("Invalid bridge pilot form")
            self._forms[stage]=form
            self._keys[stage]={}
            for topic,task,key in zip(TOPICS,form["tasks"],key_form["keys"]):
                _fields(task,("id","topic","modality","prompt","stimulus","options"))
                tid=fid+"."+topic
                mode="listening_choice" if topic in TOPICS[:3] else "reading_choice" if topic=="menu" else "dialogue"
                if (task["id"]!=tid or tid in seen or task["topic"]!=topic or task["modality"]!=mode
                        or not _text(task["prompt"]) or not isinstance(task["stimulus"],str)
                        or not isinstance(task["options"],list) or key.get("id")!=tid):
                    raise ValueError("Invalid bridge pilot task")
                seen.add(tid)
                if mode=="dialogue":
                    _fields(key,("id","components","context"))
                    if task["options"] or not _text(key["context"]) or not isinstance(key["components"],list):
                        raise ValueError("Invalid bridge dialogue")
                    expected=("request","price_question","price_understood","thanks") if topic=="order" else ("first_answer","second_answer","reciprocal_question")
                    for component in key["components"]:
                        _fields(component,("id","criterion"))
                        if not _text(component["criterion"]):
                            raise ValueError("Missing component criterion")
                    if tuple(x["id"] for x in key["components"])!=expected:
                        raise ValueError("Invalid bridge dialogue components")
                else:
                    _fields(key,("id","correct","cue"))
                    options=task["options"]
                    if (len(options)!=3 or not all(_text(x) for x in options) or len(set(options))!=3
                            or key["correct"] not in options or not isinstance(key["cue"],str)):
                        raise ValueError("Invalid bridge choice key")
                    if mode=="listening_choice" and (task["stimulus"] or not _text(key["cue"])):
                        raise ValueError("Listening cue must remain private")
                    if mode=="reading_choice" and (not task["stimulus"] or key["cue"]):
                        raise ValueError("Reading task requires visible text, not audio")
                if stage=="initial":
                    prior[topic]=(task,key)
                else:
                    earlier,earlier_key=prior[topic]
                    if task["prompt"]==earlier["prompt"] or (mode=="listening_choice" and key["cue"]==earlier_key["cue"]) or (mode=="reading_choice" and task["stimulus"]==earlier["stimulus"]) or (mode=="dialogue" and key["context"]==earlier_key["context"]):
                        raise ValueError("Reused initial bridge context")
                self._keys[stage][tid]=key

    def public_form(self,stage):
        if stage not in self._forms:
            raise ValueError("Unknown bridge stage")
        return deepcopy(self._forms[stage])

    def examiner_form(self,stage):
        """Trusted examiner only; never use as a student/UI payload."""
        if stage not in self._keys:
            raise ValueError("Unknown bridge stage")
        return {"form_id":self._forms[stage]["id"],"keys":deepcopy(list(self._keys[stage].values()))}

    def form_hash(self,stage):
        return _digest([self.public_form(stage),self.examiner_form(stage)])

    def review(self,stage,observations,*,participant,reviewer,observed_at,previously_exposed):
        """Review caller-attested human observations; no raw speech retention.

        A correct answer with assistance is not independent. An interrupted or
        unverified playback is uncertain, not a language failure. This API
        does not authenticate the reviewer or automatically prove exposure.
        """
        timestamp=_timestamp(observed_at)
        if not isinstance(participant,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",participant):
            raise ValueError("Opaque pilot participant identifier required")
        if not _text(reviewer) or not isinstance(previously_exposed,(list,tuple,set)) or any(not isinstance(x,str) for x in previously_exposed):
            raise ValueError("Named reviewer and prior exposure inventory required")
        form=self.public_form(stage)
        tasks={x["id"]:x for x in form["tasks"]}
        if not isinstance(observations,dict) or set(observations)!=set(tasks):
            raise ValueError("One observation per task required")
        if set(tasks)&set(previously_exposed):
            raise ValueError("Bridge form previously exposed")
        results=[]
        for tid,t in tasks.items():
            row=observations[tid]
            key=self._keys[stage][tid]
            mode=t["modality"]
            if mode=="dialogue":
                _fields(row,("assisted","ratings","human_heard","technical_failure"))
                expected={c["id"] for c in key["components"]}
                ratings=row["ratings"]
                if not isinstance(ratings,dict) or set(ratings)!=expected or any(v not in RATINGS for v in ratings.values()) or type(row["human_heard"]) is not bool:
                    raise ValueError("Explicit human component review required")
                ratings=dict(ratings)
                available=row["human_heard"]
            else:
                _fields(row,("assisted","answer","delivered","technical_failure"))
                if type(row["delivered"]) is not bool or not isinstance(row["answer"],str):
                    raise ValueError("Explicit delivery and answer required")
                if row["answer"] and row["answer"] not in t["options"]:
                    raise ValueError("Answer not in public choices")
                available=row["delivered"]
                ratings={"choice":"demonstrated" if row["answer"]==key["correct"] else "not_demonstrated" if row["answer"] else "uncertain"}
            if type(row["assisted"]) is not bool or type(row["technical_failure"]) is not bool:
                raise ValueError("Explicit assistance and technical status required")
            if row["technical_failure"] or not available:
                ratings={k:"uncertain" for k in ratings}
            results.append({"id":tid,"topic":t["topic"],"ratings":ratings,
                            "assisted":row["assisted"],"independent_demonstrated":not row["assisted"] and all(v=="demonstrated" for v in ratings.values())})
        return {"scope":"supervised_bridge_pilot","form_id":form["id"],"stage":stage,
                "form_sha256":self.form_hash(stage),"observed_at":timestamp.isoformat(),
                "participant":participant,"reviewer":reviewer,"tasks":results,"level_awarded":None,
                "acoustic_status":"not_assessed","release_evidence":False}

    def paired_report(self,initial,delayed):
        """Summarize two reviewed forms; no promotion or automatic release."""
        for stage,report in zip(STAGES,(initial,delayed)):
            if (report.get("scope")!="supervised_bridge_pilot" or report.get("stage")!=stage
                    or report.get("form_id")!="a0.bridge."+stage or report.get("form_sha256")!=self.form_hash(stage)
                    or report.get("level_awarded") is not None or report.get("release_evidence") is not False):
                raise ValueError("Bridge report does not match the reviewed form")
            expected=self.public_form(stage)["tasks"]
            rows=report.get("tasks",[])
            if not isinstance(rows,list) or len(rows)!=len(expected):
                raise ValueError("Incomplete bridge report")
            for row,task in zip(rows,expected):
                if row.get("id")!=task["id"] or row.get("topic")!=task["topic"] or type(row.get("assisted")) is not bool:
                    raise ValueError("Bridge report task mismatch")
                ratings=row.get("ratings")
                key=self._keys[stage][task["id"]]
                required={c["id"] for c in key["components"]} if task["modality"]=="dialogue" else {"choice"}
                if not isinstance(ratings,dict) or set(ratings)!=required or any(v not in RATINGS for v in ratings.values()) or row.get("independent_demonstrated") is not (not row["assisted"] and all(v=="demonstrated" for v in ratings.values())):
                    raise ValueError("Bridge report ratings mismatch")
        participant=initial.get("participant")
        if not isinstance(participant,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",participant) or delayed.get("participant")!=participant:
            raise ValueError("Bridge reports must refer to the same participant")
        hours=(_timestamp(delayed["observed_at"])-_timestamp(initial["observed_at"])).total_seconds()/3600
        if hours<MIN_DELAY_HOURS:
            raise ValueError("Delayed form requires at least 24 hours")
        topics={a["topic"]:a["independent_demonstrated"] and b["independent_demonstrated"]
                for a,b in zip(initial["tasks"],delayed["tasks"])}
        return {"scope":"supervised_bridge_pilot","participant":participant,"delay_hours":hours,"topics":topics,
                "needs_followup":[k for k,v in topics.items() if not v],
                "level_awarded":None,"release_evidence":False}


def inventory(root):
    root=Path(root)
    if not (root/PUBLIC).exists() and not (root/PRIVATE).exists():
        return None
    pilot=BridgePilot(root)
    return {"forms":2,"tasks":sum(len(pilot.public_form(s)["tasks"]) for s in STAGES),
            "topics":list(TOPICS),"desktop_integrated":False,"learner_results":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--stage",choices=STAGES)
    parser.add_argument("--examiner",action="store_true",help="Private supervisor material; never show to learner")
    parser.add_argument("--review",type=Path,help="Local human observation JSON")
    parser.add_argument("--pair",nargs=2,type=Path,metavar=("INITIAL","DELAYED"),help="Summarize two local review reports")
    args=parser.parse_args()
    if args.pair and (args.stage or args.examiner or args.review):
        parser.error("--pair is separate from stage operations")
    if (args.examiner or args.review) and not args.stage or args.examiner and args.review:
        parser.error("Choose either --examiner or --review with --stage")
    if args.pair:
        pilot=BridgePilot(args.root)
        result=pilot.paired_report(*(json.loads(path.read_bytes()) for path in args.pair))
    elif args.stage:
        pilot=BridgePilot(args.root)
        if args.review:
            payload=json.loads(args.review.read_bytes())
            _fields(payload,("participant","reviewer","observed_at","previously_exposed","observations"))
            result=pilot.review(args.stage,**payload)
        else:
            result=pilot.examiner_form(args.stage) if args.examiner else pilot.public_form(args.stage)
    else:
        result=inventory(args.root)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
