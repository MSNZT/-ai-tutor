"""Native desktop adapter for the V2 controller, not a second curriculum.

One worker owns the controller and audio. Each request is serialized by the
existing JSON-lines transport. No mic recording during playback. A failed
structured provider call keeps the same task and learner turn in memory.
"""
from time import monotonic
import json

from ..inference.provider import ProviderUnavailable
from ..audio.interruption import AudioInterrupted, interrupted, check
from .session_v2 import MATERIAL, MARATHON_PLANS
from .task_presentation_v2 import presentation, feedback_for_display
from .board_practice_v2 import KINDS as BOARD_KINDS, public as board_public, grade as board_grade


class AudioError(RuntimeError):
    pass


PRONUNCIATION_SAMPLES = {
    'greet': 'Hello!', 'farewell': 'Bye!', 'thanks': 'Thank you!',
    'name-answer': "I'm Alex.", 'name-ask': "What's your name?",
}


def course_snapshot(evidence):
    report = evidence.course_report()
    for row in report['levels']:
        row['checkpoint_ready'] = evidence.level_readiness(row['level'])['ready']
        row['topics']=[]
        for goal,spec in evidence.pilot.goals.items():
            if spec.get('level','A0')!=row['level']:
                continue
            row['topics'].append({'id':goal,'title':spec['outcome'],
                                 'demonstrated':all(evidence.status(goal,skill)['demonstrated'] for skill in ('listening','speaking'))})
    marathons = []
    for mid, spec in evidence.pilot.marathons.items():
        if mid not in MARATHON_PLANS:
            continue
        for mode in spec['mode_options']:
            # Match the actual TutorSessionV2 admission policy.
            eligibility = 'listening_marathon' if mode == 'listening_marathon' else 'immersion_marathon'
            if eligibility not in spec['mode_options']:
                continue
            scope = evidence.marathon_scope(mid, eligibility)
            marathons.append({'id': mid, 'mode': mode, 'scenario': spec['scenario'],
                              'level': spec['level_ceiling'], 'ready': scope['ready']})
    report['marathons'] = marathons
    return report


