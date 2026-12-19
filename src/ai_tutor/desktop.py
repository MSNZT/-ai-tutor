"""Local JSON-lines transport for the native desktop client; no web server."""
import json
import os
import sys
from contextlib import redirect_stdout
from dataclasses import replace

from .cli import parser, create_tutor
from .config import Config, LANGUAGES, LEVELS
from .memory.storage import Storage
from .memory.vocabulary import PersonalVocabulary
from .memory.vocabulary_desk import VocabularyDesk
from .tutor.initiative import Initiative
from .tutor.daily import DailyLearning
from .tutor.conversation_practice import ConversationPractice
from .tutor.voice_learning import LocalVoiceIO
from .audio.tempo import speech_rate
from .tutor.voice_daily import DailyVoiceLearning
from .tutor.desktop_v2 import V2DesktopSession, course_snapshot
from .tutor.oral_evidence import OralEvidence
from .tutor.session_v2 import TutorSessionV2
from .tutor.lesson_resume_v2 import LessonResume, restore_core
from .inference.supertonic_tts import SUPERTONIC_VOICES, DEFAULT_SUPERTONIC_VOICE

PREFIX = '@AI_TUTOR@'


class DesktopSession:
    def __init__(self, storage, emit, factory=create_tutor, *, initiative=False, daily=False, voice_factory=LocalVoiceIO):
        self.storage = storage
        self.emit = emit
        self.factory = factory
        self.tutor = None
        self.practice = None
        self.initiative_enabled = initiative
        self.daily_enabled = daily
        self.daily = None
        self.voice_factory = voice_factory
        self.voice = None
        self.vocabulary_desk = None
        self.guided_block = None
        self.v2 = None
        self.v2_course = None

    def _guided_state(self):
        t = self.tutor
        if not self.guided_block or not t or t.mode != 'study':
            return None
        block = t.lesson.curriculum.get(self.guided_block)
        current = t.lesson.status()['current']
        if not current or current['id'] != block.id:
            return {'stage': 'finished', 'title': block.title, 'goal': block.goal}
        pending = t.exercises.pending()
        stage = 'exercise' if pending else 'check' if current['phase'] == 'check' else 'explain'
        result = {'stage': stage, 'title': block.title, 'goal': block.goal,
                  'phase': current['phase'], 'block_id': block.id}
        pilot = t.exercises.pedagogy
        if pilot and pilot.supports(block.id):
            status = pilot.status(block.id, current['phase'])
            objectives = status['objectives']
            result['objectives'] = [{'title': item['title'], 'ready': item['ready']} for item in objectives]
            missing = next((item for item in objectives if not item['ready']), None)
            if missing:
                result['objective'] = missing['title']
                if not pending and current['phase'] != 'check':
                    goal = next(g for g in pilot.blocks[block.id] if g['id'] == missing['id'])
                    result['explanation'] = goal['explanation']
        elif not pending and current['phase'] != 'check':
            result['explanation'] = '\n'.join(block.examples)
        return result

    def _end_guided(self):
        self.guided_block = None
        if self.tutor:
            self.tutor.guided_session = False
            self.tutor.course_offer = None

    def close_profile(self):
        if self.v2 and self.v2.active:
            raise ValueError('Сначала завершите занятие V2.')
        self.v2 = self.v2_course = None
        if self.voice and self.voice.active:
            raise ValueError('Сначала завершите голосовое занятие.')
        self._end_guided()
        self.voice = self.daily = self.practice = self.tutor = self.vocabulary_desk = None
        self.storage.conn.review_cache = None

    def profiles(self):
        return [dict(p) for p in self.storage.list_profiles()]

    def _tts_backend(self):
        backend = os.environ.get('AI_TUTOR_TTS_ENGINE','supertonic')
        if backend not in ('supertonic','vox'):
            raise ValueError('AI_TUTOR_TTS_ENGINE must be supertonic or vox')
        return backend

    def _voice_names(self):
        if self._tts_backend() == 'supertonic':
            return list(SUPERTONIC_VOICES)
        return sorted(p.stem for p in Config().voices.glob('*.wav') if p.is_file())

    def state(self):
        if self.vocabulary_desk is not None:
            return {'profiles': self.profiles(), 'offline_vocabulary': self.vocabulary_desk.state(),
                    'vocabulary_return_to_course':self.tutor is not None}
        t = self.tutor
        if t is None:
            return {'profiles': self.profiles(),'available_voices':self._voice_names()}
        if self.v2 and self.v2.active:
            state = {'profile': dict(t.profile), 'mode': 'study', 'v2': self.v2.state(),'available_voices':self._voice_names()}
            if hasattr(t.llm, 'usage_snapshot'):
                state['llm_usage'] = t.llm.usage_snapshot()
            return state
        history = self.storage.load_history(t.conversation_id, limit=40)
        for item in history:
            if item['role'] == 'user':
                item['content'] = item['content'].split('\n', 1)[-1]
        state = {'profile': dict(t.profile), 'mode': t.mode, 'history': history,'available_voices':self._voice_names(),
                 'board': t.board_snapshot(), 'lesson': t.lesson.status() if t.mode == 'study' and t.lesson else None,
                 'paused': t.controls.paused, 'metrics': t.last_metrics}
        if t.mode == 'study' and t.lesson:
            state['course_map'] = t.lesson.map()
            state['guided'] = self._guided_state()
        if hasattr(t.llm, 'usage_snapshot'):
            state['llm_usage'] = t.llm.usage_snapshot()
        if self.voice:
            state['voice']=self.voice.state()
        if self.daily and t.mode=='study':
            state['daily']=self.daily.state(day=self.voice.day if self.voice and self.voice.active and self.voice.day_mode else None)
        if t.conversation_practice:
            state['conversation_practice']=t.conversation_practice.state()
        if t.mode == 'study':
            state['vocabulary'] = PersonalVocabulary(self.storage,t.profile['id']).stats()
        if t.mode == 'study' and self.practice is not None:
            state['practice'] = {k:v for k,v in self.practice.items() if k not in ('entries','targets','exercise_id')}
        if t.mode == 'study' and t.exercises and not t.controls.paused:
            try:
                state['reviews'] = t.exercise_command('reviews')
            except (ValueError, ImportError) as exc:
                state['reviews_error'] = str(exc)
        if self.v2 is not None:
            state['v2'] = self.v2.state()
        if self.v2_course is not None:
            state['v2_course'] = self.v2_course
        return state

    def _handle_v2(self, request):
        t = self.tutor
        if t is None or t.profile['target_language'] != 'en':
            raise ValueError('Голосовой курс V2 пока доступен только для английского.')
        action = request['action']
        if action == 'v2_report':
            if self.v2 and self.v2.active:
                raise ValueError('Сначала заверши занятие.')
            self.v2_course = course_snapshot(OralEvidence(self.storage, t.profile['id'],start_level=t.profile['level']))
        elif action == 'v2_start':
            if (self.v2 and self.v2.active) or (self.voice and self.voice.active):
                raise ValueError('Занятие уже активно.')
            minutes = request.get('minutes')
            if minutes is not None and (type(minutes) is not int or minutes not in (15, 30, 45)):
                raise ValueError('Выбери длительность 15, 30 или 45 минут.')
            checkpoint = request.get('checkpoint', False)
            marathon = request.get('marathon', False)
            if checkpoint is not False and not isinstance(checkpoint, str):
                raise ValueError('Некорректная проверка уровня.')
            if marathon is not False and not isinstance(marathon, str):
                raise ValueError('Некорректный марафон.')
            rate = speech_rate(request.get('speech_rate', 1.))
            auto_accept = request.get('auto_accept',False)
            pronunciation = request.get('pronunciation',True)
            if type(auto_accept) is not bool or type(pronunciation) is not bool:
                raise ValueError('Некорректные настройки голосового режима.')
            backend = self._tts_backend()
            stt_backend=os.environ.get('AI_TUTOR_STT_ENGINE',request.get('stt_backend','whisper'))
            if stt_backend not in ('whisper','parakeet'):
                raise ValueError('Выбери Whisper или Parakeet.')
            voice_name = request.get('voice_name') or (DEFAULT_SUPERTONIC_VOICE if backend=='supertonic' else t.profile['voice'])
            if not isinstance(voice_name,str) or voice_name not in self._voice_names():
                raise ValueError('Выбранный голос недоступен.')
            evidence = OralEvidence(self.storage, t.profile['id'],start_level=t.profile['level'])
            self._end_guided()
            t.llm.reset()
            learner_name = request.get('learner_name','')
            if not isinstance(learner_name,str) or len(learner_name)>60 or any(ord(ch)<32 for ch in learner_name):
                raise ValueError('Некорректное имя ученика.')
            returning = evidence.conn.execute('select exists(select 1 from v2_oral_sessions where profile_id=? and mode=?)',(t.profile['id'],'core')).fetchone()[0]
            resume_store=LessonResume(evidence) if minutes is None and not checkpoint and not marathon else None
            saved=resume_store.load_for_start_level() if resume_store is not None else None
            session = TutorSessionV2(evidence, t.llm, max_turns=None if minutes is None else 24*(minutes//15),
                resume_session_id=saved[0] if saved else None,
                vocabulary=PersonalVocabulary(self.storage, t.profile['id']),
                checkpoint=checkpoint, marathon=marathon,
                marathon_mode=request.get('marathon_mode', 'speaking_marathon'))
            if resume_store is not None:
                session.enable_vocabulary_review()
            interrupted=restore_core(session,saved[1]) if saved else False
            self.v2 = None
            self.v2_course = None
            self.emit({'event':'v2_status','data':{'active':True,'phase':'loading'}})
            try:
                # The V1 adapter may have cached audio models from an earlier
                # legacy session; never keep two live audio stacks.
                self.voice.io = None
                if backend=='supertonic':
                    pause_ms = int(os.environ.get('AI_TUTOR_TTS_SWITCH_PAUSE_MS','140'))
                    if not 0 <= pause_ms <= 500:
                        raise ValueError('Language switch pause must be 0..500 ms.')
                    config = replace(self.voice.config,tts_backend=backend,tts_voice=voice_name,tts_switch_pause=pause_ms/1000)
                else:
                    steps = int(os.environ.get('AI_TUTOR_TTS_STEPS','10'))
                    if not 5 <= steps <= 20:
                        raise ValueError('TTS steps must be between 5 and 20.')
                    tts_model = os.environ.get('AI_TUTOR_TTS_MODEL',self.voice.config.tts_model)
                    if tts_model not in ('mlx-community/VoxCPM2-4bit','mlx-community/VoxCPM2-8bit','mlx-community/VoxCPM2-bf16'):
                        raise ValueError('Unsupported VoxCPM2 variant.')
                    config = replace(self.voice.config,steps=steps,tts_model=tts_model,tts_backend=backend,tts_switch_pause=.32)
                config=replace(config,stt_backend=stt_backend)
                io = self.voice_factory(t,config)
                if hasattr(io,'reset_devices'):
                    try:
                        io.reset_devices()
                    except Exception as exc:
                        # Keep a recoverable session even when the device is absent.
                        print('V2 audio refresh: '+type(exc).__name__,flush=True)
                if hasattr(io, 'set_voice'):
                    io.set_voice(voice_name)
                if hasattr(io, 'set_speed'):
                    io.set_speed(rate)
                self.v2 = V2DesktopSession(session, io, self.emit, minutes=minutes,auto_accept=auto_accept,pronunciation=pronunciation,
                    learner_name=learner_name,teacher_name=('Даниэль' if voice_name=='M1' else '' if backend=='supertonic' else voice_name.capitalize()),returning=bool(returning),natural=True,resume_store=resume_store)
                if saved:
                    self.v2.restore(saved[1],interrupted)
                else:
                    self.v2.start()
            except Exception:
                # A failed audio/model load must not erase a saved lesson.
                if saved:
                    if self.v2 and self.v2.active:
                        self.v2.suspend()
                else:
                    if self.v2 and self.v2.active:
                        self.v2.finish('startup_error')
                    else:
                        session.finish()
                raise
        elif self.v2 is None:
            raise ValueError('Сначала начни занятие V2.')
        else:
            self.v2.handle(request)
        return self.state()

    def _initiative(self):
        if self.initiative_enabled and self.tutor and not self.guided_block:
            if not self.daily or not self.daily.tick():
                Initiative(self.tutor,self.emit).offer()

    def _next_practice(self):
        p=self.practice
        if p['completed'] == p['total']:
            p['status']='finished';p['exercise_id']=None
            return
        try:
            result=self.tutor.exercises.create_vocabulary_choice(p['entries'],target=p['targets'][p['completed']])
        except Exception:
            # The previous answer is already saved. Do not retry or pretend the next task exists.
            p['status']='interrupted';p['exercise_id']=None
            raise
        p['exercise_id']=result['id']
        self.tutor._board_emit('exercise',result)

    def handle(self, request):
        if not isinstance(request, dict):
            raise ValueError('Invalid request')
        action = request.get('action')
        if isinstance(action, str) and action.startswith('v2_'):
            return self._handle_v2(request)
        if self.v2 and self.v2.active and action != 'state':
            raise ValueError('Сначала заверши занятие V2.')
        rate = speech_rate(request['speech_rate']) if 'speech_rate' in request and (action == 'open' or isinstance(action,str) and action.startswith('voice_')) else None
        if action == 'profiles':
            return {'profiles': self.profiles()}
        if action == 'close_profile':
            self.close_profile()
            return self.state()
        if action == 'delete_profile':
            if self.tutor is not None or self.vocabulary_desk is not None:
                raise ValueError('Сначала выйдите из профиля.')
            pid = request.get('profile_id')
            if type(pid) is not int or request.get('confirmed') is not True:
                raise ValueError('Подтвердите удаление профиля.')
            with self.storage.conn:
                self.storage.conn.execute('delete from profiles where id=?', (pid,))
            self.storage.conn.review_cache = None
            return self.state()
        if action == 'open_vocabulary':
            if self.vocabulary_desk is not None:
                raise ValueError('Сначала выйдите из словаря.')
            pid = self.tutor.profile['id'] if self.tutor else request.get('profile_id')
            if type(pid) is not int:
                raise ValueError('Выберите профиль.')
            if self.voice and self.voice.active:
                raise ValueError('Сначала завершите голосовое занятие.')
            desk = VocabularyDesk(self.storage, pid)
            self.vocabulary_desk = desk
            return self.state()
        if self.vocabulary_desk is not None:
            desk = self.vocabulary_desk
            if action == 'vocabulary_start': desk.start()
            elif action == 'vocabulary_reveal': desk.reveal(request.get('card_id'))
            elif action == 'vocabulary_rate': desk.rate(request.get('card_id'), request.get('remembered'))
            elif action == 'vocabulary_quick_rate': desk.quick_rate(request.get('card_id'))
            elif action == 'vocabulary_close':
                desk.stop()
                self.vocabulary_desk=None
            elif action == 'vocabulary_stop': desk.stop()
            elif action == 'vocabulary_export':
                self.emit({'event': 'vocabulary_export', 'text': desk.export_anki()})
            elif action != 'state': raise ValueError('Неизвестное действие словаря.')
            return self.state()
        if action == 'open':
            if self.tutor is not None:
                raise ValueError('Сначала выйдите из текущего профиля.')
            name = request.get('name', '')
            if not isinstance(name, str) or not name.strip():
                raise ValueError('Укажи название профиля')
            name = name.strip()
            existing = next((p for p in self.storage.list_profiles() if p['name'] == name), None)
            language, level = request.get('language', 'en'), request.get('level', 'A0')
            if not existing and (language not in LANGUAGES or level not in LEVELS):
                raise ValueError('Invalid language or level')
            chosen_provider = request.get('provider')
            key = request.get('api_key')
            if chosen_provider is not None and chosen_provider not in ('local', 'deepseek'):
                raise ValueError('Неизвестная модель.')
            if key is not None and (not isinstance(key, str) or len(key) > 512 or '\x00' in key):
                raise ValueError('Некорректный API-ключ.')
            if chosen_provider == 'deepseek' and not (key or '').strip():
                raise ValueError('Добавьте API-ключ DeepSeek в настройках.')
            profile = existing if existing is not None else self.storage.get_or_create_profile(name, language, level)
            argv = ['chat', '--profile', name, '--board', '--text-only', '--model', os.environ.get('AI_TUTOR_MODEL', Config().model)]
            if chosen_provider is not None:
                argv += ['--provider', chosen_provider]
                if chosen_provider == 'deepseek':
                    argv += ['--deepseek-model', 'deepseek-flash']
                else:
                    argv += ['--model', 'gemma-12b-q4']
            if os.environ.get('AI_TUTOR_BOARD_DEBUG') == '1':
                argv.append('--board-debug')
            args = parser().parse_args(argv)
            config = replace(Config(), model=args.model, provider=args.provider,
                             deepseek_model=args.deepseek_model, deepseek_api_key=key if chosen_provider == 'deepseek' else None,
                             deepseek_budget_usd=args.deepseek_budget_usd, max_tokens=768,
                             prefix_cache_tokens=max(0, int(os.environ.get("AI_TUTOR_PREFIX_CACHE_TOKENS", "2048"))))
            self.tutor = self.factory(args, self.storage, profile, config)
            if self.tutor.exercises is not None:
                self.tutor.exercises.require_localized_instructions = True
                self.tutor.exercises.review_generated_choices = True
            if (self.initiative_enabled and self.tutor.orchestrator and self.tutor.exercises
                    and self.tutor.exercises.acquisition and profile['target_language']=='en'):
                self.tutor.conversation_practice=ConversationPractice(self.tutor)
            if self.daily_enabled and self.initiative_enabled and self.tutor.conversation_practice:
                self.daily=DailyLearning(self.tutor,self.emit)
            self.tutor.confirm_course_exercise = True
            self.tutor.refresh_prompt()
            self.tutor.board_sink = lambda event: self.emit({'event': 'board', 'data': event})
            self.voice = DailyVoiceLearning(self.tutor,self.emit,self.voice_factory,config,self.daily)
            if rate is not None:self.voice.set_speed(rate)
            if request.get('voice') is True:
                self.emit({'event':'profile_opened','data':self.state()})
                self.voice.start(confirm=request.get('confirm',True),daily=request.get('daily_voice') is True)
            elif request.get('defer_initiative') is not True:
                self._initiative()
            return self.state()
        t = self.tutor
        if t is None:
            raise ValueError('Сначала открой профиль')
        if action == 'state':
            return self.state()
        if isinstance(action,str) and action.startswith('voice_'):
            v=self.voice
            if rate is not None:v.set_speed(rate)
            if action=='voice_start':
                self._end_guided()
                v.start(confirm=request.get('confirm',True),daily=request.get('daily_voice') is True)
            elif action=='voice_stop':v.stop()
            elif action=='voice_listen':v.listen()
            elif action=='voice_discard':v.discard()
            elif action=='voice_submit':v.submit(request.get('text'),automatic=request.get('automatic') is True)
            elif action=='voice_answer':v.submit_visual(request.get('exercise_id'), request.get('value'))
            elif action=='voice_repeat':v._repeat(v._pending(),task=True)
            elif action=='voice_ask':v.submit(request.get('text'),question=True)
            elif action=='voice_hint':v.hint()
            elif action=='voice_skip_echo':v.skip_echo()
            elif action=='voice_skip_reviews':v.skip_reviews()
            else:raise ValueError('Unknown voice action')
            return self.state()
        if self.voice and self.voice.active:
            raise ValueError('Сначала останови голосовой урок.')
        if (t.conversation_practice and t.conversation_practice.active() and
                action in ('exercise','review','practice_words','accept_course_offer')):
            raise ValueError('Сначала закончи диалог или напиши, что хочешь вернуться к уроку.')
        if action == 'start_study':
            if t.controls.paused:
                raise ValueError('Сначала возобнови занятие.')
            if t.mode != 'study':
                t.switch_mode('study')
            if t.conversation_practice and t.conversation_practice.active():
                raise ValueError('Сначала заверши текущий диалог.')
            current = t.lesson.status()['current']
            self.guided_block = current['id'] if current else None
            t.guided_session = bool(self.guided_block)
            t._board_reset()
        elif action == 'guided_next':
            stage = self._guided_state()
            if not stage or stage['stage'] not in ('explain', 'check') or t.controls.paused:
                raise ValueError('Нет доступного следующего шага.')
            t.exercise_command('create')
        elif action == 'guided_end':
            self._end_guided()
        elif action == 'guided_explain':
            stage = self._guided_state()
            if not stage or stage['stage'] not in ('explain', 'check') or t.controls.paused:
                raise ValueError('Нет активного объяснения.')
            t.respond('Объясни текущую цель урока проще на одном новом примере. Не начинай задание.',
                      allow_pending=True, text_sink=lambda chunk: self.emit({'event':'text','text':chunk}))
        elif action == 'chat':
            text = request.get('text', '')
            if not isinstance(text, str) or not text.strip():
                raise ValueError('Пустое сообщение')
            was_dialogue=bool(t.conversation_practice and t.conversation_practice.active())
            t.respond(text, allow_pending=True, scope=request.get('scope', 'chat'),
                      text_sink=lambda chunk: self.emit({'event':'text','text':chunk}))
            if self.daily and was_dialogue and not t.conversation_practice.active():
                self._initiative()
        elif action in ('answer', 'hint', 'cancel'):
            value = request.get('value', '')
            if not isinstance(value, str):
                raise ValueError('Invalid answer')
            result = t.submit_board_action(request.get('conversation_id'), request.get('exercise_id'), action, value)
            self.emit({'event':'result','action':action,'data':result})
            p=self.practice
            if p and p['status']=='active' and p['exercise_id']==request.get('exercise_id') and action in ('answer','cancel'):
                p['completed']+=1
                bucket='skipped' if action=='cancel' else 'correct' if result.get('result')=='correct' else 'incorrect' if result.get('result')=='incorrect' else 'other'
                p[bucket]+=1
                self._next_practice()
            if (action=='answer' and result.get('lesson_transition')) or (self.daily and action in ('answer','cancel')):
                self._initiative()
        elif action in ('accept_course_offer', 'dismiss_course_offer'):
            offer = t.course_offer
            if (not offer or t.mode != 'study' or t.controls.paused
                    or request.get('conversation_id') != offer['conversation_id']
                    or request.get('turn_index') != offer['turn_index']
                    or not t.lesson.current() or t.lesson.current().id != offer['block_id']):
                raise ValueError('Это предложение больше не актуально')
            if action == 'accept_course_offer':
                if t.exercises.pending():
                    raise ValueError('Сначала ответь на текущее задание или пропусти его')
                t.exercise_command('create', '' if offer['kind']=='auto' else offer['kind'])
            else:
                t.course_offer = None
        elif action in ('exercise', 'review'):
            if action == 'exercise' and t.exercises.pending():
                raise ValueError('Сначала ответь на текущее задание или пропусти его')
            t.course_offer = None
            t.exercise_command('create' if action == 'exercise' else 'review')
            if self.practice and self.practice['status']!='active':
                self.practice=None
        elif action == 'practice_words':
            if t.mode != 'study' or t.controls.paused or t.exercises is None:
                raise ValueError('Тренировка доступна в режиме обучения')
            card = t.board.cards.get(request.get('card_id'))
            if not card or card['type'] != 'show_vocabulary':
                raise ValueError('Эта карточка больше недоступна')
            if t.exercises.pending():
                raise ValueError('Сначала ответь на текущее задание или пропусти его')
            t.course_offer = None
            entries=card['payload']['entries']
            targets=t.exercises.vocabulary_practice_plan(entries)
            self.practice={'status':'active','card_id':request.get('card_id'),'entries':entries,'targets':targets,'exercise_id':None,
                'total':len(targets),'completed':0,'correct':0,'incorrect':0,'skipped':0,'other':0,
                'excluded':len(entries)-len(targets)}
            self._next_practice()
        elif action == 'stop_practice':
            p=self.practice
            if t.mode!='study' or not p or p['status']!='active':
                raise ValueError('Нет активной тренировки')
            if p['exercise_id'] != request.get('exercise_id'):
                raise ValueError('Stale practice exercise')
            t.submit_board_action(request.get('conversation_id'),request.get('exercise_id'),'cancel')
            p['status']='stopped';p['exercise_id']=None
        elif action == 'mode':
            self._end_guided()
            previous=t.mode
            t.switch_mode(request.get('mode'))
            if previous!=t.mode:self._initiative()
        elif action == 'new':
            self._end_guided()
            t.new()
            self._initiative()
        elif action == 'clear_board':
            t._board_reset()
        elif action == 'pause':
            t.controls.pause()
        elif action == 'resume':
            t.controls.resume()
            self._initiative()
        else:
            raise ValueError('Unknown desktop action')
        return self.state()


def main():
    import signal
    from .audio import interruption
    signal.signal(signal.SIGUSR1,interruption.request)
    os.environ.setdefault('HF_HUB_OFFLINE', '1')
    os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
    os.environ.setdefault('AI_TUTOR_GUIDED', '1')
    protocol = sys.stdout
    def emit(message):
        protocol.write(PREFIX + json.dumps(message, ensure_ascii=False) + '\n')
        protocol.flush()
    # Model logging is separate from the machine-readable channel.
    with redirect_stdout(sys.stderr):
        storage = Storage(Config().db)
        try:
            session = DesktopSession(storage, emit, initiative=os.environ.get('AI_TUTOR_INITIATIVE','1')=='1',
                                     daily=os.environ.get('AI_TUTOR_DAILY','1')=='1')
            emit({'event':'ready','data':session.state()})
            for line in sys.stdin:
                try:
                    request = json.loads(line)
                    action=request.get('action') if isinstance(request,dict) else None
                    if isinstance(action,str) and action.startswith('v2_') and action not in ('v2_pause','v2_stop'):
                        interruption.begin()
                    try:
                        result = session.handle(request)
                    finally:
                        interruption.end()
                    emit({'event':'state','data':result})
                except Exception as exc:
                    emit({'event':'error','message':str(exc) or type(exc).__name__})
                    # Snapshot after failure: the client never guesses the state.
                    try:
                        emit({'event':'state','data':session.state()})
                    except Exception:
                        pass
        finally:
            try:
                if 'session' in locals() and session.v2 and session.v2.active:
                    if session.v2.resume_store is not None:
                        session.v2.suspend()
                    else:
                        session.v2.finish('worker_exit')
            finally:
                storage.close()


if __name__ == '__main__':
    main()
