"""Revised lexical prompts preserve history without carrying forward false credit."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_contextual_recall import binding_hash, recall_snapshot
from guided_lexical_catchup import LexicalCatchup
from migration_42_43 import sha
import migration_45_46 as migration


class LexicalPromptMigrationTests(unittest.TestCase):
    sense="sense.en.a0.lexis.02.o03.025"
    production=f"task.{sense}.production"
    review=f"task.{sense}.review.1"

    def test_only_affected_attempts_are_superseded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old,new=root/"old",root/"new"
            for dest in (old,new):
                shutil.copytree(ROOT,dest,ignore=shutil.ignore_patterns("tests","__pycache__",".DS_Store"))
            new_manifest=new/"manifest.json"
            data=json.loads(new_manifest.read_bytes())
            data["version"]=migration.TO_VERSION
            new_manifest.write_text(json.dumps(data),encoding="utf-8")
            data["version"]=migration.FROM_VERSION
            unit=next(e for e in data["materials"] if e["id"]=="material.en.a0.lexis.02.o03.unit")
            review_bank=next(e for e in data["lexical_review_banks"] if e["level"]=="A0")
            score=next(e for e in data["lexical_scoring"] if e["level"]=="A0")
            answer=next(k["reference"] for k in json.loads((old/score["path"]).read_bytes())["keys"]
                        if k["task_id"]==self.production)
            for entry,tid in ((unit,self.production),(review_bank,self.review)):
                path=old/entry["path"]
                payload=json.loads(path.read_bytes())
                next(t for t in payload["tasks"] if t["id"]==tid)["prompt"]+=" ("+answer+")"
                path.write_text(json.dumps(payload),encoding="utf-8")
                entry["sha256"]=sha(path)
            old_manifest=old/"manifest.json"
            old_manifest.write_text(json.dumps(data),encoding="utf-8")
            src,dst=root/"before.sqlite",root/"after.sqlite"
            kw={"allow_draft":True,"capabilities":("written_response",),
                "clock":lambda:datetime(2026,1,1,tzinfo=timezone.utc)}
            session=CourseSession(src,old,**kw)
            store=session.practice
            store.mark_taught("p",self.sense)
            for _ in range(2):
                attempt=store.present("p",self.sense)
                store.record("p",attempt["attempt_id"],response="fixture",rating="demonstrated",
                             assisted=False,reviewer="fixture",notes="fixture")
            LexicalCatchup(session.guided_planner("p"))
            task=store.course.review_tasks[self.sense]
            key=next(k for k in store.course.review_keys if k["task_id"]==self.review)
            stamp=kw["clock"]().isoformat()
            with store._transaction() as db:
                db.execute("INSERT INTO guided_contextual_recall VALUES (?,?,?,?,?,?,?,?,?)",
                           ("p","a0.personal.v1","old-opening",self.sense,self.review,
                            binding_hash(task,key),stamp,None,None))
            before=sha(src)
            with self.assertRaisesRegex(ValueError,"Unsupported lexical prompt revision"):
                migration.migrate(src,dst,old,new)
            with patch.object(migration,"APPROVED_PAIR",(sha(old_manifest),sha(new_manifest))):
                with self.assertRaisesRegex(ValueError,"affected recalls"):
                    migration.migrate(src,dst,old,new)
                self.assertFalse(dst.exists())
                self.assertEqual(sha(src),before)
                with store._transaction() as db:
                    db.execute("UPDATE guided_contextual_recall SET completed_at=?,result='recalled'",(stamp,))
                before=sha(src)
                report=migration.migrate(src,dst,old,new)
            self.assertEqual(report["revised_prompts"],2)
            self.assertEqual(report["superseded_practice_attempts"],1)
            self.assertEqual(sha(src),before)
            result=CourseSession(dst,new,**kw)
            self.assertEqual([x.get("superseded",False) for x in result.practice.history("p")],[False,True])
            self.assertEqual(result.practice.plan_target("p",self.sense)["task"]["id"],self.production)
            recall,=recall_snapshot(result.practice,"p")
            self.assertTrue(recall["superseded"])
            self.assertFalse(recall["controlled_retrieval"])
            result.delete_profile("p")
            self.assertEqual(result.practice.history("p"),[])
            self.assertEqual(recall_snapshot(result.practice,"p"),[])
            with result.practice._connection() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM superseded_lexical_attempts").fetchone()[0],0)
