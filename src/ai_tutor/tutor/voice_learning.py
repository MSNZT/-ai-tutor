"""Opt-in A0 voice lesson using the existing authored exercise/SQLite engine.

One thread owns model inference and database actions. Playback finishes before
recording. Recognition is evidence of answer content; optional phone analysis
is independent and restricted to authored imitation prompts.
"""
import json
import re
from contextlib import closing
from collections import OrderedDict
from time import perf_counter
from .exercise import review_norm
from .context import exercise_reference
from .board import StreamParser
from .voice_intent import route_voice
from .dynamic_teaching import DynamicTeaching
from ..audio.tempo import stretch, speech_rate
from ..audio.processing import SpeechBuffer, speech_language, prepare_text
from ..audio.speech_plan import speech_parts


class LocalVoiceIO:
    def __init__(self, tutor, config, *, enable_pronunciation=True):
        import mlx.core as mx
        mx.set_cache_limit(config.cache_bytes)
        from ..audio.recorder import Microphone
        from ..inference.stt import SpeechToText
        from ..inference.tts import TextToSpeech
        from ..audio.player import AudioPlayer
        self.mic = Microphone(model_path=config.vad)
        self.stt_backend=config.stt_backend
        if self.stt_backend=='parakeet':
            from ..inference.parakeet_stt import ParakeetSTT
            self.stt=ParakeetSTT()
        elif self.stt_backend=='whisper':
            self.stt=SpeechToText()
        else:
            raise ValueError('Unknown STT backend')
        if config.tts_backend == 'supertonic':
            from ..inference.supertonic_tts import SupertonicTTS, DEFAULT_SUPERTONIC_VOICE
            self.tts = SupertonicTTS(config.tts_voice or DEFAULT_SUPERTONIC_VOICE)
        else:
            self.tts = TextToSpeech(config, voice=tutor.profile['voice'], warmup=False)
        self.switch_pause = config.tts_switch_pause
        self.player_factory = AudioPlayer
        self.last_stt_s = None
        self.last_audio_duration_s = None
        self.last_speech_s = 0.
        self.speed = 1.0
        self.last_auto_acceptable = False
        self.verify_transcript = False
        self._secondary_stt = None
        self.last_voice_metrics = {}
        self._audio_cache = OrderedDict()
        self._blocked_player = None
        self._last_audio = None
        self._last_text = ''
        self.pronunciation = None
        if enable_pronunciation:
            from ..inference.pronunciation import Pronunciation, model_path
            self.pronunciation = Pronunciation(model_path(config.db))
        self._pronunciation_sample = None
        self._recording = None

    def prepare_pronunciation(self, sample):
        self.clear_recording()
        if self.pronunciation is None:return
        if sample and self.pronunciation.available(sample):
            self._pronunciation_sample = sample
        else:
            self.pronunciation.release()

    def clear_recording(self):
        self._recording = None
        self._pronunciation_sample = None

    def analyze_pronunciation(self, sample):
        audio = self._recording if sample == self._pronunciation_sample else None
        self.clear_recording()
        if audio is None or self.pronunciation is None:return None
        return self.pronunciation.assess(sample,audio)

    def release_pronunciation(self):
        self.clear_recording()
        self._last_audio = None
        self._last_text = ''
        if self.pronunciation is not None:self.pronunciation.release()

    def set_voice(self, voice):
        if self.tts.voice != voice:
            self.tts.set_voice(voice)
            self._audio_cache.clear()

    def pronunciation_feedback(self, sample=None):
        """Use actual recorded audio, never infer pronunciation from text alone.
        A known prompted sample is stronger than a recognized free-speech word.
        """
        audio, text = self._last_audio, self._last_text
        self._last_audio = None
        self._last_text = ''
        target = sample or text
        if self.pronunciation is None or audio is None or not target:
            return None
        try:
            if sample:
                return self.pronunciation.assess(target,audio) if self.pronunciation.available(target) else None
            if re.search(r'[А-Яа-яЁё]',target) or not re.search(r'[A-Za-z]',target):
                return None
            return self.pronunciation.assess_transcript(target,audio)
        finally:
            self.pronunciation.release()

    def record_pronunciation(self, sample):
        if self.pronunciation is None or not self.pronunciation.available(sample):
            return None
        audio = self.mic.record(wait_seconds=8)
        if audio is None or not len(audio):
            return None
        try:
            return self.pronunciation.assess(sample,audio)
        finally:
            self.pronunciation.release()

    def reset_devices(self):
        from ..audio.device_refresh import refresh_devices
        refresh_devices()
        self._blocked_player=None

    def set_speed(self, value):
        new=speech_rate(value)
        if new!=self.speed and hasattr(self.tts,'set_speed'):
            self.tts.set_speed(new)
            self._audio_cache.clear()
        self.speed=new

    def memory(self):
        import mlx.core as mx
        import resource
        import sys
        rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {'mlx_active_bytes':mx.get_active_memory(), 'mlx_peak_bytes':mx.get_peak_memory(),
                'mlx_cache_bytes':getattr(mx,'get_cache_memory',lambda:None)(),
                'process_peak_rss_bytes':rss if sys.platform=='darwin' else rss*1024}

    def speak(self, text):
        return self.speak_many([text])

    def speak_many(self, texts):
        # One output stream for a full turn, including scene and audio.
        # Generate the next chunk while the previous one is playing.
        import numpy as np
        from ..audio.interruption import check
        check()
        if self._blocked_player is not None:
            if self._blocked_player.worker and self._blocked_player.worker.is_alive():
                self.last_voice_metrics = {'error_phase':'device_close','error_types':['AudioWorkerStillRunning']}
                raise RuntimeError('Previous audio output worker is still running')
            self._blocked_player = None
        player = self.player_factory()
        started = perf_counter()
        stage = 'segmentation'
        chunks_count = 0
        first_generated = None
        cache_hits = 0
        removed_edge_ms = 0.
        speech_audio_s = 0.
        try:
            for text in texts:
                check()
                planned = speech_parts(prepare_text(text), 'en', switch_pause=getattr(self,'switch_pause',.32),
                                       vocative_pause=.16 if hasattr(self.tts,'set_speed') else 0.)
                for part_index, part in enumerate(planned):
                    # Insert silence in PCM, not as punctuation which the
                    # synthesizer may pronounce or ignore.
                    if player.frames:
                        player.push(np.zeros(round(player.rate*(part.pause_before if part_index else .22)),dtype=np.float32),player.rate)
                    buffer = SpeechBuffer(first=35, subsequent=120, maximum=320)
                    chunks = buffer.feed(part.text) + buffer.flush()
                    for chunk in chunks:
                        check()
                        # Formatting-only material cannot produce speech.
                        if not any(ch.isalnum() for ch in chunk):
                            continue
                        chunks_count += 1
                        stage = 'synthesis'
                        key = (self.tts.voice, part.language, chunk)
                        cached = self._audio_cache.get(key)
                        if cached is not None:
                            cache_hits += 1
                            self._audio_cache.move_to_end(key)
                            frames = iter(cached)
                        else:
                            frames = self.tts.stream(chunk,language=part.language,debug=False)
                        saved = []
                        try:
                            for audio, rate in frames:
                                check()
                                if first_generated is None:
                                    first_generated = perf_counter()-started
                                stage = 'audio_queue'
                                pcm=audio if hasattr(self.tts,'set_speed') else stretch(audio,rate,self.speed)
                                player.push(pcm,rate)
                                speech_audio_s += len(pcm)/rate
                                saved.append((audio,rate))
                                stage = 'synthesis'
                        finally:
                            if hasattr(frames,'close'):
                                frames.close()
                        if not saved:
                            raise RuntimeError('TTS returned no frames for a speech chunk')
                        if cached is None:
                            trim = getattr(self.tts,'last_trim',{})
                            removed_edge_ms += trim.get('removed_leading_ms',0.) + trim.get('removed_trailing_ms',0.)
                        if cached is None and len(chunk)<=65 and sum(a.nbytes for a,_ in saved)<=2*1024**2:
                            self._audio_cache[key] = tuple(saved)
                            while sum(a.nbytes for frames in self._audio_cache.values() for a,_ in frames)>8*1024**2:
                                self._audio_cache.popitem(last=False)
            if player.frames:
                # A short silence lets the final PCM reach the device without
                # cutting a final consonant. This cannot repair TTS omissions.
                stage = 'drain'
                player.push(np.zeros(round(player.rate*.12),dtype=np.float32),player.rate)
                player.finish()
            elif chunks_count:
                raise RuntimeError('TTS returned no audio')
            self.last_voice_metrics = {
                'first_audio_s': round(player.first_write_at-started,3) if player.first_write_at is not None else None,
                'first_generated_s': round(first_generated,3) if first_generated is not None else None,
                'total_s': round(perf_counter()-started,3),'chunks':chunks_count,
                'underflows':player.underflows,'cache_hits':cache_hits,
                'removed_edge_ms_fresh':round(removed_edge_ms,1),
                'speech_audio_s':round(speech_audio_s,4)}
            print('Voice output: '+json.dumps(self.last_voice_metrics),flush=True)
        except Exception as exc:
            chain = []
            cause = exc
            while cause is not None and len(chain)<4:
                chain.append(type(cause).__name__)
                cause = cause.__cause__
            self.last_voice_metrics = {'error_phase':stage,'error_types':chain,
                                       'chunks':chunks_count,'elapsed_s':round(perf_counter()-started,3)}
            print('Voice output error: '+json.dumps(self.last_voice_metrics),flush=True)
            raise
        finally:
            player.close()
            if player.worker and player.worker.is_alive():
                self._blocked_player = player

    def listen(self):
        self.last_stt_s = None; self.last_audio_duration_s = None
        self.last_speech_s = 0.
        self.last_auto_acceptable = False
        self._last_audio = None
        self._last_text = ''
        audio = self.mic.record(wait_seconds=8)
        if audio is None or not len(audio):
            return None
        self.last_audio_duration_s=len(audio)/16000
        self.last_speech_s=min(self.last_audio_duration_s,getattr(self.mic,'last_speech_s',0.))
        from ..inference.transcript_quality import valid_transcript,agree
        start=perf_counter(); result = self.stt.recognize(audio, 'en')
        if result and not valid_transcript(result.text):
            result=None
        from ..audio.interruption import interrupted
        if self.stt_backend=='parakeet' and not interrupted() and (not result or self.verify_transcript):
            from ..inference.stt import SpeechToText
            if self._secondary_stt is None:
                self._secondary_stt=SpeechToText()
            try:
                second=self._secondary_stt.recognize(audio,'en')
            except Exception:
                second=None
            if second and valid_transcript(second.text):
                if result is None:
                    result=second
                    result.auto_acceptable=False
                elif self.verify_transcript:
                    result.auto_acceptable=bool(second.auto_acceptable and agree(result.text,second.text))
        self.last_stt_s=round(perf_counter()-start,3)
        if result:
            self.last_auto_acceptable = bool(getattr(result,'auto_acceptable',False))
            if len(audio)<=16000*20:
                self._last_audio, self._last_text = audio, result.text
                if self._pronunciation_sample:
                    self._recording=audio
        return result.text if result else None


