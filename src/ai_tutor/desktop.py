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
from .tutor.initiative import Initiative
from .tutor.daily import DailyLearning
from .tutor.conversation_practice import ConversationPractice
from .tutor.voice_learning import LocalVoiceIO
from .audio.tempo import speech_rate
from .tutor.voice_daily import DailyVoiceLearning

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

    def profiles(self):
        return [dict(p) for p in self.storage.list_profiles()]

    def state(self):
        t = self.tutor
        if t is None:
            return {'profiles': self.profiles()}
        history = self.storage.load_history(t.conversation_id, limit=40)
        for item in history:
            if item['role'] == 'user':
                item['content'] = item['content'].split('\n', 1)[-1]
        state = {'profile': dict(t.profile), 'mode': t.mode, 'history': history,
                 'board': t.board_snapshot(), 'lesson': t.lesson.status() if t.mode == 'study' and t.lesson else None,
                 'paused': t.controls.paused, 'metrics': t.last_metrics}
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
        return state

    def _initiative(self):
        if self.initiative_enabled and self.tutor:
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
        rate = speech_rate(request['speech_rate']) if 'speech_rate' in request and (action == 'open' or isinstance(action,str) and action.startswith('voice_')) else None
        if action == 'profiles':
            return {'profiles': self.profiles()}
        if action == 'open':
            if self.tutor is not None:
                raise ValueError('Close the current window to switch profiles')
            name = request.get('name', '')
            if not isinstance(name, str) or not name.strip():
                raise ValueError('Укажи название профиля')
            name = name.strip()
            existing = next((p for p in self.storage.list_profiles() if p['name'] == name), None)
            language, level = request.get('language', 'en'), request.get('level', 'A0')
            if not existing and (language not in LANGUAGES or level not in LEVELS):
                raise ValueError('Invalid language or level')
            profile = existing if existing is not None else self.storage.get_or_create_profile(name, language, level)
            argv = ['chat', '--profile', name, '--board', '--text-only', '--model', os.environ.get('AI_TUTOR_MODEL', Config().model)]
            if os.environ.get('AI_TUTOR_BOARD_DEBUG') == '1':
                argv.append('--board-debug')
            args = parser().parse_args(argv)
            config = replace(Config(), model=args.model, provider=args.provider,
                             deepseek_model=args.deepseek_model, deepseek_budget_usd=args.deepseek_budget_usd, max_tokens=768,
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
            else:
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
            if action=='voice_start':v.start(confirm=request.get('confirm',True),daily=request.get('daily_voice') is True)
            elif action=='voice_stop':v.stop()
            elif action=='voice_listen':v.listen()
            elif action=='voice_discard':v.discard()
            elif action=='voice_submit':v.submit(request.get('text'),automatic=request.get('automatic') is True)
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
        if action == 'chat':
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
            previous=t.mode
            t.switch_mode(request.get('mode'))
            if previous!=t.mode:self._initiative()
        elif action == 'new':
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
                    result = session.handle(request)
                    emit({'event':'state','data':result})
                except Exception as exc:
                    emit({'event':'error','message':str(exc) or type(exc).__name__})
                    # Snapshot after failure: the client never guesses the state.
                    try:
                        emit({'event':'state','data':session.state()})
                    except Exception:
                        pass
        finally:
            storage.close()


if __name__ == '__main__':
    main()
