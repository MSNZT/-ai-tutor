"""Deterministic scheduling of observed, modality-specific learning gaps."""
from datetime import timedelta

REASONS=("verified_mismatch","board_mismatch","written_rehearsal","help_requested","assisted_application","scheduled")
RECOVERY_DELAY=timedelta(minutes=10)
RECOVERY_RETRY_DELAY=timedelta(days=1)


def schedule_review(events,review_days):
    """Return (reason, due_at) for chronological evidence events.

    Each event is (timestamp, kind, signal, independently_verified).
    At equal timestamps, applications precede reviews and explicit requests
    come last; within each kind
    the caller's stable observation order is retained. An inconclusive
    observation cannot resolve an existing gap. Recovery is formative,
    not a claim of mastery or a replacement for spaced retention.
    """
    reason="scheduled"
    at=gap_at=last_review=None
    streak=0
    for at,kind,signal,verified in sorted(events,key=lambda e:(e[0],{"application":0,"review":1,"request":2}.get(e[1],0))):
        if verified:
            reason="scheduled"
            gap_at=last_review=None
            streak=streak+1 if kind=="review" else 0
            continue
        streak=0
        if signal!="scheduled":
            if reason=="scheduled":
                last_review=None
            reason=min((reason,signal),key=REASONS.index)
            gap_at=at
        if kind=="review" and gap_at is not None:
            last_review=at
    if at is None:
        raise ValueError("Review scheduling requires observed evidence")
    if gap_at is not None:
        when=gap_at+RECOVERY_DELAY
        if last_review is not None:
            when=max(when,last_review+RECOVERY_RETRY_DELAY)
        return reason,when
    return reason,at+timedelta(days=review_days[min(streak,len(review_days)-1)])