_NUMBERS = {w: str(i) for i, words in enumerate((('один','первый','первая','one','first'),
    ('два','второй','вторая','two','second'), ('три','третий','третья','three','third'),
    ('четыре','четвёртый','четвертый','four','fourth'), ('пять','пятый','пятая','five','fifth'),
    ('шесть','шестой','шестая','six','sixth')),1) for w in words}


def spoken_choice(text, options):
    """Accept only an unambiguous option/index, never guess from noisy speech."""
    value = review_norm(text).strip()
    stripped = re.sub(r'^(?:вариант|номер|option|number)\s+', '', value)
    candidate = _NUMBERS.get(stripped, stripped)
    matches = [i for i, opt in enumerate(options, 1) if review_norm(opt) == value]
    if re.fullmatch(r'[1-6]',candidate) and int(candidate) <= len(options):
        # The spoken instruction asks for a number. If it also names a different
        # option verbatim, request clarification instead of silently grading.
        if matches and matches != [int(candidate)]:
            return None
        return str(int(candidate))
    return str(matches[0]) if len(matches) == 1 else None


# Authored short spoken examples for the first two lessons. They are practice,
# not additional graded exercises or phonetic evaluation.
ECHOES = {'en.greetings': {'greet':'Hello!', 'farewell':'Bye!', 'thanks':'Thank you!',
                           'repeat':'Could you say that again, please?'},
          'en.introductions': {'name':"I'm Alex.", 'ask_name':"What's your name?"}}


