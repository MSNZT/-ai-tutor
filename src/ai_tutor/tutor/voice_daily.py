"""One voice session over the existing persisted daily plan.

Only authored A0 course tasks are spoken in this pilot. The daily scheduler
owns the review queue, course target, roleplay attachment and summary. No new
assessment rules, memory tables, or parallel schedule.
"""
import json
import re
from .voice_learning import VoiceLearning, review_norm
from .voice_intent import VoiceIntent, _CONTROLS, _QUESTION


class DailyVoiceLearning(VoiceLearning):
    def __init__(self, tutor, emit, io_factory, config, daily):
        super().__init__(tutor, emit, io_factory, config)
        self.daily=daily
        self.day_mode=False
        self.day=None
        self.started_on=None
        self.activity=None

    def state(self):
        return super().state() | {'daily':self.day_mode,'activity':self.activity,
                                 'day':self.day if self.day_mode else None}

    def start(self, confirm=True, *, daily=False):
        if not daily:
            if self.active:raise ValueError('Голосовой урок уже активен.')
            self.day_mode=False;self.activity=None;self.day=None
            return super().start(confirm)
        if self.active:raise ValueError('Голосовое занятие уже активно.')
        if type(confirm) is not bool:raise ValueError('Invalid confirmation mode')
        t=self.t;cur=self._current()
        if not self.daily or t.mode!='study' or t.controls.paused or t.controls.draft is not None or t.profile['target_language']!='en':
            raise ValueError('Голосовой дневной план доступен в режиме обучения английскому.')
        row=self.daily._row()
        practice=t.conversation_practice
        if practice and practice.active():
            active=practice.active()
            row=t.storage.conn.execute('select * from daily_sessions where profile_id=? and dialogue_id=? and finished=0',(t.profile['id'],active['id'])).fetchone()
            if not row:raise ValueError('Сначала заверши отдельный диалог в текстовом режиме.')
        if row and row['finished']:raise ValueError('Сегодняшний план уже выполнен. Можно открыть отдельный голосовой урок.')
        target=t.lesson.curriculum.get(row['block_id']) if row and row['block_id'] else None
        if not ((cur and cur['level']=='A0' and t.exercises.pedagogy and t.exercises.pedagogy.supports(cur['id'])) or (target and target.level=='A0' and target.id in t.lesson.completed())):
            raise ValueError('Голосовой дневной план пока поддерживает уроки A0.')
        pending=t.exercises.pending()
        if pending:
            if pending['block_id']=='review.vocabulary':self._validate_review(pending)
            else:
                self.block=cur['id'];self._check_pending(pending)
                if target and target.id!=self.block:raise ValueError('Заверши отдельный урок перед дневным планом.')
        # A course exercise may have been opened before the daily plan existed.
        # Freeze the target before the first grade, not after course completion.
        if pending and pending['block_id']!='review.vocabulary' and not row:self.daily._ensure()
        self.day_mode=True;self.started_on=self.daily.today().isoformat()
        self.day=row['day'] if row else self.started_on;self.activity=None
        self.confirm=confirm;self.draft=None;self.last_answer=None;self.metrics={}
        self.teaching.reset()
        self.last_goal=None;self.last_phase=None;self.last_spoken='';self.block=None;self._clear_route()
        self.active=True
        try:
            self._status('loading');t.llm.reset()
            if self.io is None:self.io=self.io_factory(t,self.config)
            self.set_speed(self.speed)
            t.course_offer=None
            self._advance()
        except Exception:
            self.stop('error');raise

    def _validate_review(self,pending):
        raw=json.loads(self.t.exercises._row(pending['id'])['payload'])
        day=raw.get('daily_day')
        if not day or not self.t.storage.conn.execute('select 1 from daily_sessions where profile_id=? and day=?',(self.t.profile['id'],day)).fetchone():
            raise ValueError('Заверши отдельное повторение в текстовом режиме.')
        if pending['kind']!='translation' or not raw.get('review'):
            raise ValueError('Неподдерживаемое голосовое повторение.')

    def _clear_board(self):
        self.t.board.apply({'type':'clear_board','payload':{}})
        self.t._board_emit('clear_board',{})

    def _advance(self):
        t=self.t
        if self.daily.today().isoformat()!=self.started_on:
            self._message('Начался новый день. Продолжим с новым дневным планом при следующем запуске. Прогресс сохранён.')
            self.stop('finished');return
        self.stage='teaching';self.exercise_id=None;self.sample=None;self.echo_key=None
        self._status('preparing')
        # tick persists messages before narration. On failure it is safe to
        # resume the existing task/dialogue rather than create a duplicate.
        narrated=[]
        def narrate(text):
            narrated.append(text);self._message(text)
        self._clear_board()
        had_pending=t.exercises.pending() is not None
        owned=self.daily.tick(narrate=narrate,day=self.day)
        pending=t.exercises.pending()
        if pending and pending['block_id']=='review.vocabulary':
            self._validate_review(pending)
            self.activity='review';self.stage='review';self.exercise_id=pending['id'];self.block=None
            if had_pending:t._board_emit('exercise',pending)
            self._message(self._task_prompt(pending),f'voice:question:{pending["id"]}')
            self._status('ready');return
        practice=t.conversation_practice
        if practice and practice.active():
            self.activity='dialogue';self.stage='dialogue';self.block=None
            self._dialogue_prompt(speak=not narrated);return
        state=self.daily.state(day=self.day)
        if state and state['phase']=='finished':
            self.stop('finished');return
        cur=self._current()
        if (not owned or pending) and cur and cur['level']=='A0' and t.exercises.pedagogy.supports(cur['id']):
            if state and state['block_id']!=cur['id']:
                raise ValueError('Текущий урок не совпадает с дневным планом.')
            self.activity='lesson';self.block=cur['id'];self.last_goal=None;self.last_phase=None
            super()._next(first=True);return
        raise ValueError('Не удалось продолжить дневной план в голосовом режиме.')

    def _next(self,first=False):
        if not self.day_mode:return super()._next(first)
        cur=self._current()
        if self.activity=='lesson' and cur and cur['id']==self.block:
            if self.daily.today().isoformat()!=self.started_on:
                self.stop('off');return
            return super()._next(first)
        if self.activity=='lesson':
            self._message('Мы закончили задания по этой теме. Посмотрим, что осталось в плане занятия.',f'voice:day-lesson-done:{self.day}:{self.block}')
        self._advance()

    def _dialogue_pending(self):
        practice=self.t.conversation_practice;row=practice.active()
        if not row or self.t.exercises.pending():raise ValueError('Диалог больше не активен.')
        scenario=practice.scenarios[row['scenario_id']];step=scenario['steps'][row['step']]
        return {'id':f'dialogue:{row["id"]}:{row["step"]}','prompt':practice._step_text(step),
                'kind':'free_response','options':[],'step':step}

    def _dialogue_prompt(self, *, speak=True):
        task=self._dialogue_pending();self.exercise_id=task['id'];self.stage='dialogue'
        self._clear_route()
        if speak:self._message(task['prompt'])
        self._status('ready')

    def _pending(self):
        if not self.day_mode or self.activity=='lesson':return super()._pending()
        if not self.active or self.t.mode!='study' or self.t.controls.paused or self.t.controls.draft is not None:
            raise ValueError('Нет активного голосового занятия.')
        p=self._dialogue_pending() if self.activity=='dialogue' else self.t.exercises.pending()
        if not p or p['id']!=self.exercise_id:
            self.stop('error');raise ValueError('Состояние занятия изменилось.')
        if self.activity=='review':self._validate_review(p)
        return p

    def _route_draft(self,pending):
        if self.day_mode and self.activity=='review' and not self._exact_draft(pending):
            if re.fullmatch(r'(?:давай )?(?:пропустим|пропусти|отложим|отложи) (?:все )?повторени[ея]',review_norm(self.draft)):
                return VoiceIntent('skip_reviews')
        if self.activity!='dialogue' or not self.day_mode:return super()._route_draft(pending)
        text=self.draft
        if not text or len(text)>2000 or '\x00' in text:return VoiceIntent('uncertain',diagnostic='invalid_transcript')
        value=review_norm(text)
        if value in {review_norm(a) for a in pending['step']['answers']}:return VoiceIntent('answer')
        # Roleplay already has a semantic classifier. Do not call another
        # model here. Russian controls and explicit metatalk only; English
        # phrases could themselves be perfectly valid dialogue replies.
        control=re.sub(r'\s+',' ',value.replace(',','')).strip()
        for action in ('stop','repeat_task','repeat','hint','resume'):
            if re.search('[а-яё]',control) and re.fullmatch(_CONTROLS[action],control):return VoiceIntent(action)
        if _QUESTION.match(value):return VoiceIntent('question')
        return VoiceIntent('answer')

    def _dialogue_reply(self,text,source, *, question=False,hint=False):
        self._status('thinking')
        try:reply,calls=self.t.conversation_practice.reply(text,source=source,question=question,hint=hint,keep_topic=True)
        except Exception:
            self._status('draft' if self.draft is not None else 'ready');raise
        self.draft=None;self.last_answer=text;self._clear_route()
        self.metrics['dialogue_model_calls']=self.metrics.get('dialogue_model_calls',0)+calls
        try:
            if reply:
                self.emit({'event':'text','text':reply+'\n\n'});self._message(reply)
            if self.t.conversation_practice.active():
                if self.daily.today().isoformat()!=self.started_on:
                    self.stop('off');return
                self._dialogue_prompt(speak=False)
            else:self._advance()
        except Exception:
            self.stop('error');raise

    def submit(self,text=None, *, question=False,automatic=False,visual=False):
        if self.day_mode and self.activity=='review' and automatic and self._route and self._route.action=='skip_reviews':
            if question or text is not None or not self.can_auto_send():raise ValueError('Нужно подтвердить расшифровку.')
            return self.skip_reviews()
        if not self.day_mode or self.activity!='dialogue':return super().submit(text,question=question,automatic=automatic,visual=visual)
        pending=self._pending()
        if self.draft is None:raise ValueError('Нет распознанного ответа.')
        if automatic and (question or text is not None or not self.can_auto_send()):raise ValueError('Нужно подтвердить расшифровку.')
        if text is not None and not isinstance(text,str):raise ValueError('Invalid transcript')
        value=(self.draft if text is None else text).strip()
        if not value or len(value)>2000 or '\x00' in value:raise ValueError('Проверь расшифровку.')
        source='speech' if value==self.draft else 'text'
        action=self._route.action if automatic else ('question' if question else 'answer')
        self._clear_route()
        if action=='stop':self.stop();return
        if action in ('repeat','repeat_task','resume'):
            self.draft=None;self._message(self.last_spoken if action=='repeat' else pending['prompt']);self._status('ready');return
        if action=='hint':self._dialogue_reply(value,source,hint=True);return
        if action not in ('answer','question'):raise ValueError('Нужно подтвердить намерение.')
        self._dialogue_reply(value,source,question=action=='question')

    def hint(self):
        if self.day_mode and self.activity=='dialogue':
            self._pending();self._dialogue_reply('','text',hint=True);return
        return super().hint()

    def skip_reviews(self):
        if not self.day_mode or self.activity!='review':raise ValueError('Нет активного этапа повторения.')
        pending=self._pending()
        # A pending card can belong to yesterday. Defer today's remaining
        # queue as well, otherwise the same due card can reappear immediately.
        old_day=json.loads(self.t.exercises._row(pending['id'])['payload'])['daily_day']
        if old_day!=self.day:self.daily._ensure(self.day)
        self.t.submit_board_action(self.t.conversation_id,pending['id'],'cancel')
        if old_day!=self.day:
            with self.daily.conn:self.daily.conn.execute('update daily_sessions set reviews_closed=1 where profile_id=? and day=?',(self.daily.pid,self.day))
        self.draft=None;self._clear_route()
        try:
            self._message('Хорошо, отложим оставшиеся повторения. Вернёмся к ним позже.',f'voice:review-defer:{self.day}')
            self._advance()
        except Exception:
            self.stop('error');raise
