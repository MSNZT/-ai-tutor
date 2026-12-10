"""Offline lexical authoring workspace using the existing V1 read-only indexes.

Source-derived records remain outside course/. No automatic teaching, mastery,
CEFR placement or redistribution. Use a reviewed, separately licensed package.
"""
import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import quote

if __package__:
    from .reader import CoursePackage
else:
    from reader import CoursePackage

LEVELS=("A1","A2","B1","B2","C1")
SKIP={"obsolete","archaic","rare","dated","offensive","vulgar","slur","misspelling"}
FREQUENCY_LICENSE="CC-BY-NC-SA-4.0"
DICTIONARY_LICENSE="CC-BY-SA-4.0"
ROOT=Path(__file__).resolve().parent
def normalized(s):
    return " ".join(unicodedata.normalize("NFC",s).casefold().replace("’","'").split())
def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")
def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()
def file_digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()
def connect(path):
    p=Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(p)
    db=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)
    db.execute("pragma query_only=on")
    return db
def pos(tag):
    t=tag.upper()
    if t in ("NNP","NNPS","PROPN","NP"):
        return None
    if t.startswith(("NN","NOUN")) or t=="N":return "noun"
    if t.startswith(("VB","VERB")) or t=="V":return "verb"
    if t.startswith(("JJ","ADJ")) or t=="A":return "adj"
    if t.startswith(("RB","ADV")):return "adv"
    return None

def dictionary_senses(db,word,target_pos):
    rows=db.execute("select word,pos,payload from entries where language='en' and lookup_key=? and pos=? order by id limit 40",(normalized(word),target_pos))
    senses={}
    for spelling,p,raw in rows:
        record=json.loads(raw)
        for sense in record["senses"]:
            tags=sorted({str(t).casefold() for t in sense.get("tags",[])+sense.get("raw_tags",[])})
            if sense.get("form_of") or sense.get("alt_of") or SKIP.intersection(tags):
                continue
            glosses=sense.get("glosses",[])
            if not isinstance(glosses,list) or not glosses or not all(isinstance(g,str) and g.strip() for g in glosses):
                continue
            # Keep complete glosses or skip; never truncate into a new meaning.
            if sum(map(len,glosses))>1200:
                continue
            data={"word":spelling,"pos":p,"glosses":glosses,"tags":tags,
                  "source":"https://en.wiktionary.org/wiki/"+quote(spelling,safe=""),
                  "license":DICTIONARY_LICENSE,"attribution":"English Wiktionary contributors; Wiktextract/Kaikki"}
            sid=digest(data)
            senses[sid]={"reference_id":sid,**data}
            if len(senses)>=8:
                return list(senses.values())
    return list(senses.values())

