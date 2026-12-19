"""Only one model/lesson worker can use a learner database at a time."""
from contextlib import contextmanager
import fcntl
from pathlib import Path

@contextmanager
def session_lock(db):
    path=Path(db).with_suffix(".session.lock")
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a+b") as handle:
        try:fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError("Уже идёт занятие на Mac или телефоне.") from None
        try:yield
        finally:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
