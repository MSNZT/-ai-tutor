import sys
import json
import shutil
import hashlib
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from migration_42_43 import TOP_DATA,DATA_DIRS,sha
from migration_43_44 import migrate,compatibility,FROM_VERSION,TO_VERSION,CHANGED_OUTCOMES

class AdditiveMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.old=cls.root/"old"
        cls.new=cls.root/"new"
        cls.old.mkdir()
        cls.new.mkdir()
        for p in (*TOP_DATA,"trajectory.json"):
            for dest in (cls.old,cls.new):
                shutil.copyfile(ROOT/p,dest/p)
        for folder in DATA_DIRS:
            for dest in (cls.old,cls.new):
                shutil.copytree(ROOT/folder,dest/folder)
        m=json.loads((ROOT/"manifest.json").read_bytes())
        m["version"]=TO_VERSION
        (cls.new/"manifest.json").write_text(json.dumps(m),encoding="utf-8")
        m["version"]=FROM_VERSION
        # Derive a synthetic prior package by removing exactly the append-only
        # additions in the four units. Not a byte-for-byte historical checkout.
        original_counts={"en.a1.lexis.01.o01":31,"en.a1.lexis.01.o02":39,
                         "en.a1.lexis.01.o03":31,"en.a1.lexis.02.o02":33}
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
            if oid not in original_counts:
                continue
            n=original_counts[oid]
            removed.update(s["id"] for s in data["senses"][n:])
            data["senses"]=data["senses"][:n]
            data["tasks"]=[t for t in data["tasks"] if t["sense_id"] not in removed]
            e["sha256"]=save(e["path"],data)
        cls.removed=removed
        e=next(e for e in m["lexical_scoring"] if e["level"]=="A1")
        data=json.loads((ROOT/e["path"]).read_bytes())
        data["keys"]=[k for k in data["keys"] if k["sense_id"] not in removed]
        e["sha256"]=save(e["path"],data)
        e=next(e for e in m["lexical_review_banks"] if e["level"]=="A1")
        for path,key,field in ((e["path"],"sha256","tasks"),(e["scoring_path"],"scoring_sha256","keys")):
            data=json.loads((ROOT/path).read_bytes())
            data[field]=[k for k in data[field] if k["sense_id"] not in removed]
            e[key]=save(path,data)
        save("manifest.json",m)
        cls.now=datetime(2026,1,1,tzinfo=timezone.utc)
    def test_existing_progress_preserved_new_senses_unintroduced(self):
        src=self.root/"source.sqlite"
        dst=self.root/"destination.sqlite"
        s=CourseSession(src,self.old,allow_draft=True,clock=lambda:self.now)
        oid="sense.en.a1.lexis.01.o01.001"
        s.practice.mark_taught("p",oid)
        p=s.practice.present("p",oid)
        s.practice.record("p",p["attempt_id"],response="fixture",rating="demonstrated",assisted=False,reviewer="fixture",notes="fixture")
        before=sha(src)
        result=migrate(src,dst,self.old,self.new)
        self.assertEqual(result["new_senses"],85)
        self.assertEqual(result["new_initial_tasks"],170)
        self.assertEqual(sha(src),before)
        new=CourseSession(dst,self.new,allow_draft=True,clock=lambda:self.now)
        self.assertEqual(new.practice.history("p")[0]["rating"],"demonstrated")
        self.assertEqual(new.practice.plan_target("p",next(iter(self.removed)))["action"],"teach")
    def test_nonlexical_change_rejected_even_if_valid_json(self):
        path=self.old/"trajectory.json"
        raw=path.read_bytes()
        manifest=self.old/"manifest.json"
        original=manifest.read_bytes()
        try:
            d=json.loads(raw)
            d["levels"]["A0"][0]["title"]="Changed"
            path.write_text(json.dumps(d),encoding="utf-8")
            m=json.loads(original)
            m["trajectory"]["sha256"]=sha(path)
            manifest.write_text(json.dumps(m),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Non-additive"):
                compatibility(self.old,self.new)
        finally:
            path.write_bytes(raw)
            manifest.write_bytes(original)
