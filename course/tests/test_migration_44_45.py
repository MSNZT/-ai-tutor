import sys
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from migration_42_43 import TOP_DATA,DATA_DIRS,sha
from migration_44_45 import migrate,compatibility,FROM_VERSION,TO_VERSION

class MultiBandMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.old=cls.root/"old"
        cls.new=cls.root/"new"
        for dest in (cls.old,cls.new):
            dest.mkdir()
            for p in (*TOP_DATA,"trajectory.json"):
                shutil.copyfile(ROOT/p,dest/p)
            for folder in DATA_DIRS:
                shutil.copytree(ROOT/folder,dest/folder)
        m=json.loads((ROOT/"manifest.json").read_bytes())
        m["version"]=TO_VERSION
        (cls.new/"manifest.json").write_text(json.dumps(m),encoding="utf-8")
        m["version"]=FROM_VERSION
        counts={"en.a2.lexis.01.o01":29,"en.a2.lexis.01.o02":29,
                "en.a2.lexis.01.o03":28,"en.a2.lexis.02.o01":24,
                "en.b1.lexis.01.o01":27,"en.b1.lexis.01.o02":27,"en.b1.lexis.01.o03":27}
        removed=set()
        def save(path,obj):
            p=cls.old/path
            p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            return sha(p)
        for e in m["materials"]:
            if e["kind"]!="lexical_unit":
                continue
            data=json.loads((ROOT/e["path"]).read_bytes())
            oid=data["objective_ids"][0]
            if oid not in counts:
                continue
            n=counts[oid]
            removed.update(s["id"] for s in data["senses"][n:])
            data["senses"]=data["senses"][:n]
            data["tasks"]=[t for t in data["tasks"] if t["sense_id"] not in removed]
            e["sha256"]=save(e["path"],data)
        cls.removed=removed
        for e in m["lexical_scoring"]:
            if e["level"] not in ("A2","B1"):
                continue
            data=json.loads((ROOT/e["path"]).read_bytes())
            data["keys"]=[k for k in data["keys"] if k["sense_id"] not in removed]
            e["sha256"]=save(e["path"],data)
        for e in m["lexical_review_banks"]:
            if e["level"] not in ("A2","B1"):
                continue
            for path,key,field in ((e["path"],"sha256","tasks"),(e["scoring_path"],"scoring_sha256","keys")):
                data=json.loads((ROOT/path).read_bytes())
                data[field]=[k for k in data[field] if k["sense_id"] not in removed]
                e[key]=save(path,data)
        save("manifest.json",m)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
    def test_preserve_multiband_progress(self):
        src=self.root/"source.sqlite"
        dst=self.root/"dest.sqlite"
        s=CourseSession(src,self.old,allow_draft=True,clock=lambda:self.now)
        for oid in ("sense.en.a2.lexis.01.o01.001","sense.en.b1.lexis.01.o01.001"):
            s.practice.mark_taught("p",oid)
            p=s.practice.present("p",oid)
            s.practice.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
        before=sha(src)
        report=migrate(src,dst,self.old,self.new)
        self.assertEqual(report["new_senses"],141)
        self.assertEqual(report["new_initial_tasks"],282)
        self.assertEqual(sha(src),before)
        new=CourseSession(dst,self.new,allow_draft=True,clock=lambda:self.now)
        self.assertEqual(len(new.practice.history("p")),2)
        for level in ("a2","b1"):
            sid=next(s for s in self.removed if s.startswith("sense.en."+level+"."))
            self.assertEqual(new.practice.plan_target("p",sid)["action"],"teach")
    def test_unexpected_old_sense_change_rejected(self):
        manifest=self.old/"manifest.json"
        original=manifest.read_bytes()
        m=json.loads(original)
        e=next(e for e in m["materials"] if e["id"]=="material.en.a2.lexis.01.o01.unit")
        path=self.old/e["path"]
        raw=path.read_bytes()
        try:
            d=json.loads(raw)
            d["senses"][0]["example"]="I booked a room yesterday."
            path.write_text(json.dumps(d),encoding="utf-8")
            e["sha256"]=sha(path)
            manifest.write_text(json.dumps(m),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Existing lexical senses changed"):
                compatibility(self.old,self.new)
        finally:
            path.write_bytes(raw)
            manifest.write_bytes(original)
