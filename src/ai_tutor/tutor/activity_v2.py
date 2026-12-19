"""Measured activity time for ordinary native visits, not evidence of mastery."""
import math
from uuid import uuid4

ACTIVITIES=('speaking','listening','explanation','screen')
TARGETS={
    'A0':(35,35,20,10),
    'A1':(37.5,37.5,15,10),
    'A2':(40,40,12,8),
    'B1':(42.5,42.5,10,5),
    'B2':(42.5,42.5,10,5),
    'C1':(42.5,42.5,10,5),
}
SCHEMA="""
create table if not exists v2_activity_visits (
    id text primary key,
    profile_id integer not null references profiles(id) on delete cascade,
    session_id integer not null references v2_oral_sessions(id) on delete cascade,
    level text not null,
    opened_at text not null,
    closed_at text,
    speaking real not null default 0,
    listening real not null default 0,
    explanation real not null default 0,
    screen real not null default 0,
    learner_speech real not null default 0
)
"""


class ActivityTracker:
    def __init__(self,evidence,session_id,level):
        if level not in TARGETS:
            raise ValueError('Unknown activity target level')
        self.conn=evidence.conn
        self.evidence=evidence
        self.profile=evidence.profile_id
        self.level=level
        self.id=uuid4().hex
        self.closed=False
        row=evidence._session(session_id)
        if row['mode']!='core':
            raise ValueError('Activity tracker is for ordinary lessons')
        with self.conn:
            self.conn.execute(SCHEMA)
            # A previous abrupt worker exit is still a measured visit.
            self.conn.execute('update v2_activity_visits set closed_at=? where profile_id=? and closed_at is null',
                              (evidence._now().isoformat(),self.profile))
            self.conn.execute('insert into v2_activity_visits(id,profile_id,session_id,level,opened_at) values(?,?,?,?,?)',
                              (self.id,self.profile,session_id,level,evidence._now().isoformat()))

    def add(self,category,seconds,*,learner_speech=0.):
        if category not in ACTIVITIES:
            raise ValueError('Invalid activity category')
        if self.closed:
            return
        if not isinstance(seconds,(int,float)) or not isinstance(learner_speech,(int,float)):
            return
        if not math.isfinite(seconds) or not math.isfinite(learner_speech) or not 0<=learner_speech<=seconds<=600:
            return
        if seconds==0:
            return
        # The column name comes only from the fixed ACTIVITY allowlist.
        with self.conn:
            self.conn.execute(f'update v2_activity_visits set {category}={category}+?,learner_speech=learner_speech+? where id=?',
                              (seconds,learner_speech,self.id))

    def close(self):
        if not self.closed:
            with self.conn:
                self.conn.execute('update v2_activity_visits set closed_at=? where id=?',
                                  (self.evidence._now().isoformat(),self.id))
            self.closed=True

    def snapshot(self):
        rows=list(self.conn.execute("""select speaking,listening,explanation,screen,learner_speech
            from v2_activity_visits where profile_id=? and
            (speaking+listening+explanation+screen)>0
            order by rowid desc limit 10""",(self.profile,)))
        totals=[sum(row[i] for row in rows) for i in range(5)]
        total=sum(totals[:4])
        target=dict(zip(ACTIVITIES,TARGETS[self.level]))
        return {'seconds':{k:round(v,2) for k,v in zip(ACTIVITIES,totals)},
                'percent':{k:round(v*100/total,1) if total else 0. for k,v in zip(ACTIVITIES,totals)},
                'target':target,'total_s':round(total,2),'learner_speech_s':round(totals[4],2),
                'visits':len(rows),'screen_estimated':True}

    def preferred_modality(self):
        snapshot=self.snapshot()
        seconds=snapshot['seconds']
        targets=snapshot['target']
        # Normalize by target. Do not chase an unmeasured screen quota or
        # change prerequisite, repair, delayed retrieval, assessment rules.
        return min(('listening','speaking'),key=lambda k:(seconds[k]/targets[k],k))


def choose_natural_candidate(candidates,last_goal,usable):
    """Complete the first pair, then prioritize new material over massed probes.

    Do not change evidence thresholds. Second independent contexts are
    still due, but may be separated by other goals within nearby blocks.
    """
    best=min(candidates)
    if best[1]<=1 or (best[-1]==last_goal and not usable(last_goal)):
        return best
    blocks=sorted({c[0] for c in candidates})
    nearby=[c for c in candidates if c[0] in set(blocks[:3])]
    last=[c for c in nearby if c[-1]==last_goal and c[1]==3]
    if last and not usable(last_goal):
        return min(last)
    urgent=[c for c in nearby if c[1]<=1]
    if urgent:
        return min(urgent,key=lambda c:(c[1],c[0],c[2],c[3]))
    return min(nearby,key=lambda c:(c[1],c[-1]==last_goal,c[0],c[2],c[3]))
