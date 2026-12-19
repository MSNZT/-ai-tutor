"""Read-only bridge from independent vocabulary self-ratings to guided teaching.

A self-rating after answer reveal is not verified recall. It may prioritize
an already due written lexical review or help choose an explanation, but
never clear a verified difficulty, affect oral skills or award progress.
"""
from datetime import timedelta

if __package__:
    from .learning import parse
else:
    from learning import parse

DIRECTIONS={"written_reception":"recognition","written_production":"production"}
WEAK=frozenset({"again","hard"})

def recent_ratings(db,profile,contract,now):
    """Latest self-report per authored lexical sense/direction, no FSRS dependency."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ui_vocab_reviews'").fetchone():
        return {}
    cutoff=now-timedelta(days=30)
    latest={}
    for row in db.execute(
        "SELECT sense,direction,rating,reviewed_at,id FROM ui_vocab_reviews "
        "WHERE profile=? ORDER BY id DESC",(profile,)):
        skill=contract.skills.get(row["sense"])
        if skill is None or skill.kind!="lexical_sense" or row["direction"] not in DIRECTIONS.values():
            continue
        if row["rating"] not in ("again","hard","good","easy"):
            continue
        at=parse(row["reviewed_at"])
        if not cutoff<=at<=now:
            continue
        key=(row["sense"],row["direction"])
        if key not in latest or at>latest[key]["at"]:
            latest[key]={"rating":row["rating"],"at":at}
    return latest

def weak_rating(ratings,skill,mode,*,since):
    direction=DIRECTIONS.get(mode)
    row=ratings.get((skill,direction))
    return bool(row and row["rating"] in WEAK and row["at"]>=since)

def context_summary(ratings,skills,mode,exposure):
    """Aggregate only previously exposed matching written senses."""
    count=sum(weak_rating(ratings,sid,mode,since=exposure[sid])
              for sid in skills if sid in exposure)
    return {"recent_lexical_self_report_difficulties":min(3,count)} if count else {}
