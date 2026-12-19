"""Bounded oral recall over the existing vocabulary log and FSRS scheduler."""
import re
from ..memory.repetition import Repetition,utc
from .dictionary import key
from .pilot_vocabulary_v2 import CARDS,PREFIX
from .contextual_recall_v2 import context_for

MAX_DAILY=3
SCHEMA="""
create table if not exists v2_vocab_review_offers (
    event_id text primary key,
    profile_id integer not null references profiles(id) on delete cascade,
    session_id integer not null references v2_oral_sessions(id) on delete cascade,
    vocabulary_id integer not null references personal_vocabulary(id) on delete cascade,
    skill text not null check(skill in ('recognition','production')),
    day text not null,
    status text not null default 'offered' check(status in ('offered','closed')),
    unique(profile_id,day,vocabulary_id)
)
"""

def norm(text):
    return key(text).strip('«»"').rstrip('.!?').replace('ё','е').strip()

def eligible_text(text,translation):
    return (len(text)<=100 and len(translation)<=100 and
            bool(re.fullmatch(r"[A-Za-z][A-Za-z '’.,!?-]*",text)) and
            bool(re.fullmatch(r"[А-Яа-яЁё][А-Яа-яЁё ,.!?-]*",translation)))

class VocabularyReview:
    def __init__(self,session,*,repetition=None):
        self.s=session
        self.v=session.vocabulary
        self.e=session.evidence
        self.conn=self.e.conn
        self.pid=self.e.profile_id
        self.repetition=repetition or Repetition(self.conn,self.pid)
        with self.conn:
            self.conn.execute(SCHEMA)

    def day(self):
        return self.e._now().astimezone().date().isoformat()

    def select(self,event_id):
        day=self.day()
        offers=list(self.conn.execute('select vocabulary_id from v2_vocab_review_offers where profile_id=? and day=?',(self.pid,day)))
        if len(offers)>=MAX_DAILY:
            return None
        offered={r[0] for r in offers}
        mapping={}
        for goal in self.s.goals:
            if goal==self.s.last_goal:
                continue
            if not all(x['introduced'] for x in self.s._status(goal).values()):
                continue
            for text,meaning in CARDS.get(goal.removeprefix(PREFIX),()):
                if eligible_text(text,meaning):
                    mapping.setdefault((norm(text),norm(meaning)),goal)
        if not mapping:
            return None
        now=self.e._now()
        candidates={}
        for row in self.conn.execute("""select id,text,translation,created_at from personal_vocabulary
                                      where profile_id=? and archived=0 and kind not in ('pattern','personal_mistake')""",(self.pid,)):
            goal=mapping.get((norm(row['text']),norm(row['translation'])))
            if goal and row['id'] not in offered and utc(row['created_at']).astimezone().date()<now.astimezone().date():
                candidates[row['id']]=(goal,row)
        if not candidates:
            return None
        cards=self.repetition.cards(now,vocabulary_ids=list(candidates),include_retrievability=False)
        for card in cards:
            if not card['due']:
                continue
            vid,skill=card['vocabulary_id'],card['skill']
            goal,row=candidates[vid]
            word,meaning=row['text'],row['translation']
            if skill=='recognition':
                scene='Небольшое повторение. Послушай знакомое выражение и скажи его значение по-русски.'
                audio=word
            else:
                scene=f'Вспомни знакомое английское выражение: «{meaning}». Скажи его по-английски.'
                audio=''
            contextual=context_for(goal.removeprefix(PREFIX),word,skill)
            if contextual:
                scene,audio=contextual['scene'],contextual['audio']
            with self.conn:
                self.conn.execute('insert into v2_vocab_review_offers(event_id,profile_id,session_id,vocabulary_id,skill,day) values(?,?,?,?,?,?)',
                                  (event_id,self.pid,self.s.session,vid,skill,day))
            return {'goal':goal,'scene':scene,'audio':audio,'answer':meaning if skill=='recognition' else word,
                    'review':{'vocabulary_id':vid,'skill':skill,'day':day,'contextual':bool(contextual),
                              'variants':contextual['variants'] if contextual else []}}
        return None

    def offer(self,task):
        r=self.conn.execute('select * from v2_vocab_review_offers where event_id=? and profile_id=? and session_id=?',
                            (task.id,self.pid,self.s.session)).fetchone()
        if not r or r['vocabulary_id']!=task.review['vocabulary_id'] or r['skill']!=task.review['skill'] or r['day']!=task.review['day']:
            return None
        return r

    def completed(self,task):
        row=self.offer(task)
        return (not row or row['status']=='closed' or bool(self.conn.execute(
            'select 1 from vocabulary_observations where event_key=? and vocabulary_id=?',
            ('v2-recall:'+task.id,row['vocabulary_id'])).fetchone()))

    def close(self,task):
        with self.conn:
            self.conn.execute("update v2_vocab_review_offers set status='closed' where event_id=? and profile_id=?",
                              (task.id,self.pid))

    @staticmethod
    def matches(task,text):
        return norm(text) in {norm(task.answer),*(norm(x) for x in task.review.get('variants',[]))}

    def submit(self,task,text,*,confirmed,source,support,command):
        row=self.offer(task)
        if self.completed(task) or row is None:
            return 'Это повторение уже завершено.',True
        if command in ('continue','refusal','question','simpler','explain_again','more_detail','tiles'):
            self.close(task)
            return ('Отложим повторение.' if command in ('continue','refusal') else
                    f'В словаре сохранён вариант: {task.answer}. Вернёмся к нему позже.'),True
        forgotten=norm(text) in ('не помню','не вспомнил','не вспомнила','забыл','забыла')
        exact=self.matches(task,text)
        allowed=confirmed and support in ('none','replay') and (source=='speech' or row['skill']=='recognition')
        result='correct' if exact else 'incorrect' if forgotten else None
        due=any(c['skill']==row['skill'] and c['due'] for c in self.repetition.cards(
            self.e._now(),vocabulary_ids=[row['vocabulary_id']],include_retrievability=False))
        recorded=bool(result and allowed and due and row['day']==self.day())
        if recorded:
            self.v.observe(row['vocabulary_id'],row['skill'],result,text,event_key='v2-recall:'+task.id)
        self.close(task)
        if exact and recorded:
            return 'Вспомнил! Продолжим.',True
        if forgotten:
            return f'Ничего страшного. Вариант из словаря: {task.answer}.',True
        if exact:
            return 'Верно. Это повторение не изменило расписание карточки.',True
        return f'В словаре сохранён вариант: {task.answer}. Другой ответ не буду автоматически считать ошибкой.',True
