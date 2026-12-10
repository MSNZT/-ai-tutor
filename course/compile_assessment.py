"""Reproduce the draft diagnostic forms and examiner-only keys."""
import argparse
import hashlib
import json
from pathlib import Path
if __package__:
    from .assessment_schema import MODES, DIMENSIONS
else:
    from assessment_schema import MODES, DIMENSIONS
ROOT = Path(__file__).resolve().parent
LEVELS = ("a0","a1","a2","b1","b2","c1")
INSTRUCTIONS = "Без подсказок, переводчика и учебных материалов. Ответы на английском, кроме заданий на понимание, где разрешён русский. Один ответ на задание, технический сбой фиксируется отдельно. Не показывать критерии, правильные ответы и транскрипты до завершения формы."
def dump(data):
    return json.dumps(data,ensure_ascii=False,indent=2)+"\n"

def build(root=ROOT,check=False):
    root=Path(root).resolve()
    manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if manifest["status"]!="draft":
        raise ValueError("Authoring compiler only supports draft packages")
    outcomes={o["id"]:o for o in json.loads((root/"outcomes.json").read_text(encoding="utf-8"))["outcomes"]}
    index={x["id"]:x for x in manifest["assessments"]}
    keys_index={x["assessment_id"]:x for x in manifest["assessment_scoring"]}
    changes=[]
    seen=set()
    def emit(entry,payload):
        path=(root/entry["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Path outside package")
        raw=dump(payload).encode("utf-8")
        digest=hashlib.sha256(raw).hexdigest()
        if entry["sha256"]!=digest or not path.is_file() or path.read_bytes()!=raw:
            changes.append((path,raw,entry,digest))
    for level in LEVELS:
        for variant in ("a","b"):
            f=level+variant
            path=f"authoring/assessment/{f}.json"
            src=json.loads((root/path).read_text(encoding="utf-8"))
            aid=f"assessment.en.{level}.{variant}"
            entry=index[aid]
            if src["schema_version"]!=1 or src["status"]!="draft" or src["level"]!=level.upper() or src["variant"]!=variant.upper() or entry["review_status"]!="draft" or entry["revision"]!=1:
                raise ValueError("Do not overwrite reviewed or revised forms")
            tasks,keys,oids=[],[],[]
            for r in src["records"]:
                oid=r["outcome_id"]
                target=outcomes[oid]
                if oid in seen or target["level"]!=src["level"] or target["domain"]!=r["domain"] or aid not in target["assessments"]:
                    raise ValueError(f"Invalid assessment link: {oid}")
                seen.add(oid)
                oids.append(oid)
                mode=r["modality"]
                if mode=="dialogue" and oid in ("en.b1.integration.01.o02","en.b2.integration.01.o02"):
                    mode="dialogue_write"
                tid=f"exam.{f}.{r['domain']}"
                cid=f"clip.exam.{f}.{r['domain']}" if r["segments"] else None
                tasks.append({"id":tid,"domain":r["domain"],"outcome_id":oid,"modality":mode,"stimulus":r["stimulus"],"prompt":r["prompt"],"requirements":MODES[mode],"clip_id":cid,"assistance":"none","availability":"awaiting_reviewed_audio" if cid else "draft_text" if mode=="text" else "requires_speech_runtime"})
                keys.append({"task_id":tid,"outcome_id":oid,"criterion":r["criterion"],"dimensions":DIMENSIONS[r["domain"]],"segments":r["segments"],"role":r["role"],"status":"draft"})
            if oids!=entry["objective_ids"] or {t["domain"] for t in tasks}!=set(DIMENSIONS) or len(tasks)!=9:
                raise ValueError("Assessment domain/link mismatch")
            payload={"schema_version":1,"id":aid,"revision":1,"kind":"diagnostic_form","level":src["level"],"variant":src["variant"],"objective_ids":oids,"review_status":"draft","instructions":INSTRUCTIONS,"tasks":tasks,"provenance":{"type":"original_draft","source":path},"calibration_status":"not_calibrated"}
            emit(entry,payload)
            emit(keys_index[aid],{"schema_version":1,"assessment_id":aid,"revision":1,"keys":keys})
    if changes and check:
        raise ValueError("Generated assessment artifacts differ: "+", ".join(str(x[0].relative_to(root)) for x in changes))
    if changes:
        for path,raw,entry,digest in changes:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
            entry["sha256"]=digest
        (root/"manifest.json").write_text(dump(manifest),encoding="utf-8")
    print(f"Assessment compiler: {len(seen)} sampled outcomes, {len(changes)} changed files")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--check",action="store_true")
    args=p.parse_args()
    build(args.root,args.check)
