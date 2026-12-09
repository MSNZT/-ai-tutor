import importlib.util
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/install_v2.py'
SPEC = importlib.util.spec_from_file_location('install_v2', SCRIPT)
INSTALL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALL)


class InstallTests(unittest.TestCase):
    def test_backup_and_migrate_files(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            target = Path(tmp) / 'ai-tutor'
            legacy = target / 'src/ai_tutor'
            for name in ('voices', 'models', 'data'):
                (legacy / name).mkdir(parents=True, exist_ok=True)
            (legacy / 'voice_profiles.py').write_text('# original')
            (legacy / 'voices/daniel.wav').write_bytes(b'voice fixture')
            (legacy / 'models/silero_vad.onnx').write_bytes(b'vad fixture')
            (target / 'pyproject.toml').write_text('# original project')
            (target / '.git').mkdir()
            (target / '.venv').mkdir()
            with sqlite3.connect(legacy / 'data/tutor.db') as conn:
                conn.executescript("create table marker(value text); insert into marker values('old');")
            backup = INSTALL.install(target)
            self.assertTrue((target / '.git').is_dir())
            self.assertTrue((target / '.venv').is_dir())
            self.assertFalse((target / 'src/ai_tutor/voice_profiles.py').exists())
            self.assertTrue((target / 'src/ai_tutor/cli.py').is_file())
            self.assertTrue((backup / 'src/ai_tutor/voice_profiles.py').is_file())
            self.assertEqual((target / 'resources/voices/daniel.wav').read_bytes(), b'voice fixture')
            with sqlite3.connect(target / 'data/tutor.db') as conn:
                self.assertEqual(conn.execute('select value from marker').fetchone()[0], 'old')
            self.assertTrue((backup / 'src/ai_tutor/data/tutor.db').is_file())

    def test_refuses_collision_before_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'ai-tutor'
            legacy = target / 'src/ai_tutor'
            legacy.mkdir(parents=True)
            (legacy / 'voice_profiles.py').write_text('# original')
            (target / 'data').mkdir()
            with self.assertRaises(FileExistsError):
                INSTALL.install(target)
            self.assertTrue((legacy / 'voice_profiles.py').is_file())
