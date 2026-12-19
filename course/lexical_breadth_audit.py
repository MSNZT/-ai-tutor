"""Read-only canonical vocabulary inventory and gap-candidate audit.

A missing exact expression is NOT proof that the word is absent from lessons.
Review keys may be inflected, so the inventory reads material senses, not keys.
Optional external frequency data remains local and is not redistributed.
"""
import argparse
import csv
import hashlib
import json
import math
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

LEVELS=("A0","A1","A2","B1","B2","C1")
PROBES={
    "everyday_verbs": "try keep let seem become mean begin move live believe happen understand forget pay sell decide follow hold receive explain agree refuse offer suggest prefer wish worry manage catch throw pull push carry drop return save share join build grow clean drive ride fly climb wake laugh smile cry hurt notice imagine guess suppose wonder promise complain invite accept allow protect provide improve reduce include belong depend matter".split(),
    "descriptive_adjectives": "good bad long new early late fast slow easy difficult hard soft happy sad angry tired hungry thirsty sick ill healthy busy free ready possible impossible important necessary useful different similar same wrong true false real clear safe loud clean dirty empty full kind polite rude interesting boring exciting surprising strange normal common rare serious simple complex likely unlikely certain unsure local foreign public private".split(),
    "conversation_linkers": ["by the way","as soon as","in spite of","on the other hand","at least","for example","in fact"]
}

def normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("’","'").split())

def inventory(root, through="B2"):
    root=Path(root)
    manifest=json.loads((root/"manifest.json").read_bytes())
    levels=LEVELS[:LEVELS.index(through)+1]
    senses=[]
    seen=set()
    for entry in manifest["materials"]:
        if entry["kind"]!="lexical_unit":
            continue
        data=(root/entry["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=entry["sha256"]:
            raise ValueError("Material hash mismatch: "+entry["path"])
        material=json.loads(data)
        if material["level"] not in levels:
            continue
        for s in material["senses"]:
            if s["id"] in seen:
                raise ValueError("Duplicate sense ID: "+s["id"])
            seen.add(s["id"])
            senses.append(dict(s, level=material["level"]))
    return senses

def probe_status(expression, forms):
    expression=normal(expression)
    if expression in forms:
        return "exact_expression_target"
    if any(" "+expression+" " in " "+form+" " for form in forms):
        return "inside_multiword_target"
    return "no_exact_or_embedded_target"

def report(root,through="B2"):
    senses=inventory(root,through)
    by_level={}
    for level in LEVELS[:LEVELS.index(through)+1]:
        subset=[s for s in senses if s["level"]==level]
        by_level[level]={"sense_records":len(subset),
            "number_records":sum(s["pos"]=="number" for s in subset),
            "productive_records":sum(s["learning_target"]=="productive_target" for s in subset),
            "receptive_first_records":sum(s["learning_target"]=="receptive_first" for s in subset)}
    forms={normal(s["expression"]) for s in senses}
    nonnumber={normal(s["expression"]) for s in senses if s["pos"]!="number"}
    result={"scope_through":through,"levels":by_level,"sense_records":len(senses),
        "nonnumber_sense_records":sum(s["pos"]!="number" for s in senses),
        "distinct_expressions":len(forms),"distinct_nonnumber_expressions":len(nonnumber),
        "probes":{k:{word:probe_status(word,forms) for word in words} for k,words in PROBES.items()},
        "warning":"Exact canonical targets only; not lemmas, word families, incidental input, CEFR mastery, or learner vocabulary."}
    return result,forms

def rank_reference(path, forms, *, word_column, pos_column, frequency_columns, limit):
    """Rank candidates by strongest observed frequency across selected columns.

    Caller supplies verified reference headings and data rights. Scores are
    frequency proxies, not validated productive CEFR levels. No copying of
    definitions, sample sentences, or bulk reference data into the course.
    """
    with Path(path).open(encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream,delimiter="\t")
        required={word_column,pos_column,*frequency_columns}
        if not required<=set(reader.fieldnames or ()):
            raise ValueError("Reference TSV headings do not match: "+str(reader.fieldnames))
        candidates={}
        for row in reader:
            word=normal(row[word_column] or "")
            pos=(row[pos_column] or "").strip()
            if not word or not pos:
                continue
            try:
                scores=[float(row[c] or 0) for c in frequency_columns]
            except (TypeError,ValueError) as exc:
                raise ValueError("Invalid reference frequency at row "+str(reader.line_num)) from exc
            if any(not math.isfinite(x) or x<0 for x in scores):
                raise ValueError("Nonfinite or negative frequency at row "+str(reader.line_num))
            if word in forms or not any(scores):
                continue
            key=(word,pos)
            score=max(scores)
            if score>candidates.get(key,{}).get("score",0):
                candidates[key]={"expression":word,"reference_pos":pos,"score":score,
                    "target_status":probe_status(word,forms),"status":"candidate_requires_context_and_sense_review"}
    return sorted(candidates.values(),key=lambda x:(-x["score"],x["expression"],x["reference_pos"]))[:limit]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--through",choices=LEVELS,default="B2")
    parser.add_argument("--reference-tsv",type=Path)
    parser.add_argument("--word-column",default="word")
    parser.add_argument("--pos-column",default="tag")
    parser.add_argument("--frequency-columns",nargs="+",help="Exact frequency headers from your reference TSV")
    parser.add_argument("--limit",type=int,default=100)
    args=parser.parse_args()
    if args.limit<1 or args.limit>1000:
        parser.error("--limit must be 1–1000")
    result,forms=report(args.root,args.through)
    if args.reference_tsv:
        if not args.frequency_columns:
            parser.error("--reference-tsv requires explicit --frequency-columns")
        result["reference_candidates"]=rank_reference(args.reference_tsv,forms,
            word_column=args.word_column,pos_column=args.pos_column,
            frequency_columns=args.frequency_columns,limit=args.limit)
        result["reference_warning"]="Local candidate report only; verify license and meaning. Frequency in receptive materials does not establish productive ability."
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
