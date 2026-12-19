"""Presentation-only stable ordering for B1+ choices.

Do not use the answer key, mutate course data, or change progress digests.
The displayed order stays the same when a learner pauses or replays.
"""
from hashlib import sha256


def displayed_options(level, task_id, options):
    values = list(options)
    if level not in ("B1", "B2", "C1") or len(values) < 2:
        return values
    return [value for _, value in sorted(
        enumerate(values),
        key=lambda item: sha256(
            (task_id + "\x00" + str(item[0])).encode("utf-8")
        ).digest()
    )]
