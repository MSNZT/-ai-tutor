"""FSRS 6 schedule derived from immutable, profile-scoped vocabulary observations.

Cache only committed per-word card states, never answers or due flags. Revisions
are transactional; a new observation invalidates just its word. The cache is
connection-local, bounded, and rebuildable from the observation log.
"""
from collections import OrderedDict
from datetime import datetime, timezone

SKILLS = ('recognition', 'production')
MAX_CACHED_WORDS = 20_000
SQL_BATCH = 400


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        raise ValueError('Expected timezone-aware review time')
    return value.astimezone(timezone.utc)


def load_fsrs():
    try:
        from fsrs import Scheduler, Card, Rating
    except ImportError as exc:
        raise ValueError("Install FSRS first: uv pip install 'fsrs==6.3.0'") from exc
    return Scheduler(desired_retention=0.9, enable_fuzzing=False), Card, Rating


class Repetition:
    def __init__(self, conn, profile_id, *, backend=None):
        self.conn, self.pid = conn, profile_id
        self.scheduler, self.card_type, self.rating = backend if backend is not None else load_fsrs()
        # Explicit injected schedulers can have different parameters. Never share them.
        self.use_cache = backend is None and hasattr(conn, '__dict__')
        self.replayed_observations = 0
        self.cache_hits = 0

    def _states(self, vocabulary_ids=None):
        self.replayed_observations = self.cache_hits = 0
        ids = None if vocabulary_ids is None else sorted(set(vocabulary_ids))
        if ids == []:
            return {}
        own_tx = not self.conn.in_transaction
        if own_tx:
            self.conn.execute('begin')
        try:
            key = (self.pid, type(self.scheduler), self.card_type, self.rating)
            stored = getattr(self.conn, 'review_cache', None) if self.use_cache else None
            cache = stored[1] if stored and stored[0] == key else OrderedDict()
            rows = []
            groups = [None] if ids is None else [ids[i:i+SQL_BATCH] for i in range(0,len(ids),SQL_BATCH)]
            for group in groups:
                sql = '''select v.id,v.created_at,coalesce(r.revision,0) as revision
                    from personal_vocabulary v left join review_revisions r on r.vocabulary_id=v.id
                    where v.profile_id=? and v.archived=0 and length(trim(v.translation))>0
                    and v.kind<>'personal_mistake' and length(v.text)<=500 and length(v.translation)<=500'''
                params = [self.pid]
                if group is not None:
                    sql += ' and v.id in (' + ','.join('?' for _ in group) + ')'
                    params += group
                rows.extend(self.conn.execute(sql,params))
            states, dirty, revisions = {}, [], {}
            for row in rows:
                vid = row['id']; stamp = (row['revision'], row['created_at'])
                revisions[vid] = stamp
                saved = cache.get(vid)
                if saved and saved[0] == stamp:
                    states[vid] = saved[1]; self.cache_hits += 1
                else:
                    dirty.append(vid)
                    states[vid] = {skill: (self.card_type(card_id=vid*2+i, due=utc(row['created_at'])),0)
                                   for i,skill in enumerate(SKILLS)}
            for start in range(0,len(dirty),SQL_BATCH):
                batch=dirty[start:start+SQL_BATCH]
                sql='''select vocabulary_id,skill,result,created_at from vocabulary_observations
                    where vocabulary_id in ('''+','.join('?' for _ in batch)+') order by vocabulary_id,created_at,id'
                for row in self.conn.execute(sql,batch):
                    vid,skill=row['vocabulary_id'],row['skill']
                    card,count=states[vid][skill]
                    rating=self.rating.Good if row['result']=='correct' else self.rating.Again
                    card,_=self.scheduler.review_card(card,rating,review_datetime=utc(row['created_at']))
                    states[vid][skill]=(card,count+1)
                    self.replayed_observations += 1
            if own_tx:
                self.conn.commit()
        except BaseException:
            if own_tx:self.conn.rollback()
            raise
        # Do not publish states computed inside the caller's write transaction.
        # A rollback can otherwise reuse a revision number for different evidence.
        if self.use_cache and own_tx:
            if ids is None:
                cache=OrderedDict((vid,value) for vid,value in cache.items() if vid in states)
            for vid,state in states.items():
                cache[vid]=(revisions[vid],state);cache.move_to_end(vid)
            while len(cache)>MAX_CACHED_WORDS:cache.popitem(last=False)
            self.conn.review_cache=(key,cache)
        return states

    def _summaries(self, states, now, include_retrievability):
        result=[]
        for vid,skills in states.items():
            for skill,(card,count) in skills.items():
                due=utc(card.due)
                result.append({'vocabulary_id':vid,'skill':skill,'reviews':count,
                    'due_at':due.isoformat(),'due':due<=now,
                    'state':card.state.name.lower() if count else 'new',
                    'retrievability':round(self.scheduler.get_card_retrievability(card, now),4) if count and include_retrievability else None})
        return sorted(result,key=lambda c:(not c['due'],c['reviews']==0,c['due_at'],c['vocabulary_id'],SKILLS.index(c['skill'])))

    def cards(self, now=None, *, vocabulary_ids=None, include_retrievability=True):
        now = utc(now) if now is not None else datetime.now(timezone.utc)
        return self._summaries(self._states(vocabulary_ids), now, include_retrievability)

    def status(self, now=None, limit=20):
        now = utc(now) if now is not None else datetime.now(timezone.utc)
        states = self._states()
        cards = self._summaries(states, now, False)
        due=[c for c in cards if c['due']]
        queue=due[:limit]
        for item in queue:
            card,count=states[item['vocabulary_id']][item['skill']]
            if count:item['retrievability']=round(self.scheduler.get_card_retrievability(card,now),4)
        return {'desired_retention':0.9,'total_cards':len(cards),'due':len(due),
                'new_due':sum(c['reviews']==0 for c in due),'review_due':sum(c['reviews']>0 for c in due),
                'next_due_at':min((c['due_at'] for c in cards if not c['due']),default=None),
                'queue':queue}

    def next(self, now=None):
        return next(iter(self.status(now,limit=1)['queue']),None)
