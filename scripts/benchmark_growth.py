"""Synthetic growth benchmark with real FSRS, in an isolated temporary database."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.repetition import Repetition, load_fsrs


def run(words, observations, turns):
    start=datetime(2024,1,1,tzinfo=timezone.utc)
    now=start+timedelta(days=observations+365)
    dates=[(start+timedelta(days=i)).isoformat() for i in range(observations+1)]
    with TemporaryDirectory() as tmp:
        db=Storage(Path(tmp)/'growth.db')
        try:
            pid=db.get_or_create_profile('synthetic B1','en','B1')['id']
            c=db.conn
            with c:
                c.executemany('insert into personal_vocabulary(profile_id,text,lookup_key,kind,translation,created_at) values(?,?,?,?,?,?)',
                    ((pid,f'word{i}',f'word{i}','word',f'translation{i}',dates[0]) for i in range(words)))
                c.executemany('insert into vocabulary_observations(vocabulary_id,skill,result,evidence,created_at) values(?,?,?,?,?)',
                    ((i+1,('recognition','production')[j%2],('correct','correct','partial')[j%3],'synthetic',dates[j])
                    for i in range(words) for j in range(observations)))
            conv=db.create_conversation(pid)
            with c:
                c.executemany('insert into turns(conversation_id,user_text,assistant_text) values(?,?,?)',
                    ((conv,'synthetic student message','synthetic tutor reply') for _ in range(turns)))
            def measure(*,backend=None):
                r=Repetition(c,pid,backend=backend);t=perf_counter();cards=r.cards(now)
                return cards,{'seconds':round(perf_counter()-t,4),'replayed':r.replayed_observations,'cache_hits_words':r.cache_hits}
            oracle,uncached=measure(backend=load_fsrs())
            cold_cards,cold=measure();warm_cards,warm=measure()
            assert cold_cards==warm_cards==oracle
            db.save_turn(conv,'new synthetic message','reply')
            chat_cards,after_chat=measure();assert chat_cards==oracle
            with c:c.execute('insert into vocabulary_observations(vocabulary_id,skill,result,evidence,created_at) values(?,?,?,?,?)',
                (1,'recognition','correct','synthetic',dates[-1]))
            changed_cards,changed=measure()
            new_oracle,_=measure(backend=load_fsrs());assert changed_cards==new_oracle
            return {'words':words,'cards':words*2,'observations_initial':words*observations,'turns_initial':turns,
                    'uncached':uncached,'cold':cold,'warm':warm,'after_chat':after_chat,'one_word_changed':changed,'exact_match':True}
        finally:db.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--words',type=int,default=3500)
    p.add_argument('--observations',type=int,default=20,help='Observations per word')
    p.add_argument('--turns',type=int,default=50000)
    a=p.parse_args()
    if not (1<=a.words<=20000 and 0<=a.observations<=100 and 0<=a.turns<=500000):p.error('Invalid fixture size')
    print(json.dumps(run(a.words,a.observations,a.turns),indent=2))
