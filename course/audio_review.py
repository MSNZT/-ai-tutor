"""Private, local human review of candidate recordings.

The reviewer must actually listen. No automatic approval, no network,
no update to manifest or release gates. Mixed candidate index is never passed
to the learner runtime. Export a separate hash-checked reviewed subset.
"""
import argparse
from copy import deepcopy
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import tempfile
import wave
if __package__:
    from .audio_assets import recording_queue,inspect_wave,digest,verify_assets,REVIEW_CHECKS,practice_phase_jobs
else:
    from audio_assets import recording_queue,inspect_wave,digest,verify_assets,REVIEW_CHECKS,practice_phase_jobs

CHECK_LABELS={
    "script_fidelity":"Все слова, числа и буквы произнесены верно, ничего не добавлено.",
    "speech_clarity":"Речь разборчива, нет обрезанных звуков, шума или артефактов.",
    "intended_prosody":"Ударение, паузы и интонация соответствуют сценарию.",
    "speaker_distinction":"Голоса различимы, роли не перепутаны (один говорящий — соответствие роли).",
    "variety_and_tempo":"Темп, произносительный вариант и естественность подходят цели.",
    "no_answer_leakage":"Не озвучены подсказки, инструкции диктору или ключи.",
    "rights_verified":"Источник, модель, образец голоса и права для заявленного использования проверены."
}

def atomic_json(path,data,*,replace=False):
    path=Path(path).resolve()
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".audio-review-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(tmp,path)
        else:
            os.link(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)

