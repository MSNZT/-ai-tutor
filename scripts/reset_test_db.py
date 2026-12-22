#!/usr/bin/env python3
"""Создать чистую учебную БД; прежние тестовые данные сохранить целиком."""
import argparse
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from course.session_lock import session_lock
from course.ui_catalog import DB_NAME,open_session
from course.ui_profiles import list_profiles

SIDECARS=("-wal","-shm","-journal")


def database_files(db):
    return [db,*(db.with_name(db.name+suffix) for suffix in SIDECARS)]


def require_server_stopped():
    """The idle LAN server does not necessarily own the lesson lock."""
    # Conservative on macOS: stop any LAN server before changing its store.
    result=subprocess.run(["pgrep","-f",r"(^|[ /])course_lan\.py( |$)"],
                          capture_output=True,text=True,check=False)
    if result.returncode==0:
        raise RuntimeError("Останови сервер AI Tutor (Ctrl+C), затем повтори команду.")
    if result.returncode!=1:
        raise RuntimeError("Не удалось проверить, остановлен ли LAN-сервер.")


def initialize_db(path,course_root):
    session=open_session(path,course_root)
    active,profiles=list_profiles(session)
    if active is not None or profiles:
        raise RuntimeError("Новая база неожиданно содержит профили.")
    # No live models, learner audio, HTTP or automatic promotion involved.
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    try:
        if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise RuntimeError("Новая SQLite-база не прошла проверку целостности.")
    finally:
        db.close()


def reset_test_db(db,course_root,backup_root):
    """Build the new pinned database before moving any original files.

    Caller must stop the LAN server and other independent writers first.
    The existing cross-process session lock excludes an active lesson.
    """
    db=Path(db).absolute()
    course_root=Path(course_root).resolve()
    backup_root=Path(backup_root).resolve()
    db.parent.mkdir(parents=True,exist_ok=True)
    with session_lock(db):
        files=database_files(db)
        if any(f.is_symlink() or (f.exists() and not f.is_file()) for f in files):
            raise ValueError("Ожидались обычные SQLite-файлы, а не ссылки или каталоги.")
        existing=[f for f in files if f.exists()]
        def signature(paths):
            result={}
            for f in paths:
                st=f.stat()
                result[f]=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)
            return result
        original_signature=signature(existing)
        if existing and db not in existing:
            raise ValueError("Найдены SQLite sidecar-файлы без основной базы. Сначала сохрани и проверь их.")
        with tempfile.TemporaryDirectory(prefix=".new-test-db-",dir=db.parent) as directory:
            fresh=Path(directory)/db.name
            initialize_db(fresh,course_root)
            if not fresh.is_file() or any(f.exists() for f in database_files(fresh)[1:]):
                raise RuntimeError("Новая база должна быть закрыта и состоять из одного SQLite-файла.")
            fresh.chmod(0o600)
            if (any(f.is_symlink() for f in files)
                    or signature([f for f in files if f.exists()])!=original_signature):
                raise RuntimeError("Исходные файлы изменились во время подготовки. Останови все процессы и повтори.")
            backup=None
            moved=[]
            if existing:
                backup_root.mkdir(parents=True,exist_ok=True)
                backup=Path(tempfile.mkdtemp(prefix="practice-backup-",dir=backup_root))
                print(f"Резервная копия: {backup}",flush=True)
            try:
                for source in existing:
                    destination=backup/source.name
                    # Both paths are local; cross-device rename fails safely
                    # rather than silently making a partial copy.
                    source.rename(destination)
                    moved.append((source,destination))
                # Atomic no-overwrite installation. If a writer unexpectedly
                # recreated the path, leave its file and preserve the backup.
                os.link(fresh,db)
            except BaseException:
                occupied=any(source.exists() or source.is_symlink() for source,_ in moved)
                unexpected=any(f not in existing and (f.exists() or f.is_symlink()) for f in files)
                if occupied or unexpected:
                    # Do not mix the original WAL/journal with a newly
                    # created database, even if its own sidecars are absent.
                    print(f"Исходные файлы оставлены в {backup}; не смешивай их с новой базой.",file=sys.stderr)
                else:
                    for source,destination in reversed(moved):
                        destination.rename(source)
                raise
            return backup


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-server-stopped",action="store_true",
                        help="Подтверждаю, что сервер остановлен и текущие профили тестовые")
    args=parser.parse_args()
    if not args.confirm_server_stopped:
        parser.error("Останови сервер и явно подтверди сброс тестовых профилей.")
    try:
        require_server_stopped()
        db=ROOT/"data"/DB_NAME
        backup=reset_test_db(db,ROOT/"course",ROOT/"reports")
        print(f"Создана чистая база актуального курса: {db}")
        if backup is not None:
            print("Прежняя база не удалена. Это сброс тестовых данных, не перенос прогресса.")
        return 0
    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
        print(f"Не удалось создать чистую тестовую базу: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
