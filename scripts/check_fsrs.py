"""Real Py-FSRS smoke test. No MLX, models or existing profiles are loaded."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.repetition import Repetition


def main():
    with TemporaryDirectory() as tmp:
        db=Storage(Path(tmp)/'smoke.db')
        try:
            profile=db.get_or_create_profile('fsrs-smoke','en')
            v=PersonalVocabulary(db,profile['id'])
            entry=v.add('hello',translation='привет')
            pid=profile['id']; vid=entry['id']
            r=Repetition(db.conn,pid)
            start=datetime.now(timezone.utc).replace(microsecond=0)
            assert r.status(start)['due']==2
            v.observe(vid,'recognition','correct','привет')
            by_skill={x['skill']:x for x in r.cards(start)}
            rec=by_skill['recognition'];prod=by_skill['production']
            assert rec['reviews']==1 and not rec['due'] and prod['reviews']==0 and prod['due']
            print('Recognition OK:',rec)
            first_due=datetime.fromisoformat(rec['due_at'])
            # Simulate the next successful review at its scheduled time.
            v.observe(vid,'recognition','correct','привет')
            with db.conn:
                db.conn.execute('update vocabulary_observations set created_at=? where vocabulary_id=? and id=(select max(id) from vocabulary_observations where vocabulary_id=?)',
                    (first_due.strftime('%Y-%m-%d %H:%M:%S'),vid,vid))
            rec=next(x for x in r.cards(first_due) if x['skill']=='recognition')
            assert rec['reviews']==2 and datetime.fromisoformat(rec['due_at'])>first_due
            print('Second review OK:',rec)
            v.observe(vid,'production','incorrect','bye')
            prod=next(x for x in r.cards(start) if x['skill']=='production')
            assert prod['reviews']==1 and prod['state']=='learning'
            print('Production independent OK:',prod)
            assert r.cards(start+timedelta(days=365))==Repetition(db.conn,pid).cards(start+timedelta(days=365))
            print('Deterministic replay OK')
        finally:db.close()

if __name__=='__main__':main()