class AudioReview:
    def __init__(self,root,asset_root,index_path):
        self.root=Path(root).resolve()
        self.asset_root=Path(asset_root).resolve()
        self.path=Path(index_path).resolve()
        if self.asset_root.is_relative_to(self.root) or self.path.is_relative_to(self.root):
            raise ValueError("Keep candidate review workspace outside course")
        self.queue=recording_queue(self.root)
        self.jobs={j["clip_id"]:j for j in self.queue["jobs"]}
        self._reload()
    def _reload(self):
        raw=self.path.read_bytes()
        self.index=json.loads(raw)
        self.index_hash=digest(raw)
        if self.index.get("schema_version")!=1 or self.index.get("course_version")!=self.queue["course_version"] or not isinstance(self.index.get("assets"),list):
            raise ValueError("Candidate index version/schema mismatch")
        ids=[i["clip_id"] for i in self.index["assets"]]
        if len(set(ids))!=len(ids) or set(ids)-set(self.jobs):
            raise ValueError("Unknown or duplicate candidate clip")
    def list(self,level=None,phase=None):
        phase_ids={j["clip_id"] for j in practice_phase_jobs(self.root,self.queue,phase)} if phase is not None else None
        if level is not None and level not in {j["level"] for j in self.jobs.values()}:
            raise ValueError("Unknown level")
        candidates={a["clip_id"]:a for a in self.index["assets"]}
        rows=[]
        for cid,j in self.jobs.items():
            if level is not None and j["level"]!=level or phase_ids is not None and cid not in phase_ids:
                continue
            item=candidates.get(cid)
            rows.append({"clip_id":cid,"level":j["level"],"source_kind":j["source_kind"],
                         "status":item["review"]["status"] if item else "missing"})
        return rows
    def _candidate(self,cid):
        item=next((a for a in self.index["assets"] if a["clip_id"]==cid),None)
        if not item:
            raise ValueError("Candidate not rendered")
        job=self.jobs[cid]
        if item["script_sha256"]!=job["script_sha256"]:
            raise ValueError("Script changed")
        path=(self.asset_root/item["path"]).resolve()
        if not path.is_relative_to(self.asset_root) or path.suffix.lower()!=".wav":
            raise ValueError("Unsafe candidate path")
        if digest(path.read_bytes())!=item["sha256"]:
            raise ValueError("Candidate hash mismatch")
        return item,job,path,inspect_wave(path)
    def inspect(self,cid):
        item,job,path,metrics=self._candidate(cid)
        return {"clip_id":cid,"sha256":item["sha256"],"path":str(path),"segments":deepcopy(job["segments"]),
                "metrics":metrics,"source":item["source"],"license":item["license"],"voices":deepcopy(item["voices"]),
                "settings":item["settings"],"review":deepcopy(item["review"])}
    def submit(self,cid,*,expected_sha256,reviewer,notes,checks):
        if not all(isinstance(s,str) and s.strip() and len(s)<=20000 for s in (reviewer,notes)):
            raise ValueError("Reviewer and concrete notes required")
        if not isinstance(checks,dict) or set(checks)!=REVIEW_CHECKS or any(type(v) is not bool for v in checks.values()):
            raise ValueError("Every review check must be explicitly answered")
        if digest(self.path.read_bytes())!=self.index_hash:
            raise ValueError("Candidate index changed; reopen before review")
        item,job,path,_=self._candidate(cid)
        if item["sha256"]!=expected_sha256:
            raise ValueError("Recording changed since listening")
        review={"status":"passed" if all(checks.values()) else "failed","reviewer":reviewer.strip(),
                "review_date":datetime.now(timezone.utc).isoformat(),"notes":notes.strip(),"checks":dict(checks)}
        updated=deepcopy(self.index)
        new=next(a for a in updated["assets"] if a["clip_id"]==cid)
        new["review"]=review
        if review["status"]=="passed":
            result=verify_assets(self.root,self.asset_root,{**updated,"assets":[new]})
            if result["errors"] or result["verified_metadata_and_wave"]!=1:
                raise ValueError("Invalid reviewed asset: "+"; ".join(result["errors"]))
        # Single-writer workspace: no simultaneous rendering/review.
        atomic_json(self.path,updated,replace=True)
        self._reload()
        return deepcopy(review)
    def export(self,destination,level=None,phase=None):
        destination=Path(destination).resolve()
        if destination==self.path or destination.is_relative_to(self.root):
            raise ValueError("Separate external reviewed index required")
        self._reload()
        selected={r["clip_id"] for r in self.list(level,phase) if r["status"]=="passed"}
        subset={**self.index,"assets":[deepcopy(a) for a in self.index["assets"] if a["clip_id"] in selected]}
        report=verify_assets(self.root,self.asset_root,subset)
        if report["errors"]:
            raise ValueError("Invalid reviewed subset: "+"; ".join(report["errors"]))
        atomic_json(destination,subset)
        return {"exported":len(selected),"selected_level":level,
                "planned_in_scope":len(self.list(level,phase)),"missing_in_scope":sum(r["status"]!="passed" for r in self.list(level,phase)),
                "destination":str(destination)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parent)
    p.add_argument("--asset-root",type=Path,required=True)
    p.add_argument("--index",type=Path,required=True)
    sub=p.add_subparsers(dest="command",required=True)
    ls=sub.add_parser("list")
    ls.add_argument("--level")
    ls.add_argument("--practice-phase")
    review=sub.add_parser("review")
    review.add_argument("clip_id")
    review.add_argument("--reviewer",required=True)
    batch=sub.add_parser("review-phase")
    batch.add_argument("phase")
    batch.add_argument("--reviewer",required=True)
    level_batch=sub.add_parser("review-level")
    level_batch.add_argument("level",choices=("A0","A1","A2","B1","B2","C1"))
    level_batch.add_argument("--scope",required=True,choices=("practice","diagnostic","recovery","all"))
    level_batch.add_argument("--reviewer",required=True)
    exp=sub.add_parser("export")
    exp.add_argument("--level")
    exp.add_argument("--practice-phase")
    exp.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    w=AudioReview(args.root,args.asset_root,args.index)
    if args.command=="list":
        for row in w.list(args.level,args.practice_phase):
            print(row["clip_id"],row["source_kind"],row["status"])
    elif args.command=="export":
        print(json.dumps(w.export(args.output,args.level,args.practice_phase),ensure_ascii=False,indent=2))
    else:
        import subprocess
        if args.command=="review-phase":
            rows=w.list(phase=args.phase)
            missing=[r["clip_id"] for r in rows if r["status"]=="missing"]
            if missing:
                print("Missing candidates:",", ".join(missing))
                return 1
            ids=[r["clip_id"] for r in rows if r["status"]!="passed"]
        elif args.command=="review-level":
            rows=w.list(level=args.level)
            rows=[r for r in rows if args.scope=="all" or
                  (args.scope=="practice" and r["source_kind"] in ("audio_unit","integrated")) or
                  (args.scope=="diagnostic" and r["source_kind"] not in ("audio_unit","integrated")) or
                  (args.scope=="recovery" and r["source_kind"]=="recovery")]
            if not rows:
                raise ValueError("No clips in selected review scope")
            missing=[r["clip_id"] for r in rows if r["status"]=="missing"]
            if missing:
                print("Missing candidates:",", ".join(missing))
                return 1
            ids=[r["clip_id"] for r in rows if r["status"]!="passed"]
        else:
            ids=[args.clip_id]
        for cid in ids:
            info=w.inspect(cid)
            print(json.dumps(info,ensure_ascii=False,indent=2))
            subprocess.run(["afplay",info["path"]],check=True)
            checks={}
            for key in sorted(REVIEW_CHECKS):
                while True:
                    answer=input(CHECK_LABELS[key]+" [y/n, q — отмена]: ").strip().lower()
                    if answer=="q":
                        return 1
                    if answer in ("y","n"):
                        checks[key]=answer=="y"
                        break
            notes=input("Замечания и основание проверки прав: ").strip()
            result=w.submit(cid,expected_sha256=info["sha256"],reviewer=args.reviewer,notes=notes,checks=checks)
            print(cid,result["status"])
    return 0
if __name__=="__main__":
    raise SystemExit(main())
