"""Daily study coordination, independent of LLM, UI, and mastery decisions.

A local calendar day freezes a bounded queue and one course target. Exercise
rows are the source of truth for attempts; a failed/assisted recall is not a
pass. Skipping an automatic review defers the remaining queue, not its FSRS due
dates. Roleplay and course retain their own assessment rules.
"""
import json
from datetime import date
from ..memory.repetition import Repetition
from .lexical_learning import LexicalLearning

MAX_REVIEWS = 5


class DailyLearning:
    def __init__(self,tutor,emit,*,today=date.today):
        self.t,self.emit,self.today=tutor,emit,today
        self.conn=tutor.storage.conn
        self.pid=tutor.profile['id']
        self.lexical=LexicalLearning(tutor,emit)

    def _row(self, day=None):
        return self.conn.execute('select * from daily_sessions where profile_id=? and day=?',
                                 (self.pid,day or self.today().isoformat())).fetchone()

    def _ensure(self, day=None):
        day=day or self.today().isoformat()
        row=self._row(day)
        if row:return row
        if day!=self.today().isoformat():raise ValueError('Cannot create a historical daily plan')
        # Never turn the unassessed vocabulary of the new lesson into a backlog.
        cards=Repetition(self.conn,self.pid).cards(include_retrievability=False)
        queue=[{'vocabulary_id':c['vocabulary_id'],'skill':c['skill']} for c in cards if c['due'] and c['reviews']>0][:MAX_REVIEWS]
        queue+=self.lexical.new_cards(cards,queue,day,MAX_REVIEWS-len(queue))
        block=self.t.lesson.current()
        bid=block.id if block else None
        with self.conn:
            self.conn.execute('insert or ignore into daily_sessions(profile_id,day,review_queue,block_id) values(?,?,?,?)',
                              (self.pid,day,json.dumps(queue),bid))
        return self._row(day)

    @staticmethod
    def _key(target):return target['vocabulary_id'],target['skill']

    def _attempts(self,row):
        results={}
        for ex in self.conn.execute("select id,state,grade,payload,hint_used from exercises where profile_id=? and block_id='review.vocabulary' and json_valid(payload) and json_extract(payload,'$.daily_day')=? order by id",(self.pid,row['day'])):
            payload=json.loads(ex['payload'])
            if payload.get('daily_day')!=row['day']:continue
            results[self._key(payload['review'])]=dict(ex)
        return results

    def _remaining(self,row,attempts):
        if row['reviews_closed'] or any(a['state']=='cancelled' for a in attempts.values()):return []
        queue=[v for v in json.loads(row['review_queue']) if self._key(v) not in attempts]
        if not queue:return []
        due={self._key(c):c for c in Repetition(self.conn,self.pid).cards(vocabulary_ids=[v['vocabulary_id'] for v in queue],include_retrievability=False) if c['due']}
        return [v for v in queue if self._key(v) in due and (due[self._key(v)]['reviews']==0 if v.get('new') else due[self._key(v)]['reviews']>0)]

    def _dialogue(self,row):
        return self.conn.execute('select * from conversation_practice where id=?',(row['dialogue_id'],)).fetchone() if row['dialogue_id'] else None

    def state(self, *, day=None):
        row=self._row(day)
        if not row:return None
        attempts=self._attempts(row)
        answered=[a for a in attempts.values() if a['state']=='answered']
        independent=sum(json.loads(a['grade'])['result']=='correct' and not a['hint_used'] for a in answered)
        remaining=self._remaining(row,attempts) if not row['finished'] else []
        pending=sum(a['state']=='pending' for a in attempts.values())
        total=len(json.loads(row['review_queue']))
        dialogue=self._dialogue(row)
        course_done=bool(row['block_id'] and row['block_id'] in self.t.lesson.completed())
        phase=('finished' if row['finished'] else 'review' if pending or remaining else 'lesson'
               if row['block_id'] and not course_done else 'dialogue')
        return {'day':row['day'],'phase':phase,'block_id':row['block_id'],'course_completed':course_done,
                'reviews':{'planned':total,'answered':len(answered),'independent_correct':independent,
                           'pending':pending,'remaining':len(remaining),'deferred':total-len(answered)-pending-len(remaining)},
                'dialogue':dialogue['state'] if dialogue else None}

    def _message(self,row,kind,text,field=None, *, narrate=None):
        # Record message and progress atomically. No imaginary learner message.
        prepare=(lambda:self.conn.execute(f'update daily_sessions set {field}=1 where profile_id=? and day=?', (self.pid,row['day']))) if field else None
        if self.t.storage.save_initiative(self.t.conversation_id,f'daily:{row["day"]}:{kind}',text,prepare):
            self.emit({'event':'text','text':text})
            if narrate:narrate(text)

    def tick(self, *, narrate=None, day=None):
        """Return True if daily flow owns initiative; False to use lesson initiative.

        Only called at lifecycle boundaries, never on every chat message.
        """
        t=self.t
        if t.mode!='study' or t.controls.paused or t.controls.draft is not None or t._board_turn is not None:return False
        if t.exercises.pending() or (t.conversation_practice and t.conversation_practice.active()):return True
        row=self._ensure(day)
        if row['finished']:return True
        if not row['announced']:
            count=len(json.loads(row['review_queue']))
            title=t.lesson.curriculum.get(row['block_id']).title if row['block_id'] else None
            if count:
                new_count=sum(bool(c.get('new')) for c in json.loads(row['review_queue']))
                text=(f'Сегодня начнём с лексики: {count} карточек, из них {new_count} — первая проверка ранее показанного материала.'
                      if new_count else f'Сегодня начнём с повторения: {count} карточек.')
                if title:text+=f' Затем займёмся темой «{title}».'
                self._message(row,'start',text,'announced',narrate=narrate)
            else:
                # With no reviews, the lesson itself is the natural opening.
                # Persist the announcement state without inventing a chat turn.
                with self.conn:
                    self.conn.execute('update daily_sessions set announced=1 where profile_id=? and day=?',(self.pid,row['day']))
        attempts=self._attempts(row)
        remaining=self._remaining(row,attempts)
        if remaining:
            target=remaining[0]
            # Recheck due state inside the exercise engine transaction.
            result=t.exercises.create_review(f'{target["vocabulary_id"]} {target["skill"]}',daily_day=row['day'])
            t.course_offer=None;t._board_emit('exercise',result)
            return True
        if not row['reviews_closed']:
            with self.conn:self.conn.execute('update daily_sessions set reviews_closed=1 where profile_id=? and day=?',(self.pid,row['day']))
        if row['block_id'] and row['block_id'] not in t.lesson.completed():
            return False # Existing course initiative; do not generate or grade here.
        dialogue=self._dialogue(row)
        practice=t.conversation_practice
        if dialogue and dialogue['state']=='active':
            # If a new conversation was opened, do not resurrect another chat.
            if dialogue['conversation_id']!=t.conversation_id:
                with self.conn:self.conn.execute("update conversation_practice set state='stopped' where id=? and state='active'",(dialogue['id'],))
                dialogue=self._dialogue(row)
            else:return True
        if not dialogue and practice and any(set(s['required'])<=t.lesson.completed() for s in practice.eligible()):
            def attach(sid):
                self.conn.execute('update daily_sessions set dialogue_id=? where profile_id=? and day=?',(sid,self.pid,row['day']))
            reply=practice.start('',completed_only=True,on_started_locked=attach)
            self.emit({'event':'text','text':reply})
            if narrate:narrate(reply)
            return True
        self.lexical.introduce(row,narrate=narrate)
        state=self.state(day=row['day']);reviews=state['reviews']
        text=f'План занятия завершён. Повторение: отвечено на {reviews["answered"]} из {reviews["planned"]}; самостоятельно верно — {reviews["independent_correct"]}.'
        if reviews['deferred']:text+=f' Не выполнено в этом плане: {reviews["deferred"]}; они не засчитаны.'
        if state['course_completed']:text+=' Тема курса пройдена.'
        if dialogue and dialogue['state']=='completed':text+=' Разговорная практика завершена.'
        elif dialogue:text+=' Диалог остановлен.'
        else:text+=' Подходящий диалог пока недоступен.'
        text+=' Можешь отдохнуть или продолжить обучение самостоятельно.'
        self._message(row,'finish',text,'finished',narrate=narrate)
        return True