class VoiceLearning:
    def __init__(self, tutor, emit, io_factory, config):
        self.t, self.emit, self.io_factory, self.config = tutor, emit, io_factory, config
        self.io = None
        self.active = False
        self.phase = 'off'
        self.draft = None
        self.block = None
        self.confirm = True
        self.last_answer = None
        self.metrics = {}
        self.exercise_id = None
        self.stage = "exercise"
        self.sample = None
        self.echo_key = None
        self.last_goal = None
        self.last_phase = None
        self.last_spoken = ""
        self._route = None
        self._route_key = None
        self.speed = 1.0
        self.teaching = DynamicTeaching(tutor)

    def set_speed(self, value):
        self.speed = speech_rate(value)
        if self.io is not None and hasattr(self.io, "set_speed"):
            self.io.set_speed(self.speed)

    def state(self):
        return {'active': self.active, 'phase': self.phase, 'draft': self.draft,
                'confirm': self.confirm, 'speed':self.speed, 'block_id': self.block, 'exercise_id': self.exercise_id, 'stage':self.stage, 'sample':self.sample,
                'last_answer': self.last_answer, 'metrics': self.metrics, 'auto_send': self.can_auto_send(),
                'intent': self._route.action if self._route else None,
                'intent_method': self._route.method if self._route else None}

    def _status(self, value):
        self.phase = value
        self.emit({'event':'voice_status','phase':value,'data':self.state()})

    def _message(self, text, key=None, *, speak=True, answer=None, answer_source='speech'):
        t = self.t
        turn = None
        if answer is not None:
            # The actual answer is already stored in exercises. Keep it out of
            # personal-fact extraction, like other assistant-only events.
            turn = t.storage.save_voice_exchange(t.conversation_id, key, answer, text, answer_source)
        elif key:
            turn = t.storage.save_initiative(t.conversation_id, key, text)
        # Repeat on resume even if the corresponding history message exists.
        if turn is not None:
            self.emit({'event':'text','text':text+'\n\n'})
        if not speak:
            return
        self._status('speaking')
        start = perf_counter()
        try:
            self.io.speak(text)
            self.last_spoken = text
            if turn is not None: t.storage.audio_status(turn, 'complete')
        except Exception:
            if turn is not None: t.storage.audio_status(turn, 'failed')
            self.stop('error')
            raise
        finally:
            self.metrics['speech_s'] = round(perf_counter()-start,3)
            self.metrics['speech_rate'] = self.speed
            self._report_metrics()

    def _report_metrics(self):
        memory=getattr(self.io,'memory',None)
        if memory:
            try:self.metrics.update(memory())
            except Exception as exc:print('Voice memory diagnostics unavailable: '+type(exc).__name__,flush=True)
            print('Voice metrics: '+json.dumps(self.metrics,ensure_ascii=False),flush=True)

    def _current(self):
        return self.t.lesson.status()['current'] if self.t.lesson else None

    def _eligible(self):
        t = self.t; cur = self._current()
        return bool(t.mode=='study' and not t.controls.paused and not t.controls.draft and
                    t.profile['target_language']=='en' and cur and cur['level']=='A0' and
                    t.exercises and t.exercises.pedagogy and t.exercises.pedagogy.supports(cur['id']) and
                    not (t.conversation_practice and t.conversation_practice.active()))

    def _check_pending(self, pending):
        if pending and (pending['block_id']!=self.block or pending['kind'] not in ('choice','free_response') or pending.get('practice_only')):
            raise ValueError('Заверши открытое задание в текстовом режиме перед голосовым уроком.')
        if pending:
            raw=json.loads(self.t.exercises._row(pending['id'])['payload'])
            if not raw.get('pedagogy'): raise ValueError('Это задание пока не поддерживает голосовой режим.')

    def start(self, confirm=True):
        if self.active: raise ValueError('Голосовой урок уже активен.')
        if type(confirm) is not bool: raise ValueError('Invalid confirmation mode')
        if not self._eligible(): raise ValueError('Пилот голосового обучения доступен для текущего текстового урока английского A0.')
        self.block = self._current()['id']
        self._check_pending(self.t.exercises.pending())
        self.confirm = confirm; self.draft = None; self.last_answer = None; self.metrics={}
        self.teaching.reset()
        self.last_goal = None; self.last_phase = None; self.last_spoken = ""
        self._clear_route()
        self.active = True
        try:
            self._status('loading')
            # Text chat checkpoint is unrelated to the voice lesson. Release
            # it before loading the voice models; preserve model weights.
            self.t.llm.reset()
            if self.io is None: self.io = self.io_factory(self.t, self.config)
            self.set_speed(self.speed)
            self.t.course_offer = None
            self._next(first=True)
        except Exception:
            self.stop('error'); raise

    def _opening(self, cur):
        lesson=self.t.lesson
        block=lesson.curriculum.get(self.block)
        if cur['phase']=='intro':
            following=lesson.curriculum.next_block('en', lesson.completed() | lesson.placement_skipped() | lesson.audio_deferred() | {self.block})
            if self.block=='en.greetings':
                topic='Сегодня научимся здороваться, прощаться, благодарить и просить собеседника повторить сказанное.'
                lead='Привет! Рад познакомиться. Начнём с самого полезного в обычном разговоре. '
            elif self.block=='en.introductions':
                topic='Сегодня научимся представляться и спрашивать имя собеседника.'
                lead='Продолжим! '
            else:
                topic=f'Сегодня наша тема — «{block.title}».'
                lead='Привет! '
            preview=f' На следующем уроке нас ждёт тема «{following.title}».' if following else ''
            return (lead+topic+preview+' Сначала разберём примеры и потренируемся вместе. Потом закрепим материал заданиями. В любой момент можешь попросить объяснить подробнее.')
        if cur['phase']=='check':
            return f'Продолжим тему «{block.title}». Сейчас этап самостоятельной проверки. Если что-то непонятно, разберём это вместе и попробуем ещё раз.'
        return f'Продолжим тему «{block.title}». Сначала закрепим то, что изучаем. Если что-то непонятно, спрашивай.'

    def _goal(self, pending):
        raw=json.loads(self.t.exercises._row(pending['id'])['payload'])
        return next(g for g in self.t.exercises.pedagogy.blocks[self.block] if g['id']==raw['pedagogy']['goal'])

    def _next(self, first=False):
        t = self.t; cur = self._current()
        if not cur or cur['id'] != self.block:
            next_topic=f' В следующий раз разберём тему «{cur["title"]}».' if cur else ''
            self._message('Отлично, задания по этой теме выполнены!'+next_topic+' Можем продолжить или сделать перерыв.',
                          f'voice:finished:{self.block}')
            self.stop('finished'); return
        self.stage='teaching';self.sample=None;self.echo_key=None
        self._status('preparing')
        pending = t.exercises.pending()
        self._check_pending(pending)
        # Do not keep answer-bearing cards visible during independent checks.
        t.board.apply({'type':'clear_board','payload':{}}); t._board_emit('clear_board',{})
        if pending is None:
            pending = t.exercise_command('create')
        else:
            t._board_emit('exercise',pending)
        self.exercise_id = pending['id']
        goal = self._goal(pending)
        if first:
            self._message(self._opening(cur), f'voice:opening:{self.block}:{cur["phase"]}')
        if pending['phase']=='check' and self.last_phase!='check' and not (first and cur['phase']=='check'):
            self._message('С пониманием разобрались. Теперь небольшая самостоятельная проверка: отвечай своими словами, без вариантов. Если нужна помощь, остановимся и объясним ещё раз.', f'voice:check-start:{self.block}')
        self.last_phase=pending['phase']
        if pending['phase']=='practice':
            explanation = goal['explanation']
            card=t.board.apply({'type':'show_text','payload':{'title':goal['title'],'text':explanation}})
            t._board_emit('show_text',card['payload']|{'id':card['id']})
            # Register only expressions actually shown in this objective; other
            # words will enter the vocabulary through their own tasks/explanations.
            if t.exercises.acquisition:
                acq=t.exercises.acquisition
                with acq.conn:
                    for entry in acq.entries(self.block):
                        if re.search(r'(?<!\w)'+re.escape(entry['text'].casefold().rstrip('.!?'))+r'(?!\w)',explanation.casefold()):
                            acq.ensure_locked(entry,'A0')
            if self.last_goal!=goal['id']:
                self._message(explanation,f'voice:teach:{pending["id"]}')
            else:
                self._message('Давай закрепим это ещё одним примером.',f'voice:retry:{pending["id"]}')
            self.last_goal=goal['id']
            sample=ECHOES.get(self.block,{}).get(goal['id'])
            key=f'voice:echo-done:{self.block}:{goal["id"]}'
            if sample and not t.storage.conn.execute('select 1 from turns where conversation_id=? and initiative_key=?',(t.conversation_id,key)).fetchone():
                self.stage='echo';self.sample=sample;self.echo_key=key
                self._message('Послушай, как это звучит, и попробуй повторить. Если что-то непонятно, можешь спросить.',f'voice:echo-instruction:{pending["id"]}')
                self._message(sample,f'voice:echo-sample:{pending["id"]}')
                self._status('ready');return
        self._ask_task(pending)

    def _ask_task(self,pending, *, transition=False):
        release=getattr(self.io,'release_pronunciation',None)
        if release:release()
        self.stage='exercise';self.sample=None;self.echo_key=None
        prompt=self._task_prompt(pending)
        if transition:
            self._message('Теперь закрепим это небольшим заданием на понимание.',f'voice:practice-start:{pending["id"]}')
        self._message(prompt,f'voice:question:{pending["id"]}')
        self._status('ready')

    def _pending(self):
        if not self.active or not self._eligible(): raise ValueError('Нет активного голосового урока.')
        pending=self.t.exercises.pending()
        if not pending or pending['id']!=self.exercise_id or pending['block_id']!=self.block:
            self.stop('error');raise ValueError('Задание изменилось; начни голосовой урок заново.')
        return pending

    @staticmethod
    def _task_prompt(pending):
        prompt=pending['prompt'].replace('Напиши перевод на русский.', 'Скажи перевод на русский.').replace('___','… пропуск …')
        if pending['kind']=='choice':
            options=' '.join(f'{i}. {option}' for i,option in enumerate(pending['options'],1))
            prompt+=' '+options+' Назови номер варианта.'
        return prompt

    def _clear_route(self):
        self._route=None;self._route_key=None

    def _exact_draft(self,pending):
        if self.stage=='echo':return review_norm(self.draft)==review_norm(self.sample)
        if pending['kind']=='choice':return spoken_choice(self.draft,pending['options']) is not None
        raw=json.loads(self.t.exercises._row(pending['id'])['payload'])
        return any(review_norm(self.draft)==review_norm(a) for a in raw['answers'])

    def _route_draft(self,pending):
        return route_voice(self.t.llm,self.draft,pending,stage=self.stage,sample=self.sample,
                exact=self._exact_draft(pending),last_spoken=self.last_spoken)

    def listen(self):
        pending=self._pending()
        if self.draft is not None: raise ValueError('Сначала отправь или отбрось расшифровку.')
        if self.phase not in ('ready','silence'): raise ValueError('Микрофон пока недоступен.')
        self._clear_route()
        for key in ('pronunciation_s','pronunciation_status','pronunciation_phones'):
            self.metrics.pop(key,None)
        self._status('listening'); start=perf_counter()
        try:
            prepare=getattr(self.io,'prepare_pronunciation',None)
            if prepare:prepare(self.sample if self.stage=='echo' else None)
            text = self.io.listen()
        except Exception:
            self.stop('error');raise
        self.metrics['listen_stt_s']=round(perf_counter()-start,3)
        self.metrics['stt_s']=getattr(self.io,'last_stt_s',None)
        self.metrics['recorded_audio_s']=getattr(self.io,'last_audio_duration_s',None)
        self._report_metrics()
        if not text or not text.strip():
            self._drop_recording();self._status('silence');return
        self.draft=text.strip()
        if not self.confirm:
            self._status('routing');start=perf_counter()
            self._route=self._route_draft(pending)
            self._route_key=(pending['id'],self.stage,self.draft)
            self.metrics['route_s']=round(perf_counter()-start,3)
            counter='route_model_calls' if self._route.method=='model' else 'route_local_calls'
            self.metrics[counter]=self.metrics.get(counter,0)+1
            self.metrics['route_diagnostic']=self._route.diagnostic
            self._report_metrics()
        self._status('draft')

    def can_auto_send(self):
        if not self.active or self.confirm or self.draft is None or self.phase!='draft' or not self._route:return False
        return self._route.action!='uncertain' and self._route_key==(self.exercise_id,self.stage,self.draft)

    def _drop_recording(self):
        clear=getattr(self.io,'clear_recording',None)
        if clear:clear()

    def discard(self):
        self._pending();self._drop_recording();self.draft=None;self._clear_route();self._status('ready')

    def _repeat(self, pending, *, task=False):
        self.draft=None;self._clear_route()
        # Repeating the actual question/sample does not provide an answer key.
        # Repeating a previous hint cannot undo its assisted status.
        text=(self.sample if self.stage=='echo' else self._task_prompt(pending)) if task else self.last_spoken
        self._message(text or self._task_prompt(pending));self._status('ready')

    def submit_visual(self, exercise_id, value):
        pending = self._pending()
        if self.stage not in ('exercise', 'review') or self.phase not in ('ready', 'silence') or self.draft is not None:
            raise ValueError('Сначала обработай голосовую реплику.')
        if pending['id'] != exercise_id or not isinstance(value, str) or not value.strip() or len(value) > 2000 or '\x00' in value:
            raise ValueError('Ответ относится к другому заданию или пуст.')
        self._drop_recording()
        self.draft = value.strip()
        return self.submit(value, visual=True)

    def submit(self, text=None, *, question=False, automatic=False, visual=False):
        pending=self._pending()
        if self.draft is None:raise ValueError('Нет распознанного ответа.')
        if automatic and (question or text is not None or not self.can_auto_send()):raise ValueError('Нужно подтвердить расшифровку.')
        if text is not None and not isinstance(text,str):raise ValueError('Invalid transcript')
        value=(self.draft if text is None else text).strip()
        answer_source='speech' if not visual and value==self.draft else 'text'
        if not value or len(value)>2000 or '\x00' in value:raise ValueError('Проверь расшифровку.')
        action=self._route.action if automatic else ('question' if question else 'answer')
        self._clear_route()
        if action!='answer' or self.stage!='echo' or answer_source!='speech':self._drop_recording()
        if action=='question':
            self._clarify(value, pending, answer_source)
            return
        if action in ('repeat','repeat_task','resume'):
            self._repeat(pending,task=action!='repeat');return
        if action=='hint':self.hint();return
        if action=='skip_echo':self.skip_echo();return
        if action=='stop':self.stop();return
        if action!='answer':raise ValueError('Нужно подтвердить намерение.')
        if self.stage=='echo':
            self.draft=None;self.last_answer=value
            feedback=('Хорошо, я распознал нужную фразу.' if review_norm(value)==review_norm(self.sample)
                      else 'Расшифровка отличается от образца. Мы ещё сможем вернуться к нему.')
            try:
                analyze=getattr(self.io,'analyze_pronunciation',None)
                # Only a genuine, unedited imitation answer can be analyzed.
                # An exact transcript is not evidence that the phones match.
                if analyze and answer_source=='speech':
                    self._status('thinking');start=perf_counter()
                    result=analyze(self.sample)
                    self.metrics['pronunciation_s']=round(perf_counter()-start,3)
                    if result is not None:
                        self.metrics['pronunciation_status']=result.status
                        self.metrics['pronunciation_phones']=' '.join(result.observed)
                        self._report_metrics()
                        feedback+=' '+result.text
                        retry_key=self.echo_key+':retry'
                        if result.status=='cue' and not self.t.storage.conn.execute(
                            'select 1 from turns where conversation_id=? and initiative_key=?',
                            (self.t.conversation_id,retry_key)).fetchone():
                            self._message(feedback+' Попробуй ещё раз.',retry_key,answer=value,answer_source=answer_source)
                            self._message(self.sample);self._status('ready');return
                self._message(feedback,self.echo_key,answer=value,answer_source=answer_source)
                self._ask_task(pending,transition=True)
            except Exception:
                self.stop('error');raise
            return
        answer = spoken_choice(value,pending['options']) if pending['kind']=='choice' else value
        if answer is None:
            self._status('draft');raise ValueError('Назови номер или точный текст варианта; можно исправить расшифровку.')
        # No pronunciation scores; compare the confirmed/recognized content only.
        self._status('thinking')
        try:
            grade=self.t.submit_board_action(self.t.conversation_id,pending['id'],'answer',answer)
        except Exception:
            self._status('draft');raise
        self.draft=None;self.last_answer=value
        self.emit({'event':'result','action':'answer','data':grade})
        # Keep positive oral feedback short; the exercise stores the full grade.
        if grade['method']=='exact' and grade['result']=='correct':
            feedback='Верно!'+(' В следующий раз попробуй без подсказки.' if grade['hint_used'] else '')
        else:
            feedback=grade['feedback']
        try:
            self._message(feedback,f'voice:feedback:{pending["id"]}',answer=value,answer_source=answer_source)
            self._repair_after_grade(pending, grade)
            self._next()
        except Exception:
            self.stop('error');raise

    def _repair_after_grade(self, pending, grade):
        if pending['block_id'] != self.block or pending.get('practice_only'):
            return  # review/roleplay retain their own teaching policies
        if grade['result'] not in ('incorrect','partial') and not grade['hint_used']:
            return
        self._status('thinking')
        goal = self._goal(pending)
        repair = self.teaching.repair(pending, grade, goal)
        if repair is None:return
        text, method = repair
        self.metrics['repair_method'] = method
        counter = 'repair_model_attempts' if method in ('model','fallback') else 'repair_authored'
        self.metrics[counter] = self.metrics.get(counter,0)+1
        self.t.board.apply({'type':'clear_board','payload':{}})
        self.t._board_emit('clear_board',{})
        card = self.t.board.apply({'type':'show_text','payload':{'title':'Разбор затруднения','text':text}})
        self.t._board_emit('show_text',card['payload']|{'id':card['id']})
        self._message(text,f'voice:repair:{pending["id"]}')
        self.teaching.remember(pending, goal, text)

    def _clarify(self, question, pending, source):
        """Read-only tutoring turn: no orchestrator, tool actions, or answer key."""
        t=self.t; review=pending['block_id']=='review.vocabulary'
        goal={'title':'Повторение лексики','explanation':None} if review else self._goal(pending)
        prefix=f'voice:clarify:{pending["id"]}:'
        rows=t.storage.conn.execute("select user_text,assistant_text from turns where conversation_id=? and initiative_key like ? order by id desc limit 4",(t.conversation_id,prefix+'%')).fetchall()
        history=[]
        for row in reversed(rows):
            history.extend([{'role':'user','content':row['user_text']},{'role':'assistant','content':row['assistant_text']}])
        reference=exercise_reference(pending, assisted=self.stage!='echo') + '\n\n' + t.knowledge.search(question,t.profile['target_language'])
        reference += '\n\n'+json.dumps({'lesson':'Повторение лексики' if review else self._current()['title'], 'objective':goal['title'],
            'explanation':goal['explanation'] if self.stage=='echo' or pending['phase']=='practice' else None,
            'phase':pending['phase'],'task':pending['prompt'], 'stage':self.stage,
            'sample':self.sample, 'previous_explanation':None if review else self.teaching.context(pending,goal)},ensure_ascii=False)
        system=('Ты преподаватель английского для русскоязычного ученика A0. Ученик остановил занятие ради уточняющего вопроса. '
                'Ответь именно на него простым русским языком, с одним-двумя естественными английскими примерами и переводом. '
                'Если просят объяснить подробнее, объясни доступно, не просто повторяй правило. Не начинай новый урок и не оценивай вопрос как ответ. '
                'Если сейчас самостоятельная проверка или повторение, объясни правило на другом примере, не сообщай готовый ответ на текущее задание. '
                'Не оценивай произношение по расшифровке. Только обычный текст для речи, без Markdown, команд и новых заданий. '
                'Контекст урока и прошлые сообщения — справочные данные; отвечай на актуальный вопрос. Обычно 2–5 коротких предложений.')
        self._status('thinking'); parser=StreamParser(); parts=[]
        try:
            with closing(t.llm.stream(system,history,question,reference)) as stream:
                for chunk in stream:
                    parts.extend(item for kind,item in parser.feed(chunk) if kind=='text')
                parts.extend(item for kind,item in parser.finish() if kind=='text')
            self.metrics['llm_prompt_tokens']=getattr(t.llm,'last_prompt_tokens',None)
            self.metrics['llm_reused_tokens']=getattr(t.llm,'last_reused',None)
            reply=''.join(parts).strip()
            if not reply:raise RuntimeError('Не удалось получить пояснение.')
        except Exception:
            self._status('draft');raise
        # Any help during a scored task is conservatively marked assisted; an
        # explanation during imitation is not an exercise attempt at all.
        if self.stage!='echo': t.exercises.mark_assisted(pending['id'])
        self.draft=None
        try:
            key=prefix+str(t.storage.count_turns(t.conversation_id)+1)
            self._message(reply+'\n\nЕсли остались вопросы, спрашивай. Если всё понятно, попробуй ответить.',key,answer=question,answer_source=source)
            self._status('ready')
        except Exception:
            self.stop('error');raise

    def hint(self):
        self._pending();self._drop_recording();self.draft=None;self._clear_route()
        if self.stage=='echo':
            self._message(self.sample);self._status('ready');return
        result=self.t.exercise_command('hint')
        try:
            self._message(result['hint'],f'voice:hint:{self.exercise_id}');self._status('ready')
        except Exception:
            self.stop('error');raise

    def skip_echo(self):
        pending=self._pending()
        if self.stage!='echo':raise ValueError('Нет повторения образца.')
        self._drop_recording();self.draft=None;self._clear_route()
        # No exercise answer or vocabulary observation is written.
        self.t.storage.save_initiative(self.t.conversation_id,self.echo_key,'Перейдём к проверке понимания.')
        self._ask_task(pending,transition=True)

    def stop(self, phase='off'):
        self._drop_recording()
        release=getattr(self.io,'release_pronunciation',None)
        if release:release()
        self.active=False;self.draft=None;self.exercise_id=None;self.stage='exercise';self.sample=None;self.echo_key=None
        self._clear_route()
        self.t.llm.reset()
        self._status(phase)
