"""Only isolated temporary files; never touch the owner's data directory."""
from pathlib import Path
import sqlite3
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import reset_test_db as module


class ResetTestDBTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.db=self.root/"data"/"fixture.sqlite"
        self.db.parent.mkdir()
        self.backups=self.root/"reports"

    def initialize(self,path,course):
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE fixture (value TEXT)")
            db.execute("INSERT INTO fixture VALUES ('new')")

    def reset(self):
        return module.reset_test_db(self.db,self.root/"course",self.backups)

    def test_original_bundle_and_new_database(self):
        old={p:b"old "+p.name.encode() for p in module.database_files(self.db)}
        for path,raw in old.items():
            path.write_bytes(raw)
        with patch.object(module,"initialize_db",side_effect=self.initialize):
            backup=self.reset()
        self.assertTrue(backup.is_dir())
        for path,raw in old.items():
            self.assertEqual((backup/path.name).read_bytes(),raw)
        self.assertTrue(all(not p.exists() for p in module.database_files(self.db)[1:]))
        self.assertEqual(self.db.stat().st_mode & 0o777,0o600)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT value FROM fixture").fetchone(),("new",))

    def test_first_initialization_creates_no_unnecessary_backup(self):
        with patch.object(module,"initialize_db",side_effect=self.initialize):
            self.assertIsNone(self.reset())
        self.assertTrue(self.db.is_file())
        self.assertFalse(self.backups.exists())

    def test_real_initializer_pins_current_course_and_creates_no_profile(self):
        course=module.ROOT/"course"
        self.assertIsNone(module.reset_test_db(self.db,course,self.backups))
        manifest=(course/"manifest.json").read_bytes()
        with sqlite3.connect(self.db) as db:
            meta=dict(db.execute("SELECT key,value FROM meta"))
            self.assertEqual(meta["manifest_sha256"],hashlib.sha256(manifest).hexdigest())
            self.assertEqual(meta["version"],json.loads(manifest)["version"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ui_profiles").fetchone()[0],0)
            self.assertIsNone(db.execute("SELECT active FROM ui_profile_state WHERE singleton=1").fetchone()[0])

    def test_initialization_failure_keeps_original_untouched(self):
        self.db.write_bytes(b"old")
        with patch.object(module,"initialize_db",side_effect=ValueError("broken course")):
            with self.assertRaisesRegex(ValueError,"broken course"):
                self.reset()
        self.assertEqual(self.db.read_bytes(),b"old")
        self.assertFalse(self.backups.exists())

    def test_failed_install_rolls_back_old_files(self):
        self.db.write_bytes(b"old")
        wal=module.database_files(self.db)[1]
        wal.write_bytes(b"old wal")
        with patch.object(module,"initialize_db",side_effect=self.initialize), \
                patch.object(module.os,"link",side_effect=OSError("install failed")):
            with self.assertRaisesRegex(OSError,"install failed"):
                self.reset()
        self.assertEqual(self.db.read_bytes(),b"old")
        self.assertEqual(wal.read_bytes(),b"old wal")

    def test_concurrent_recreation_never_mixes_old_wal_with_new_db(self):
        self.db.write_bytes(b"old")
        wal=module.database_files(self.db)[1]
        wal.write_bytes(b"old wal")
        def concurrent(source,destination):
            destination.write_bytes(b"concurrent")
            raise FileExistsError("already recreated")
        with patch.object(module,"initialize_db",side_effect=self.initialize), \
                patch.object(module.os,"link",side_effect=concurrent):
            with self.assertRaises(FileExistsError):
                self.reset()
        self.assertEqual(self.db.read_bytes(),b"concurrent")
        self.assertFalse(wal.exists())
        backup=next(self.backups.iterdir())
        self.assertEqual((backup/self.db.name).read_bytes(),b"old")
        self.assertEqual((backup/wal.name).read_bytes(),b"old wal")

    def test_source_change_during_preparation_aborts_before_move(self):
        self.db.write_bytes(b"old")
        def modify(path,course):
            self.initialize(path,course)
            self.db.write_bytes(b"newly changed")
        with patch.object(module,"initialize_db",side_effect=modify):
            with self.assertRaisesRegex(RuntimeError,"Исходные файлы изменились"):
                self.reset()
        self.assertEqual(self.db.read_bytes(),b"newly changed")
        self.assertFalse(self.backups.exists())

    def test_orphan_sidecar_and_active_lesson_are_refused(self):
        wal=module.database_files(self.db)[1]
        wal.write_bytes(b"old wal")
        with self.assertRaisesRegex(ValueError,"sidecar"):
            self.reset()
        self.assertEqual(wal.read_bytes(),b"old wal")
        wal.unlink()
        with module.session_lock(self.db):
            with self.assertRaises(RuntimeError):
                self.reset()
        self.assertFalse(self.db.exists())

    def test_server_guard(self):
        with patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],0)):
            with self.assertRaisesRegex(RuntimeError,"Останови"):
                module.require_server_stopped()
        with patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],1)):
            module.require_server_stopped()
        with patch.object(module.subprocess,"run",return_value=subprocess.CompletedProcess([],2)):
            with self.assertRaises(RuntimeError):
                module.require_server_stopped()


if __name__=="__main__":
    unittest.main()
