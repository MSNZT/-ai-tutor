"""Independent scoring for blind local STT experiments; never grades a lesson."""
from collections import defaultdict
import math
import statistics
import re
import unicodedata

def normalized(text):
    return " ".join(re.findall(r"[\w']+",unicodedata.normalize("NFKC",text).casefold().replace("’","'")))

def canonical(text):
    from course.lesson_planner import spoken_equivalent
    # Number / contraction / explicitly supported dialect rendering only.
    # No phonetic alias, no fuzzy matching to the reference.
    return spoken_equivalent(text)

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        next_row=[i]
        for j,y in enumerate(b,1):
            next_row.append(min(row[j]+1,next_row[-1]+1,row[j-1]+int(x!=y)))
        row=next_row
    return row[-1]

def score(case,output):
    text=output.get("text","")
    ok=output.get("status")=="ok"
    reference=case["reference"]
    # Preserve the raw hypotheses. An engine error cannot be a correct
    # rejection or a successful no-speech decision.
    a,b=normalized(reference),normalized(text)
    aa,bb=canonical(reference),canonical(text)
    target=case.get("target")
    match=bool(target is not None and ok and bb and bb==canonical(target))
    return {**output,"case_id":case["id"],"source":case["source"],"category":case["category"],
            "condition":case["condition"],"language":case["language"],"speaker":case.get("speaker"),
            "reference":reference,"target":target,"label":case.get("label","transcribe"),
            "audio_sha256":case["sha256"],"duration_s":case["duration_s"],
            "raw_exact":ok and a==b,"normalized_exact":ok and aa==bb,
            "word_errors":distance(a.split(),b.split()) if ok else len(a.split()),
            "reference_words":len(a.split()),"accepted":match,
            "no_speech_hallucination":bool(not a and ok and b)}

def p95(values):
    return sorted(values)[max(0,math.ceil(.95*len(values))-1)] if values else None

def summarize(rows):
    def group(rs):
        good=[r for r in rs if r["status"]=="ok"]
        positive=[r for r in rs if r["label"]=="positive"]
        negative=[r for r in rs if r["label"]=="negative"]
        silence=[r for r in rs if not normalized(r["reference"])]
        speech=[r for r in rs if normalized(r["reference"])]
        warm=[r for r in good if not r.get("cold") and isinstance(r.get("seconds"),(int,float))]
        secs=[r["seconds"] for r in warm]
        denom=sum(r["reference_words"] for r in speech)
        return {"n":len(rs),"unique_audio":len({r["audio_sha256"] for r in rs}),
                "engine_errors":len(rs)-len(good),
                "raw_exact":sum(r["raw_exact"] for r in speech),"normalized_exact":sum(r["normalized_exact"] for r in speech),
                "speech_n":len(speech),"wer":sum(r["word_errors"] for r in speech)/denom if denom else None,
                "positive_n":len(positive),"true_accept":sum(r["accepted"] for r in positive),
                "negative_n":len(negative),"false_accept":sum(r["accepted"] for r in negative),
                "negative_correct_reject":sum(r["status"]=="ok" and not r["accepted"] for r in negative),
                "silence_n":len(silence),"silence_correct":sum(r["status"]=="ok" and not normalized(r["text"]) for r in silence),
                "silence_hallucinations":sum(r["no_speech_hallucination"] for r in silence),
                "warm_n":len(secs),"median_s":statistics.median(secs) if secs else None,"p95_s":p95(secs),
                "warm_rtf":sum(secs)/sum(r["duration_s"] for r in warm) if warm else None}
    strata=defaultdict(list)
    for r in rows:
        for field in ("source","category","condition","language","speaker"):
            strata[field,str(r.get(field))].append(r)
    return {"overall":group(rows),"by_group":{f"{k}:{v}":group(rs) for (k,v),rs in sorted(strata.items())}}