class V2DesktopSession:
    def __init__(self, session, io, emit, *, minutes=15, clock=monotonic, auto_accept=False, pronunciation=True, learner_name='', teacher_name='', returning=False, natural=False, resume_store=None):
        if minutes is not None and (type(minutes) is not int or minutes not in (15, 30, 45)):
            raise ValueError('Выбери 15, 30 или 45 минут.')
        if type(auto_accept) is not bool or type(pronunciation) is not bool:
            raise ValueError('Некорректные настройки голосового режима.')
        self.session, self.io, self.emit = session, io, emit
        self.natural = natural
        self.session.natural_desktop = natural
        self.resume_store = resume_store
        self.session.durable_lesson = resume_store is not None
        self.activity = None
        if resume_store is not None:
            from .activity_v2 import ActivityTracker
            self.activity = ActivityTracker(session.evidence,session.session,session.current_level)
            self.session.activity_tracker = self.activity
        self.tiles_started = None
        self.learner_name = learner_name.strip()[:60]
        self.teacher_name = teacher_name.strip()[:40]
        self.returning = returning
        self.stt_backend=getattr(io,'stt_backend','whisper')
        self.auto_accept = auto_accept and not session.checkpoint
        if hasattr(io,'verify_transcript'):
            io.verify_transcript=self.auto_accept
        self.pronunciation_enabled = pronunciation
        self.pronunciation_result = None
        self.pronunciation_sample = ''
        self.history = []
        self.audio_pending = None
        self.audio_metrics = {}
        self.clock, self.minutes = clock, minutes
        self.started = clock()
        self.paused_at = None
        self.resume_phase = 'ready'
        self.active = True
        self.phase = 'loading'
        self.reason = ''
        self.draft = ''
        self.draft_source = 'text'
        self.reply = ''
        self.last_feedback = ''
        self.last_feedback_goal = None
        self.note = ''
        self.teaching_card = None
        self.board_interlude = False
        self.board_result = None
        self.board_started = None
        self.transcript = ''
        self.error = ''
        self.scene = ''
        self.goal_title = ''
        self.visible_task = None
        self.pending = None
        self.retryable = False
        self.retry_at = 0.
        self.silences = 0
        self.reviewed = set()
        self.last_practice = None
        self.provider = session.provider
        self.old_retry = None
        if hasattr(self.provider, 'structured_retries'):
            self.old_retry = (self.provider.structured_retries, self.provider.on_retry)
            self.provider.structured_retries = 1
            self.provider.on_retry = lambda: self._status('retrying')

    def _board_allowed(self):
        task=self.session.task
        if self.board_interlude:
            return bool(self.teaching_card and not task and not self.session.pending_intro and not self.session.conversation and not self.session.checkpoint and not self.session.marathon)
        return bool(self.teaching_card and task and task.id==self.visible_task and not self.session.checkpoint
                    and not self.session.marathon and not self.session.conversation and not task.review
                    and self.session.support not in ('none','replay'))

    def _board_exercise(self):
        return self._board_allowed() and self.teaching_card['type'] in BOARD_KINDS

    def _clear_board(self):
        self.board_interlude=False
        self.teaching_card=None
        self.board_result=None
        self.board_started=None

    def _offer_warmup(self,goal):
        if not self.natural or self.resume_store is None or self._board_exercise():
            return False
        from .screen_warmup_v2 import offer
        card=offer(self.session,goal)
        if not card:
            return False
        self._clear_board()
        self.teaching_card=card
        self.board_interlude=True
        self.visible_task=None
        self.goal_title='Короткое закрепление'
        self.scene=self.note=self.reply=self.transcript=''
        self._status('board_practice')
        return True

    def _check_board(self,request,phases):
        if self.board_interlude:
            if not self.active or self.phase not in phases:
                raise ValueError('Это действие сейчас недоступно.')
        else:
            self._check_task(request,phases)
        if not self._board_exercise() or request.get('card_id')!=self.teaching_card['id']:
            raise ValueError('Это упражнение больше не актуально.')

    def _view(self):
        return {'active': self.active, 'phase': self.phase, 'reason': self.reason,
                'draft': self.draft, 'reply': self.reply, 'note': self.note,
                'teaching_card':self.teaching_card if self._board_allowed() and not self._board_exercise() else None,
                'board_practice':board_public(self.teaching_card,self.board_result) if self._board_exercise() else None,
                'board_interlude':self.board_interlude,
                'last_feedback': self.last_feedback if not self.session.task or self.session.task.goal!=self.last_feedback_goal else '',
                'vocabulary_review':bool(self.session.task and self.session.task.review),
                'task_presentation': self._presentation().public() if self.session.task and self.visible_task==self.session.task.id else None,
                'transcript': self.transcript, 'error': self.error,
                'scene': self.scene, 'goal_title': self.goal_title,
                'task_id': self.visible_task, 'retryable': self.retryable,
                'retry_wait_s': max(0., self.retry_at-self.clock()),
                'has_pending': self.pending is not None,
                'minutes': self.minutes, 'auto_accept':self.auto_accept,
                'stt_backend':self.stt_backend,
                'resumable':self.resume_store is not None and not self.session.closed,
                'activity':self.activity.snapshot() if self.activity is not None else None,
                'history':list(self.history), 'audio_metrics':self.audio_metrics,
                'pronunciation':self.pronunciation_result,
                'pronunciation_sample':self.pronunciation_sample,
                'pronunciation_available':bool(self._sample()),
                'audio_retryable':self.audio_pending is not None}

    def state(self):
        return self._view() | {'session': self.session.state(), 'last_practice': self.last_practice}

    def _status(self, phase):
        if phase=='tiles':
            if self.phase!='tiles' or self.tiles_started is None:
                self.tiles_started=self.clock()
        elif self.phase=='tiles':
            self.tiles_started=None
        if phase=='board_practice':
            if self.phase!='board_practice' or self.board_started is None:
                self.board_started=self.clock()
        elif self.phase=='board_practice':
            self.board_started=None
        self.phase = phase
        if self.resume_store is not None:
            self.resume_store.save(self)
        self.emit({'event': 'v2_status', 'data': self._view()})

    def _presentation(self):
        task=self.session.task
        level=self.session.evidence.pilot.goals[task.goal].get('level','A0')
        return presentation(task,level,conversation=bool(self.session.conversation),
                            checkpoint=self.session.checkpoint,marathon=self.session.marathon)

    def _sample(self):
        task = self.session.task
        if not self.active or not self.pronunciation_enabled or not task or task.review or task.kind!='speaking' or self.session.checkpoint or self.session.marathon or self.session.conversation:
            return ''
        sample = PRONUNCIATION_SAMPLES.get(task.goal.rsplit('.',1)[-1],'')
        engine = getattr(self.io,'pronunciation',None)
        return sample if sample and engine and engine.available(sample) else ''

    def _history(self, role, text):
        if text:
            if role=='tutor' and text!='[Аудиореплика задания скрыта]':
                self.session.recent_tutor_replies=(self.session.recent_tutor_replies+[text])[-4:]
            self.history.append({'role':role,'text':text})
            self.history = self.history[-60:]

    def _say(self, text):
        if not text:
            return
        self._status('speaking')
        try:
            self.io.speak(text)
        except Exception as exc:
            raise AudioError('Не удалось воспроизвести речь.') from exc

    def _play(self, parts, after, *, record=True, activity='explanation'):
        # Never send protected task audio to the transcript.
        parts = [(text, visible) for text, visible in parts if text]
        if record:
            for text, visible in parts:
                self._history('tutor',text if visible else '[Аудиореплика задания скрыта]')
        self.audio_pending = (parts, after, activity)
        self._play_pending()

    def _play_pending(self):
        parts, after, activity = self.audio_pending
        self.error = ''
        if interrupted():
            self._status('audio_interrupted')
            return
        if parts:
            self._status('speaking')
            try:
                texts = [text for text,_ in parts]
                if hasattr(self.io,'speak_many'):
                    self.io.speak_many(texts)
                else:
                    for text in texts:
                        check()
                        self.io.speak(text)
                check()
            except AudioInterrupted:
                self._status('audio_interrupted')
                return
            except Exception as exc:
                if interrupted():
                    self._status('audio_interrupted')
                    return
                self.audio_metrics = getattr(self.io,'last_voice_metrics',{}) or {'error_types':[type(exc).__name__]}
                print('V2 playback interrupted: '+json.dumps(self.audio_metrics),flush=True)
                self.error = 'Не удалось воспроизвести речь. Задание и уже сохранённые результаты не потеряны.'
                self._status('audio_failed')
                return
            self.audio_metrics = getattr(self.io,'last_voice_metrics',{})
            if self.activity is not None:
                self.activity.add(activity,self.audio_metrics.get('speech_audio_s',0.))
        self.audio_pending = None
        after()

    def _phone_feedback(self, sample=None):
        analyze = getattr(self.io,'pronunciation_feedback',None)
        if not self.pronunciation_enabled or not analyze:
            return None
        try:
            result = analyze(sample)
            if result is None:
                return None
            return {'status':result.status,'text':result.text,
                    'sample':sample or '', 'mode':'imitation' if sample else 'recognized_phrase'}
        except Exception as exc:
            print('V2 pronunciation error: '+type(exc).__name__,flush=True)
            return {'status':'unavailable','text':'Акустический анализ сейчас недоступен.','sample':sample or ''}

    def _time_due(self):
        return (self.minutes is not None and not self.session.marathon and not self.session.checkpoint
                and self.clock()-self.started >= self.minutes*60)

    def _review(self, state):
        report = state.get('practice_report')
        if not report:
            return False
        key = report.get('conversation') or ('marathon' if self.session.marathon else None)
        if key is None or key in self.reviewed:
            return False
        # A marathon report is partial until its final task.
        if self.session.marathon and not report.get('completed'):
            return False
        self.reviewed.add(key)
        self.last_practice = report
        parts = [(row['feedback'],True) for row in report['notes'] if row['feedback']]
        if parts:
            self.reply = parts[-1][0]
            self._play(parts,self._advance)
            return True
        return False

    def suspend(self):
        """End this UI visit without ending the underlying ordinary lesson."""
        if not self.active:
            return
        if self.resume_store is None or self.session.closed:
            self.finish()
            return
        self.resume_store.save(self)
        if self.activity is not None:
            self.activity.close()
        self.reason='suspended'
        self.active=False
        if self.old_retry is not None:
            self.provider.structured_retries,self.provider.on_retry=self.old_retry
        try:
            release=getattr(self.io,'release_pronunciation',None)
            if release:
                release()
        finally:
            self.io=None
            self.phase='finished'
            self.emit({'event':'v2_status','data':self._view()})

    def restore(self,data,interrupted=False):
        from .lesson_resume_v2 import restore_view
        phase=restore_view(self,data,interrupted)
        hello=f'С возвращением, {self.learner_name}!' if self.learner_name else 'С возвращением!'
        if phase=='draft':
            self._play([(hello+' Остался неподтверждённый ответ. Проверь его перед отправкой.',True)],
                       lambda:self._status('draft'))
        elif phase in ('board_practice','board_result'):
            self._play([(hello+' Продолжим упражнение на доске.',True)],lambda:self._status(phase))
        elif phase=='tiles':
            self._play([(hello+' Продолжим собирать фразу.',True)],lambda:self._status('tiles'))
        else:
            self._play([(hello+' Продолжим с того места, где остановились.',True)],self._advance)

    def finish(self, reason='learner_stop', *, announce=False):
        if not self.active:
            return
        self.reason = reason
        self.audio_pending = None
        self.pending = None
        self.draft = ''
        self.retryable = False
        self.retry_at = 0.
        try:
            self.session.finish()
            if announce:
                if self.session.checkpoint:
                    report = self.session.state()['checkpoint_report']
                    message = ('Внутренняя проверка пройдена. Это не сертификат уровня.'
                               if report['passed'] else 'Результаты сохранены. Вернёмся к навыкам, которым нужна практика.')
                else:
                    message = 'На сегодня закончим. Результаты сохранены. Продолжим в следующий раз.'
                self.reply = message
                self._history('tutor',message)
                try:
                    self._say(message)
                except AudioError as exc:
                    self.error = str(exc)
        finally:
            self.active = False
            if self.activity is not None:
                self.activity.close()
            if self.old_retry is not None:
                self.provider.structured_retries, self.provider.on_retry = self.old_retry
            try:
                release = getattr(self.io, 'release_pronunciation', None)
                if release:
                    release()
            finally:
                self.io = None
                self._status('finished')

    def start(self):
        try:
            if self.session.checkpoint:
                greeting = 'Проверим знакомый материал в новых ситуациях. Можно повторить вопрос, пропустить или остановиться.'
            elif self.session.marathon:
                greeting = 'Начинаем разговорную практику на знакомом материале. Если нужно, попроси помощи.'
            elif self.natural:
                hello = f'Привет, {self.learner_name}!' if self.learner_name else 'Привет!'
                if self.returning:
                    greeting = hello+' Рад снова тебя слышать. Продолжим с того, что ещё нужно освоить.'
                else:
                    introduction = f' Я {self.teacher_name}, твой преподаватель английского.' if self.teacher_name else ' Я буду твоим преподавателем английского.'
                    greeting = hello+introduction+' Будем разговаривать в твоём темпе. Ошибаться здесь нормально.'
            else:
                greeting = 'Привет! Продолжим английский. Если что-то непонятно, спрашивай.'
            self._play([(greeting,True)],self._advance)
        except Exception:
            self.finish('startup_error')
            raise

    def _advance(self):
        # The controller alone chooses introductions, review, tasks and
        # dialogues. The adapter only renders/delivers its current state.
        for _ in range(64):
            state = self.session.state()
            if state['stage'] == 'finished':
                self.finish('learner_stop')
                return
            if state['stage'] == 'paused':
                if self.paused_at is None:
                    self.paused_at = self.clock()
                self._status('paused')
                return
            if self._review(state):
                return
            if state['stage'] == 'complete_or_deferred':
                if self.session.next_review(force=True):
                    continue
                self.finish('complete_or_deferred', announce=True)
                return
            if self._time_due():
                self.finish('time_limit', announce=True)
                return
            if state['stage'] == 'between':
                self.session.next()
                continue
            self.goal_title = state['goal_title']
            if state['stage'] == 'introduce':
                goal = state['goal']
                self.visible_task = None
                self._clear_board()
                self.scene = ''
                self.reply = ''
                self.transcript = ''
                self.note = MATERIAL[goal]['board']
                def introduced():
                    self.session.intro_delivered(goal)
                    self._advance()
                self._play([(MATERIAL[goal]['model'],True)],introduced)
                return
            task = self.session.task
            if task and task.review:
                self.goal_title='Повторение словаря'
            if state['stage'] != 'dialogue' or task is None:
                raise RuntimeError('Unexpected V2 session state')
            if self.visible_task != task.id:
                self.visible_task = task.id
                self._clear_board()
                self.scene = self._presentation().instruction if self.natural else task.scene
                self.note = self.transcript = self.reply = ''
            if not self.session.delivered:
                def delivered():
                    self.session.task_delivered(task.id)
                    self._status('ready')
                spoken=self._presentation().spoken_instruction if self.natural else self.scene
                self._play([(spoken,True),(task.audio,False)],delivered,activity='listening' if task.kind=='listening' else 'speaking')
            else:
                self._status('ready')
            return
        raise RuntimeError('V2 session did not reach a playable task')

    def _check_task(self, request, phases):
        if not self.active or self.phase not in phases:
            raise ValueError('Это действие сейчас недоступно.')
        task = self.session.task
        if not task or request.get('task_id') != task.id:
            raise ValueError('Это задание больше не актуально.')
        return task

    def _listen(self, request):
        self._check_task(request, ('ready',))
        if self._time_due():
            self.finish('time_limit', announce=True)
            return
        self._status('listening')
        try:
            value = self.io.listen()
        except Exception as exc:
            raise AudioError('Не удалось записать или распознать речь.') from exc
        if value is not None and not isinstance(value, str):
            raise AudioError('Некорректный результат распознавания.')
        if self.activity is not None:
            speech=getattr(self.io,'last_speech_s',0.)
            kind=self.session.task.kind
            self.activity.add('listening' if kind=='listening' else 'speaking',speech,learner_speech=speech)
        from ..inference.transcript_quality import valid_transcript
        self.draft = value.strip() if valid_transcript(value) else ''
        self.draft_source = 'speech' if self.draft else 'text'
        if interrupted():
            self._status('draft' if self.draft else 'ready')
            return
        if not self.draft:
            self.silences += 1
            if self.silences >= 5:
                if self.natural:
                    self.resume_phase = 'ready'
                    self.paused_at = self.clock()
                    self.session.pause()
                    self.silences = 0
                    self._status('paused')
                else:
                    self.finish('silence', announce=True)
            else:
                self._status('ready')
            return
        self.silences = 0
        self._status('draft')
        if self.auto_accept and not self.session.task.review and getattr(self.io,'last_auto_acceptable',False) and len(self.draft)<=2000:
            self._submit({'task_id':self.visible_task},automatic=True)

    def _submit(self, request, *, automatic=False):
        task = self._check_task(request, ('ready', 'draft'))
        text = request.get('text', self.draft)
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 2000:
            raise ValueError('Нужен непустой ответ до 2000 символов.')
        text = text.strip()
        # Correcting an STT transcript into different text cannot establish
        # what the microphone actually heard. Typed listening answers may
        # establish comprehension; V2 already rejects typed speaking evidence.
        source = 'speech' if self.phase == 'draft' and self.draft_source=='speech' and text == self.draft else 'text'
        acceptance = ('automatic' if automatic else 'manual') if source=='speech' else None
        self.pending = (task.id, text, source, acceptance)
        self.draft = text
        self.draft_source = source
        self._process()

    def _process(self):
        task_id, text, source, acceptance = self.pending
        answered_goal=self.session.task.goal if self.session.task else None
        ordinary_answer=bool(self.session.task and not self.session.task.review and not self.session.conversation and not self.session.checkpoint and not self.session.marathon)
        self.error = ''
        self.retryable = False
        self.retry_at = 0.
        self._status('processing')
        try:
            result = self.session.submit(task_id, text, confirmed=True, source=source,transcript_acceptance=acceptance)
        except ProviderUnavailable as exc:
            # TutorSessionV2 calls the provider before applying the response,
            # persisting evidence or advancing the task. Re-submit only that
            # same unprocessed turn, not an already committed observation.
            self.retryable = bool(getattr(exc, 'retryable', False))
            self.retry_at = self.clock() + max(0., getattr(exc, 'retry_after', None) or 0.)
            self.error = ('Связь с моделью прервана. Ответ сохранён в этом занятии.'
                          if self.retryable else 'Модель недоступна. Ответ не оценён. Проверь ключ, бюджет или настройки.')
            self._status('failed')
            return
        except ValueError:
            # A rejected structured response is not a network retry. Avoid
            # replaying an arbitrary error after a potentially committed write.
            self.error = 'Не удалось надёжно обработать ответ. Занятие остановлено без повторной отправки.'
            self.finish('invalid_response')
            return
        self.pending = None
        self.draft = ''
        self.draft_source = 'text'
        self._history('learner',text)
        self.reply = result['reply']
        if result.get('teaching_card'):
            self._clear_board()
            self.teaching_card=result['teaching_card']
        if not self.session.task or self.session.task.id!=task_id:
            self._clear_board()
        if self.natural and result['intent']=='answer' and not self.session.checkpoint:
            # Keep the last meaningful feedback visible after the next task
            # replaces the current board. Never include a hidden prompt.
            if not self.session.marathon:
                self.reply=feedback_for_display(self.reply,self.last_feedback)
            if self.reply:
                self.last_feedback=self.reply
                self.last_feedback_goal=answered_goal
        self.pronunciation_result = None
        def after_feedback():
            if result['intent']=='stop' and self.resume_store is not None:
                self.suspend()
                return
            if source=='speech' and result['intent']=='answer' and not self.session.checkpoint:
                self.pronunciation_result = self._phone_feedback()
            if self._board_exercise():
                self._status('board_result' if self.board_result else 'board_practice')
            elif result['intent']=='tiles':
                self._status('tiles')
            elif ordinary_answer and result['intent']=='answer' and answered_goal and self._offer_warmup(answered_goal):
                return
            else:
                self._advance()
        self._play([(self.reply,True),(result.get('audio'),False)],after_feedback)

    def handle(self, request):
        action = request.get('action')
        if action == 'v2_stop':
            if self.resume_store is not None:
                self.suspend()
            else:
                self.finish()
            return
        if not self.active:
            raise ValueError('Занятие уже завершено.')
        try:
            if action == 'v2_audio_retry':
                if self.phase!='audio_failed' or self.audio_pending is None:
                    raise ValueError('Нет прерванного воспроизведения.')
                reset=getattr(self.io,'reset_devices',None)
                if reset:
                    try:
                        reset()
                    except Exception:
                        self.error='Аудиоустройство пока недоступно. Проверь системный вывод или перезапусти приложение; урок сохранён.'
                        self._status('audio_failed')
                        return
                self._play_pending()
            elif action == 'v2_mic_retry':
                if self.phase!='mic_failed':
                    raise ValueError('Микрофон не требует восстановления.')
                reset=getattr(self.io,'reset_devices',None)
                if reset:
                    try:
                        reset()
                    except Exception:
                        self.error='Микрофон пока недоступен. Проверь системный вход или перезапусти приложение.'
                        self._status('mic_failed')
                        return
                self.error = ''
                self._status('ready')
            elif action == 'v2_pronunciation_start':
                self._check_task(request,('ready',))
                sample = self._sample()
                if not sample:
                    raise ValueError('Для этой цели нет подготовленного образца произношения.')
                self.session._add_support('model')
                self.pronunciation_sample = sample
                self.pronunciation_result = None
                self._play([('Послушай и повтори.',True),(sample,True)],lambda:self._status('pronunciation_ready'))
            elif action == 'v2_pronunciation_listen':
                self._check_task(request,('pronunciation_ready','pronunciation_result'))
                self._status('listening')
                try:
                    record = getattr(self.io,'record_pronunciation',None)
                    result = record(self.pronunciation_sample) if record else None
                except Exception as exc:
                    self.error = 'Не удалось записать образец. Попробуй ещё раз.'
                    print('V2 pronunciation input: '+type(exc).__name__,flush=True)
                    self._status('pronunciation_ready')
                    return
                self.pronunciation_result = ({'status':result.status,'text':result.text,
                    'sample':self.pronunciation_sample,'mode':'imitation'} if result else None)
                if self.pronunciation_result is None:
                    self.pronunciation_result = {'status':'uncertain','text':'Не удалось получить подходящую запись. Попробуй ещё раз.','sample':self.pronunciation_sample,'mode':'imitation'}
                self._status('pronunciation_result')
            elif action == 'v2_pronunciation_repeat':
                self._check_task(request,('pronunciation_ready','pronunciation_result'))
                self._play([(self.pronunciation_sample,True)],lambda:self._status('pronunciation_ready'))
            elif action == 'v2_pronunciation_exit':
                self._check_task(request,('pronunciation_ready','pronunciation_result'))
                self.pronunciation_sample = ''
                self.error = ''
                self._status('ready')
            elif action == 'v2_board_submit':
                self._check_board(request,('board_practice',))
                if self.board_result is not None:
                    raise ValueError('Это упражнение больше не актуально.')
                self.board_result=board_grade(self.teaching_card,request.get('ids'))
                if self.activity is not None and self.board_started is not None:
                    self.activity.add('screen',min(60.,max(0.,self.clock()-self.board_started)))
                self._status('board_result')
            elif action == 'v2_board_exit':
                self._check_board(request,('board_practice','board_result'))
                interlude=self.board_interlude
                self._clear_board()
                if interlude:
                    self._advance()
                else:
                    self._status('ready')
            elif action == 'v2_listen':
                self._listen(request)
            elif action == 'v2_submit':
                self._submit(request)
            elif action == 'v2_retry':
                self._check_task(request, ('failed',))
                if not self.pending or not self.retryable:
                    raise ValueError('Этот сбой нельзя повторить автоматически.')
                if self.clock() < self.retry_at:
                    raise ValueError('Сервер просит подождать перед повтором.')
                self._process()
            elif action == 'v2_discard':
                self._check_task(request, ('draft', 'failed'))
                self.pending = None
                self.draft = self.error = ''
                self.draft_source = 'text'
                self.retryable = False
                self.retry_at = 0.
                self._status('ready')
            elif action == 'v2_pause':
                if self.phase not in ('ready', 'draft', 'failed', 'tiles','audio_failed','mic_failed','pronunciation_ready','pronunciation_result','board_practice','board_result','audio_interrupted'):
                    raise ValueError('Сначала дождись завершения текущего действия.')
                self.resume_phase = self.phase
                self.paused_at = self.clock()
                self.session.pause()
                self._status('paused')
            elif action == 'v2_resume':
                if self.phase != 'paused':
                    raise ValueError('Занятие не на паузе.')
                if self.paused_at is not None:
                    self.started += self.clock()-self.paused_at
                    self.paused_at = None
                self.session.resume(advance=not self.board_interlude)
                phase, self.resume_phase = self.resume_phase, 'ready'
                if phase=='audio_interrupted' and self.audio_pending is not None:
                    self._play_pending()
                elif phase != 'ready':
                    self._status(phase)
                else:
                    self._advance()
            elif action == 'v2_repeat':
                task = self._check_task(request, ('ready', 'tiles'))
                phase = self.phase
                self._play([(self.session.replay(task.id) or task.scene,False)],lambda:self._status(phase),activity='listening')
            elif action == 'v2_transcript':
                task = self._check_task(request, ('ready',))
                self.transcript = self.session.reveal_transcript(task.id)
                self._history('tutor',self.transcript)
                self._status('ready')
            elif action == 'v2_tiles':
                task = self._check_task(request, ('ready',))
                self.session.open_listening_tiles(task.id)
                self._status('tiles')
            elif action == 'v2_tiles_submit':
                task = self._check_task(request, ('tiles',))
                result = self.session.submit_listening_tiles(task.id, request.get('tiles_id'), request.get('ids'))
                if self.activity is not None and self.tiles_started is not None:
                    # Only explicit completed interactions are counted; a
                    # bounded estimate, not proof of attention at the screen.
                    self.activity.add('screen',min(60.,max(0.,self.clock()-self.tiles_started)))
                    self.tiles_started=None
                self.reply = result['reply']
                self._play([(self.reply,True)],lambda:self._status('ready' if result['correct'] else 'tiles'))
            elif action == 'v2_tiles_exit':
                self._check_task(request, ('tiles',))
                self._status('ready')
            else:
                raise ValueError('Неизвестное действие V2.')
        except AudioError as exc:
            self.error = str(exc)
            print('V2 input interrupted: '+type(exc.__cause__).__name__,flush=True)
            self._status('mic_failed')
