"""Safety regressions for the copy-only editorial migration."""
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import migration_a0_editorial as editorial
from migration_42_43 import sha,copy_migration,REQUIRED_TABLES


class EditorialMigrationTests(unittest.TestCase):
    def test_unknown_manifest_pair_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"manifest.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"Unsupported A0 editorial"):
                editorial.compatibility(root,root)

    def test_changed_task_history_and_active_review_fail_closed(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE practice_attempts(task TEXT)")
            db.execute("CREATE TABLE exposures(task TEXT)")
            db.execute("CREATE TABLE unified_form_items(task TEXT)")
            db.execute("CREATE TABLE guided_bank_reviews(task_id TEXT,completed_at TEXT)")
            db.execute("CREATE TABLE guided_adaptive_reviews(completed_at TEXT)")
            tables={"practice_attempts","exposures","unified_form_items","guided_bank_reviews","guided_adaptive_reviews"}
            editorial._check_history(db,tables,{"changed"})
            for table,column in (("practice_attempts","task"),("exposures","task"),
                                 ("unified_form_items","task")):
                db.execute(f"INSERT INTO {table}({column}) VALUES ('changed')")
                with self.assertRaisesRegex(ValueError,"Historical attempts"):
                    editorial._check_history(db,tables,{"changed"})
                db.execute(f"DELETE FROM {table}")
            db.execute("INSERT INTO guided_bank_reviews VALUES ('changed','done')")
            with self.assertRaisesRegex(ValueError,"Historical attempts"):
                editorial._check_history(db,tables,{"changed"})
            db.execute("DELETE FROM guided_bank_reviews")
            db.execute("INSERT INTO guided_bank_reviews VALUES ('unchanged',NULL)")
            with self.assertRaisesRegex(ValueError,"active guided reviews"):
                editorial._check_history(db,tables,{"changed"})

    def test_public_changes_detected_and_private_changes_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            old,new=Path(tmp)/"old",Path(tmp)/"new"
            for root in (old,new):
                root.mkdir()
                for name in ("content","scoring","assessments"):
                    (root/name).mkdir()
                (root/"content"/"sample.json").write_text(json.dumps({"tasks":[{"id":"x","prompt":"old"},{"id":"y","prompt":"same"}]}))
                (root/"scoring"/"key.json").write_text("{}")
            files={"content/sample.json","scoring/key.json"}
            (new/"content"/"sample.json").write_text(json.dumps({"tasks":[{"id":"x","prompt":"new"},{"id":"y","prompt":"same"}]}))
            with patch.object(editorial,"evidence_files",return_value=files):
                self.assertEqual(editorial._changed_tasks(old,new),({"x"},1))
                (new/"scoring"/"key.json").write_text('{"different":true}')
                with self.assertRaisesRegex(ValueError,"Private scoring"):
                    editorial._changed_tasks(old,new)

    def test_preflight_failure_does_not_publish_or_change_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old,new=root/"old",root/"new"
            old.mkdir();new.mkdir()
            (old/"manifest.json").write_text("old")
            (new/"manifest.json").write_text("new")
            report={"from_version":"old","to_version":"new",
                    "from_manifest_sha256":sha(old/"manifest.json"),"to_manifest_sha256":sha(new/"manifest.json")}
            source,dest=root/"source.sqlite",root/"dest.sqlite"
            with sqlite3.connect(source) as db:
                db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT)")
                db.executemany("INSERT INTO meta VALUES (?,?)",
                    [("version","old"),("manifest_sha256",report["from_manifest_sha256"]),("schema_version","1")])
                for name in REQUIRED_TABLES-{"meta"}:
                    columns=("task TEXT,completed_at TEXT" if name in ("practice_attempts","exposures")
                             else "completed_at TEXT" if name in ("practice_playbacks","diagnostic_playbacks")
                             else "status TEXT" if name=="unified_forms"
                             else "task TEXT" if name=="unified_form_items" else "id TEXT")
                    db.execute(f"CREATE TABLE {name}({columns})")
                db.execute("INSERT INTO practice_attempts VALUES ('changed','done')")
            before=sha(source)
            with self.assertRaisesRegex(ValueError,"Historical attempts"):
                copy_migration(source,dest,old,new,report,
                    preflight=lambda db,tables:editorial._check_history(db,tables,{"changed"}))
            self.assertFalse(dest.exists())
            self.assertEqual(sha(source),before)
            result=copy_migration(source,dest,old,new,report,
                preflight=lambda db,tables:editorial._check_history(db,tables,{"other"}))
            self.assertEqual(sha(source),before)
            self.assertEqual(result["preserved_rows"]["practice_attempts"],1)
            with sqlite3.connect(dest) as db:
                self.assertEqual(dict(db.execute("SELECT key,value FROM meta"))["manifest_sha256"],report["to_manifest_sha256"])
                self.assertEqual(db.execute("SELECT task FROM practice_attempts").fetchone()[0],"changed")
