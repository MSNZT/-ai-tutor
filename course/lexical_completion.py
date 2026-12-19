"""Fixed lexical completion budget and local frequency-gap audit.

Read-only; no provider, learner DB, imported corpus material or auto-leveling.
All reference-derived reports remain outside the repository.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import re
from collections import Counter
from pathlib import Path

if __package__:
    from .lexical_breadth_audit import inventory, normal, LEVELS
    from .grammar_lexical_focus import summarize_focus
else:
    from lexical_breadth_audit import inventory, normal, LEVELS
    from grammar_lexical_focus import summarize_focus

ROOT=Path(__file__).resolve().parent
POLICY="lexical_completion_policy.json"
WORD=re.compile(r"[a-z]+(?:-[a-z]+)*\Z")

def policy(root):
    p=json.loads((Path(root)/POLICY).read_bytes())
    if (p["schema_version"]!=1 or p["metric"]!="canonical_standalone_headwords_v1"
            or p["language"]!="en" or tuple(p["cumulative_headword_targets"])!=LEVELS
            or any(type(v) is not int or v<1 for v in p["cumulative_headword_targets"].values())):
        raise ValueError("Invalid lexical completion policy")
    targets=list(p["cumulative_headword_targets"].values())
    if targets!=sorted(set(targets)):
        raise ValueError("Targets must strictly increase")
    if not 0<p["b2_productive_headword_minimum"]<=p["b2_productive_headword_aim"]<=targets[4]:
        raise ValueError("Invalid productive target")
    aliases=p["aliases"]
    if any(not WORD.fullmatch(k) or not WORD.fullmatch(v) or k==v or v in aliases
           for k,v in aliases.items()):
        raise ValueError("Alias groups must be explicit, flat and canonical")
    return p

def canonical_form(expression,p):
    word=normal(expression)
    if not WORD.fullmatch(word) or word in p["excluded_forms"]:
        return None
    return p["aliases"].get(word,word)

def headword(sense,p):
    if sense["pos"] not in p["eligible_pos"]:
        return None
    return canonical_form(sense["expression"],p)

def summarize(senses,p):
    words={}
    levels={}
    totals=p["cumulative_headword_targets"]
    for level in LEVELS:
        rows=[s for s in senses if s["level"]==level]
        counts=Counter()
        for s in rows:
            h=headword(s,p)
            if h is None:
                if s["pos"]=="number":
                    counts["number_records"]+=1
                elif " " in normal(s["expression"]):
                    counts["multiword_records"]+=1
                else:
                    counts["excluded_records"]+=1
                continue
            counts["headword_sense_records"]+=1
            w=words.setdefault(h,{"first_level":level,"productive_first_level":None,
                                   "sense_ids":[],"forms":set()})
            w["sense_ids"].append(s["id"])
            w["forms"].add(normal(s["expression"]))
            if s["learning_target"]=="productive_target" and w["productive_first_level"] is None:
                w["productive_first_level"]=level
        productive=sum(w["productive_first_level"] is not None for w in words.values())
        levels[level]={"level_sense_records":len(rows),
                       **{k:counts[k] for k in ("headword_sense_records","number_records",
                                               "multiword_records","excluded_records")},
                       "cumulative_headwords":len(words),
                       "cumulative_productive_headwords":productive,
                       "cumulative_receptive_only_headwords":len(words)-productive,
                       "target":totals[level],"gap":max(0,totals[level]-len(words)),
                       "numeric_target_met":len(words)>=totals[level]}
    for w in words.values():
        w["forms"]=sorted(w["forms"])
    b2=levels["B2"]
    return {"metric":p["metric"],"levels":levels,"headwords":dict(sorted(words.items())),
            "b2_productive_minimum":p["b2_productive_headword_minimum"],
            "b2_productive_aim":p["b2_productive_headword_aim"],
            "b2_productive_gap":max(0,p["b2_productive_headword_minimum"]-
                                     b2["cumulative_productive_headwords"]),
            "b2_numeric_gate_met":b2["numeric_target_met"] and
                                  b2["cumulative_productive_headwords"]>=p["b2_productive_headword_minimum"],
            "c1_numeric_gate_met":levels["C1"]["numeric_target_met"],
            "release_ready":False,
            "warning":p["counting_note"]+" "+p["completion_note"]}

def report(root=ROOT):
    p=policy(root)
    result=summarize(inventory(root,"C1"),p)
    result["grammar_focus"]=summarize_focus(root,result["headwords"])
    return result

def _table(path,delimiter):
    raw=Path(path).read_bytes()
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")),delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("Missing reference headers")
    reader.fieldnames=[h.strip().casefold() for h in reader.fieldnames]
    if len(set(reader.fieldnames))!=len(reader.fieldnames):
        raise ValueError("Duplicate reference headers")
    return raw,reader

def ranked_reference(path,p,word_column="word",rank_column="rank"):
    """Read an explicit ranked list; no inference of rank from row order."""
    raw,reader=_table(path,",")
    word_column=word_column.strip().casefold()
    rank_column=rank_column.strip().casefold()
    if not {word_column,rank_column}<=set(reader.fieldnames):
        raise ValueError("Ranked CSV headers do not match: "+str(reader.fieldnames))
    rows={}
    seen=set()
    for row in reader:
        expression=normal(row[word_column] or "")
        try:
            rank=int(row[rank_column] or "")
        except (ValueError,TypeError) as exc:
            raise ValueError(f"Invalid rank at row {reader.line_num}") from exc
        if not expression or rank<1 or expression in seen:
            raise ValueError(f"Missing/duplicate word or invalid rank at row {reader.line_num}")
        seen.add(expression)
        h=canonical_form(expression,p)
        if h and (h not in rows or rank<rows[h]["rank"]):
            rows[h]={"headword":h,"source_form":expression,"rank":rank}
    return sorted(rows.values(),key=lambda x:(x["rank"],x["headword"])),hashlib.sha256(raw).hexdigest()

def efllex_reference(path,p,*,diagnostics=None):
    """Merge repeated normalized lemma/POS signals by maximum, never by sum.

    EFLLex may repeat a lemma/POS or contain forms that collide under NFKC
    and case folding. These are not additional lexical targets. Validate
    every row, including duplicates, before reducing it to a frequency
    proxy; the original file and its SHA-256 are unchanged.
    """
    raw,reader=_table(path,"\t")
    bands=LEVELS[1:]
    columns={l:"level_freq@"+l.lower() for l in bands}
    if not {"word","tag","total_freq@total",*columns.values()}<=set(reader.fieldnames):
        raise ValueError("Unsupported EFLLex headers: "+str(reader.fieldnames))
    rows={}
    seen=set()
    stats={"source_rows":0,"duplicate_lemma_pos_rows":0,"excluded_or_zero_frequency_rows":0}
    for row in reader:
        stats["source_rows"]+=1
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f"Unexpected TSV field count at row {reader.line_num}")
        expression=normal(row["word"] or "")
        tag=(row["tag"] or "").strip()
        if not expression:
            raise ValueError(f"Missing EFLLex word at row {reader.line_num}")
        if not tag:
            raise ValueError(f"Missing EFLLex POS tag at row {reader.line_num}")
        key=(expression,tag)
        if key in seen:
            stats["duplicate_lemma_pos_rows"]+=1
        seen.add(key)
        try:
            frequencies={l:float(row[c]) for l,c in columns.items()}
            total=float(row["total_freq@total"])
        except (ValueError,TypeError) as exc:
            raise ValueError(f"Invalid frequency at row {reader.line_num}") from exc
        if any(not math.isfinite(v) or v<0 for v in [total,*frequencies.values()]):
            raise ValueError(f"Invalid frequency at row {reader.line_num}")
        h=canonical_form(expression,p)
        if h is None or not any(frequencies.values()):
            stats["excluded_or_zero_frequency_rows"]+=1
            continue
        entry=rows.setdefault(h,{"headword":h,"reference_pos":set(),
                                 "band_max":{l:0.0 for l in bands},"total_max":0.0})
        entry["reference_pos"].add(tag)
        for l,v in frequencies.items():
            entry["band_max"][l]=max(entry["band_max"][l],v)
        entry["total_max"]=max(entry["total_max"],total)
    for entry in rows.values():
        entry["reference_pos"]=sorted(entry["reference_pos"])
    stats["unique_lemma_pos_pairs"]=len(seen)
    stats["canonical_headwords"]=len(rows)
    if diagnostics is not None:
        diagnostics.update(stats)
    return list(rows.values()),hashlib.sha256(raw).hexdigest()

def placement(row,headwords,through,focus=None):
    current=headwords.get(row["headword"])
    if current is None or LEVELS.index(current["first_level"])>LEVELS.index(through):
        grammar=(focus or {}).get(row["headword"])
        if grammar and LEVELS.index(grammar["level"])<=LEVELS.index(through):
            return "explicit_grammar_focus_review_sense"
    if current is None:
        return "missing_exact_headword"
    if LEVELS.index(current["first_level"])>LEVELS.index(through):
        return "later_only_review_placement"
    return "authored_headword_present_not_mastery"

def reference_report(root,through,ngsl=None,efllex=None,limit=500,
                     word_column="word",rank_column="rank"):
    if through not in LEVELS or type(limit) is not int or not 1<=limit<=5000:
        raise ValueError("Invalid reference scope or limit")
    p=policy(root)
    authored=report(root)
    h=authored["headwords"]
    focus=authored["grammar_focus"]["links"]
    result={"scope_through":through,"sources":[],"candidate_rows":[],"grammar_focus_rows":[],
            "warning":"Reference rank is a prioritization signal, not CEFR placement or a verified sense. "
                      "Do not copy source material to the original course; review meaning, level and rights first."}
    rows={}
    if ngsl:
        raw,digest=ranked_reference(ngsl,p,word_column,rank_column)
        statuses=Counter(placement(r,h,through,focus) for r in raw)
        result["sources"].append({"name":"NGSL 1.2 ranked reference (caller-supplied CSV)",
            "attribution":"Charles Browne, Brent Culligan, Joseph Phillips",
            "source":"https://www.newgeneralservicelist.com/new-general-service-list",
            "license":"CC-BY-SA-4.0","sha256":digest,"canonical_rows":len(raw),
            "status_counts":dict(statuses)})
        for r in raw:
            rows[r["headword"]]={"headword":r["headword"],"ngsl":r}
    if efllex:
        diagnostics={}
        raw,digest=efllex_reference(efllex,p,diagnostics=diagnostics)
        band="A1" if through=="A0" else through
        eligible=[r for r in raw if r["band_max"][band]>0]
        statuses=Counter(placement(r,h,through,focus) for r in eligible)
        result["sources"].append({"name":"EFLLex local TSV",
            "attribution":"Luise Dürlich and Thomas François (2018), UCLouvain",
            "source":"https://cental.uclouvain.be/cefrlex/efllex/download/",
            "license":"CC-BY-NC-SA-4.0","sha256":digest,"canonical_rows":len(raw),
            "band_used":band,"positive_band_rows":len(eligible),"status_counts":dict(statuses),
            "import_diagnostics":diagnostics})
        for r in eligible:
            entry=rows.setdefault(r["headword"],{"headword":r["headword"]})
            entry["efllex"]=r
    def order(r):
        f=r.get("efllex",{})
        band="A1" if through=="A0" else through
        return (r.get("ngsl",{}).get("rank",10**12),
                -f.get("band_max",{}).get(band,0),-f.get("total_max",0),r["headword"])
    candidates=[]
    grammar_rows=[]
    for r in sorted(rows.values(),key=order):
        status=placement(r,h,through,focus)
        if status=="authored_headword_present_not_mastery":
            continue
        row=dict(r,status=status,first_authored_level=h.get(r["headword"],{}).get("first_level"))
        if status=="explicit_grammar_focus_review_sense":
            grammar_rows.append(dict(row,grammar_focus=focus[r["headword"]]))
        else:
            candidates.append(row)
    result["uncovered_or_later_headwords"]=len(candidates)
    result["grammar_focus_without_standalone_at_level"]=len(grammar_rows)
    result["grammar_focus_rows"]=grammar_rows[:limit]
    result["candidate_rows"]=candidates[:limit]
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT)
    parser.add_argument("--through",choices=LEVELS,default="B2")
    parser.add_argument("--ngsl",type=Path,help="Local ranked NGSL CSV; check its actual headers")
    parser.add_argument("--efllex",type=Path,help="Local original EFLLex TSV")
    parser.add_argument("--word-column",default="word")
    parser.add_argument("--rank-column",default="rank")
    parser.add_argument("--limit",type=int,default=500)
    parser.add_argument("--output",type=Path,help="Required outside repository for source-derived reports")
    parser.add_argument("--include-headwords",action="store_true")
    parser.add_argument("--require-numeric-target",action="store_true")
    args=parser.parse_args()
    if args.ngsl or args.efllex:
        if not args.output or args.output.resolve().is_relative_to(args.root.resolve().parent):
            parser.error("Reference-derived output must be outside the repository")
    result=report(args.root)
    if args.ngsl or args.efllex:
        result["reference"]=reference_report(args.root,args.through,args.ngsl,args.efllex,
            args.limit,args.word_column,args.rank_column)
    if not args.include_headwords:
        result.pop("headwords")
    raw=json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    if args.output:
        args.output.write_text(raw,encoding="utf-8")
        print("Wrote lexical completion report: "+str(args.output))
    else:
        print(raw,end="")
    if args.require_numeric_target:
        met=result["levels"][args.through]["numeric_target_met"]
        if args.through=="B2":
            met=met and result["b2_numeric_gate_met"]
        if not met:
            raise SystemExit(2)

if __name__=="__main__":
    main()