def build_queue(lexicon,dictionary,course,*,per_level=500,include_existing_forms=False):
    if not isinstance(course,CoursePackage) or type(per_level) is not int or not 1<=per_level<=5000:
        raise ValueError("Invalid course or per-level budget")
    if type(include_existing_forms) is not bool:
        raise ValueError("Explicit existing-form policy required")
    lexicon,dictionary=Path(lexicon).resolve(),Path(dictionary).resolve()
    if lexicon==dictionary or lexicon.is_relative_to(course.root) or dictionary.is_relative_to(course.root):
        raise ValueError("Keep independent source databases outside course")
    # The source indexes are static/rebuildable; do not read a live learner DB.
    # Refuse WAL databases so a file hash cannot omit uncheckpointed changes.
    for p in (lexicon,dictionary):
        if Path(str(p)+"-wal").exists():
            raise ValueError("Close/checkpoint source database before export")
    fingerprints={k:file_digest(p) for k,p in (("lexicon",lexicon),("dictionary",dictionary))}
    form_index={}
    for m in course.list_materials():
        if m["kind"]=="lexical_unit":
            for s in course.material(m["id"])["senses"]:
                form_index.setdefault(normalized(s["expression"]),[]).append(s["id"])
    goals={level:[{"id":o["id"],"statement":o["statement"]} for o in course.outcomes(level,"lexis")] for level in LEVELS}
    candidates=[]
    stats={}
    seen=set()
    with closing(connect(lexicon)) as lex, closing(connect(dictionary)) as dic:
        for level in LEVELS:
            count={"scanned":0,"existing_form_skipped":0,"unsupported":0,"no_dictionary_sense":0,"selected":0}
            rows=lex.execute("""select id,payload from entries
                where language='en' and source='EFLLex' and level=? and total>0
                order by json_extract(payload,?) desc,total desc,lookup_key,id""",(level,"$.frequencies."+level))
            for eid,raw in rows:
                if count["selected"]>=per_level:break
                count["scanned"]+=1
                entry=json.loads(raw)
                word=entry["text"]
                p=pos(entry["pos"])
                identity=(normalized(word),p)
                freq=entry["frequencies"]
                if not p or not re.fullmatch(r"[a-z][a-z' -]{0,63}",word) or identity in seen or set(freq)!=set(LEVELS) or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in freq.values()):
                    count["unsupported"]+=1
                    continue
                peak=max(freq.values())
                assigned=next((l for l in LEVELS if freq[l]>0 and freq[l]>=peak*.1),None)
                if assigned!=level:
                    count["unsupported"]+=1
                    continue
                existing=form_index.get(identity[0],[])
                if existing and not include_existing_forms:
                    count["existing_form_skipped"]+=1
                    continue
                senses=dictionary_senses(dic,word,p)
                if not senses:
                    count["no_dictionary_sense"]+=1
                    continue
                seen.add(identity)
                payload={"expression":word,"pos":p,"source_id":eid,"frequency":freq,"level_candidate":level,
                         "exact_form_candidate_sense_ids":sorted(existing),"dictionary_candidates":senses,
                         "goal_candidates":goals[level],"status":"needs_sense_theme_level_review"}
                candidates.append({"candidate_id":digest(payload),**payload})
                count["selected"]+=1
            stats[level]=count
    for name,p in (("lexicon",lexicon),("dictionary",dictionary)):
        if Path(str(p)+"-wal").exists() or file_digest(p)!=fingerprints[name]:
            raise ValueError("Source database changed during export")
    return {"schema_version":1,"course_version":course.metadata()["version"],"course_manifest_sha256":file_digest(course.root/"manifest.json"),
            "source_fingerprints":fingerprints,"sources":{"frequency":{"name":"EFLLex","attribution":"Luise Dürlich and Thomas François (2018), UCLouvain","url":"https://cental.uclouvain.be/cefrlex/efllex/download/","license":FREQUENCY_LICENSE},
            "dictionary":{"name":"English Wiktionary via Wiktextract/Kaikki","attribution":"English Wiktionary contributors","url":"https://kaikki.org/dictionary/","license":DICTIONARY_LICENSE}},
            "method":"Earliest band with positive frequency at least 10% of peak, then band frequency; exact spelling/POS dictionary candidates, not sense equivalence or certified level.",
            "stats":stats,"candidates":candidates,"warning":"Separate source-derived authoring data. License restrictions apply. No candidate is an approved lesson."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lexicon",type=Path,required=True)
    p.add_argument("--dictionary",type=Path,required=True)
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--per-level",type=int,default=500)
    p.add_argument("--include-existing-forms",action="store_true")
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    output=args.output.resolve()
    if output.is_relative_to(args.root.resolve()) or output in (args.lexicon.resolve(),args.dictionary.resolve()) or output.exists():
        p.error("Choose a new output file outside course and source databases")
    result=build_queue(args.lexicon,args.dictionary,CoursePackage(args.root,allow_draft=True),per_level=args.per_level,include_existing_forms=args.include_existing_forms)
    with output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result["stats"],ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
