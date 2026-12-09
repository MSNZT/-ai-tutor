"""Profile-scoped vocabulary and explicit learning observations; no LLM inference."""
import json
from ..config import LEVELS
from ..tutor.dictionary import key
from ..tutor.lexicon import KINDS

SKILLS = ('recognition', 'production')
RESULTS = ('incorrect', 'partial', 'correct')
STATES = ('unassessed','in_progress','demonstrated')
PERSONAL_KINDS = (*KINDS, 'personal_mistake')


def clean(value, name, maximum=4000, required=False):
    if not isinstance(value, str):
        raise ValueError(f'{name} must be a string')
    value = value.strip()
    if (required and not value) or len(value) > maximum or '\x00' in value:
        raise ValueError(f'Invalid {name}')
    return value


class PersonalVocabulary:
    def __init__(self, storage, profile_id):
        self.conn = storage.conn
        row = self.conn.execute('select target_language from profiles where id=?', (profile_id,)).fetchone()
        if row is None:
            raise KeyError('Unknown profile')
        self.profile_id, self.language = profile_id, row[0]

    def add(self, text, *, kind='word', sense='', pos='', level=None,
            translation='', example='', register='', region='', notes=''):
        return self._add(text, kind=kind, sense=sense, pos=pos, level=level,
                         translation=translation, example=example, register=register,
                         region=region, notes=notes)

    def save(self, lexicon, entry_id):
        entry = lexicon.get(entry_id)
        if entry['language'] != self.language:
            raise ValueError('Lexicon language does not match profile')
        return self._add(entry['text'], kind=entry['kind'], sense=entry['sense'],
                         pos=entry['pos'], level=entry['level'], translation=entry['translation'],
                         example=entry['example'], register=entry['register'], region=entry['region'],
                         lexicon_id=entry['id'], source_payload=entry)

    def _add(self, text, *, kind, sense='', pos='', level=None, translation='', example='',
             register='', region='', notes='', lexicon_id=None, source_payload=None):
        text = clean(text, 'text', 500, True)
        sense = clean(sense, 'sense', 500)
        pos = key(clean(pos, 'pos', 80))
        if kind not in PERSONAL_KINDS or (level is not None and level not in LEVELS):
            raise ValueError('Invalid kind or level')
        fields = [clean(v, k) for k,v in [('translation',translation),('example',example),
                  ('register',register),('region',region),('notes',notes)]]
        with self.conn:
            self.conn.execute('''insert into personal_vocabulary(profile_id,text,lookup_key,pos,sense,sense_key,kind,level,
              translation,example,register,region,notes,lexicon_id,source_payload) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              on conflict(profile_id,lookup_key,pos,sense_key) do nothing''',
              (self.profile_id,text,key(text),pos,sense,key(sense),kind,level,*fields,lexicon_id,
               json.dumps(source_payload or {},ensure_ascii=False)))
            row = self.conn.execute('''select id from personal_vocabulary where profile_id=? and lookup_key=?
                and pos=? and sense_key=?''',(self.profile_id,key(text),pos,key(sense))).fetchone()
        return self.get(row[0])

    def _row(self, entry_id):
        row = self.conn.execute('select * from personal_vocabulary where profile_id=? and id=?',
                                (self.profile_id,entry_id)).fetchone()
        if row is None:
            raise KeyError('Unknown vocabulary entry for this profile')
        return row

    def _states(self, entry_id):
        rows = self.conn.execute('''select skill,result,count(*) as n from vocabulary_observations
            where vocabulary_id=? group by skill,result''',(entry_id,)).fetchall()
        states = {skill: {'latest': 'unassessed', 'incorrect': 0, 'partial': 0, 'correct': 0} for skill in SKILLS}
        for row in rows:
            states[row['skill']][row['result']] = row['n']
        for skill in SKILLS:
            latest = self.conn.execute('''select result from vocabulary_observations where vocabulary_id=? and skill=?
                order by id desc limit 1''',(entry_id,skill)).fetchone()
            if latest:
                states[skill]['latest'] = latest[0]
        return states

    def get(self, entry_id):
        row = dict(self._row(entry_id))
        row['language'] = self.language
        row['source_payload'] = json.loads(row['source_payload'])
        row['skills'] = self._states(entry_id)
        latest = [s['latest'] for s in row['skills'].values()]
        row['learning_state'] = ('unassessed' if all(x=='unassessed' for x in latest) else
                                 'demonstrated' if all(x=='correct' for x in latest) else 'in_progress')
        return row

    def list(self, *, kind=None, level=None, state=None, archived=False, limit=50, offset=0):
        if kind is not None and kind not in PERSONAL_KINDS or level is not None and level not in LEVELS:
            raise ValueError('Invalid filter')
        if state is not None and state not in STATES:
            raise ValueError('Invalid state')
        if not 1 <= limit <= 500 or offset < 0:
            raise ValueError('Invalid pagination')
        rows = self.conn.execute('''with candidates as (
            select v.id,
              (select result from vocabulary_observations where vocabulary_id=v.id and skill='recognition' order by id desc limit 1) as r,
              (select result from vocabulary_observations where vocabulary_id=v.id and skill='production' order by id desc limit 1) as p
            from personal_vocabulary v where profile_id=? and archived=?
            and (? is null or kind=?) and (? is null or level=?)
            ), states as (
            select id, case when r is null and p is null then 'unassessed'
                when r='correct' and p='correct' then 'demonstrated' else 'in_progress' end as state from candidates)
            select id from states where (? is null or state=?) order by id desc limit ? offset ?''',
            (self.profile_id,int(archived),kind,kind,level,level,state,state,limit,offset)).fetchall()
        return [self.get(row[0]) for row in rows]

    def observe(self, entry_id, skill, result, evidence, *, event_key=None):
        if skill not in SKILLS or result not in RESULTS:
            raise ValueError('Invalid skill or result')
        evidence = clean(evidence, 'evidence', required=True)
        if event_key is not None:
            event_key = clean(event_key, 'event_key', 200, True)
        with self.conn:
            self.conn.execute('begin immediate')
            row = self._row(entry_id)
            if row['archived']:
                raise ValueError('Restore archived entry before assessment')
            if event_key is not None:
                prior = self.conn.execute('''select vocabulary_id,skill,result,evidence from vocabulary_observations
                    where event_key=?''',(event_key,)).fetchone()
                if prior is not None:
                    if tuple(prior) != (entry_id,skill,result,evidence):
                        raise ValueError('Conflicting event key')
                    return self.get(entry_id)
            self.conn.execute('insert into vocabulary_observations(vocabulary_id,skill,result,evidence,event_key) values(?,?,?,?,?)',
                              (entry_id,skill,result,evidence,event_key))
            self.conn.execute('update personal_vocabulary set updated_at=current_timestamp where id=?',(entry_id,))
        return self.get(entry_id)

    def history(self, entry_id, limit=50):
        self._row(entry_id)
        if not 1 <= limit <= 500:
            raise ValueError('Invalid limit')
        return [dict(row) for row in self.conn.execute('''select * from vocabulary_observations
            where vocabulary_id=? order by id desc limit ?''',(entry_id,limit))]

    def archive(self, entry_id, archived=True):
        with self.conn:
            self._row(entry_id)
            self.conn.execute('update personal_vocabulary set archived=?,updated_at=current_timestamp where id=?',
                              (int(archived),entry_id))
        return self.get(entry_id)

    def stats(self):
        result = {skill: {status: 0 for status in ('unassessed', *RESULTS)} for skill in SKILLS}
        rows = self.conn.execute('''select v.id,v.archived,
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='recognition' order by id desc limit 1),
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='production' order by id desc limit 1)
            from personal_vocabulary v where profile_id=?''',(self.profile_id,)).fetchall()
        archived = 0
        for _, hidden, recognition, production in rows:
            if hidden:
                archived += 1
                continue
            result['recognition'][recognition or 'unassessed'] += 1
            result['production'][production or 'unassessed'] += 1
        return {'language': self.language,'saved': len(rows)-archived,'archived': archived, **result}
