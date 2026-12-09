"""Install the bundle into an existing checkout, with a reversible backup."""
import argparse
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path


BUNDLE = Path(__file__).resolve().parents[1]
REPLACE = ('src/ai_tutor','pyproject.toml','uv.lock','README.md','Makefile','.gitignore','.python-version')
ADD = ('resources','data','tests','benchmarks','scripts')


def install(target):
    target=target.resolve()
    if target==BUNDLE or BUNDLE.is_relative_to(target):
        raise ValueError('Extract V2 OUTSIDE the existing checkout before installation')
    legacy=target/'src/ai_tutor'
    if not (legacy/'voice_profiles.py').is_file():
        raise ValueError(f'Legacy project not found: {legacy}')
    for name in ADD:
        if (target/name).exists():
            raise FileExistsError(f'Existing {target/name}; not overwriting it. Move it aside after checking contents.')
    for required in ('voices/daniel.wav','models/silero_vad.onnx'):
        if not (legacy/required).is_file():
            raise FileNotFoundError(f'Missing original resource: {legacy/required}')
    backup=target.parent/f'{target.name}-v1-backup-{datetime.now():%Y%m%d-%H%M%S-%f}'
    with tempfile.TemporaryDirectory(prefix='.tutor-install-',dir=target.parent) as tmp:
        stage=Path(tmp)
        for name in (*REPLACE,*ADD):
            source=BUNDLE/name; dest=stage/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            if source.is_dir():shutil.copytree(source,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            else:shutil.copy2(source,dest)
        for voice in (legacy/'voices').glob('*.wav'):
            shutil.copy2(voice,stage/'resources/voices'/voice.name)
        shutil.copy2(legacy/'models/silero_vad.onnx',stage/'resources/models/silero_vad.onnx')
        old_db=legacy/'data/tutor.db'
        if old_db.exists():
            src=sqlite3.connect(old_db.as_uri()+'?mode=ro',uri=True)
            dst=sqlite3.connect(stage/'data/tutor.db')
            try:src.backup(dst)
            finally:src.close();dst.close()
        moved=[]; installed=[]
        backup.mkdir()
        try:
            for name in (*REPLACE,'f.txt'):
                current=target/name
                if current.exists():
                    dest=backup/name;dest.parent.mkdir(parents=True,exist_ok=True)
                    current.rename(dest);moved.append(name)
            for name in (*REPLACE,*ADD):
                dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True)
                (stage/name).rename(dest);installed.append(name)
        except BaseException:
            for name in reversed(installed):
                (target/name).rename(stage/name)
            for name in reversed(moved):
                (backup/name).rename(target/name)
            raise
    print(f'V2 installed: {target}')
    print(f'Original files (including old database and voices): {backup}')
    print('Run uv sync --locked in the project. Keep the backup until Mac validation is complete.')
    return backup


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target',type=Path)
    args=parser.parse_args()
    install(args.target)
