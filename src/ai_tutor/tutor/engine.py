"""One orchestration path for text and automatic half-duplex voice."""

import re
import os
from contextlib import closing
from time import perf_counter

from ..audio.player import AudioPlayer
from ..audio.processing import SpeechBuffer, prepare_text, speech_language
from .prompts import system_prompt
from .context import build_context
from .orchestrator import plan_turn, generate_card
from .lesson import LessonEngine
from .exercise import ExerciseEngine
from .session import SessionControls
from .board import Board, StreamParser, MAX_PER_TURN, prompt as board_prompt


class Tutor:
    def __init__(
        self, storage, profile, llm, tts, knowledge, memory, *,
        new=False, play=True, save_dir=None, player_factory=AudioPlayer,
        curriculum=None, mode="study", input_mode="auto", lexicon=None,
        board_enabled=False, board_sink=None, board_exercises=True, board_debug=False, adaptive=False, orchestrator=None, pedagogy=None,
    ):
        self.storage = storage
        self.profile = profile
        self.llm = llm
        self.tts = tts
        self.knowledge = knowledge
        self.memory = memory
        self.play = play
        self.save_dir = save_dir
        self.player_factory = player_factory
        self.last_metrics = {}
        self.board = Board()
        self.board_enabled = board_enabled
        self.board_sink = board_sink
        self.board_exercises = board_exercises
        self.board_debug = board_debug
        self.orchestrator = (os.environ.get("AI_TUTOR_ORCHESTRATOR") == "1" if orchestrator is None else bool(orchestrator)) and board_enabled
        self.confirm_course_exercise = False
        self.course_offer = None
        self.conversation_practice = None
        self.last_board_events = []
        self._board_turn = None
        if mode not in ('study','free'):
            raise ValueError('Invalid conversation mode')
        self.mode = mode
        self.controls = SessionControls(input_mode)
        self.lexicon = lexicon
        self.lesson = LessonEngine(storage, profile, curriculum) if curriculum else None
        use_pedagogy = os.environ.get("AI_TUTOR_PEDAGOGY") == "1" if pedagogy is None else bool(pedagogy)
        self.exercises = ExerciseEngine(self.lesson, llm, knowledge, debug=board_debug, adaptive=adaptive, pedagogy=use_pedagogy) if self.lesson else None

        profile_id = profile["id"]
        self.conversation_id = (
            storage.create_conversation(profile_id, self.mode)
            if new else storage.get_latest_conversation(profile_id, self.mode)
        )
        self.refresh_prompt()

    def refresh_prompt(self):
        profile = dict(self.profile)
        # The profile level is the placement floor, not a verified CEFR score.
        # Study may advance above it through the curriculum; free talk keeps it.
        if self.mode == 'study' and self.lesson:
            block = self.lesson.current()
            if block is not None:
                profile['level'] = block.level
            elif self.lesson.completed():
                profile['level'] = 'C1'
        self.effective_level = profile['level']
        self.prompt = system_prompt(profile, self.memory.context(profile['id']) if self.mode == 'study' else '{}', mode=self.mode)
        if self.orchestrator:
            self.prompt += "\nОтвечай только обычным текстом. Интерфейс и действия обрабатываются отдельно. Не выводи команды, JSON, теги или обещания создать упражнение. Если ученик просит визуальный материал, изложи полное полезное содержание ответа текстом; не ссылайся на ещё не созданную карточку."
        elif self.board_enabled:
            self.prompt += board_prompt(self._can_request_exercise(), adaptive=bool(self.exercises and self.exercises.adaptive))
            if self.confirm_course_exercise and self.mode == "study":
                self.prompt += "\nКурсовое упражнение относится только к текущей теме курса. Команда exercise:auto или exercise:kind лишь предлагает задание по курсу; пользователь подтвердит его в интерфейсе. Не обещай, что задание уже готово. Не предлагай его при обсуждении другой темы. Сначала отвечай по существу, не повторяй прошлые объяснения. "
        self.llm.reset()

    def _can_request_exercise(self):
        if not (self.board_exercises and self.mode == 'study' and self.exercises):
            return False
        current = self.lesson.status()['current']
        return bool(current and (current['phase'] in ('practice','check') or self.exercises.adaptive))

    def _board_emit(self, kind, payload, offset=None):
        if not self.board_enabled:
            return
        event = self.board.event(kind, payload, self.conversation_id, offset)
        event['turn_index'] = self._board_turn
        self.last_board_events.append(event)
        if self.board_sink is not None:
            from copy import deepcopy
            try:
                self.board_sink(deepcopy(event))
            except Exception as exc:
                # A failed renderer must not interrupt a tutoring turn.
                print(f'Board renderer failed: {type(exc).__name__}')

    def _board_reset(self):
        self.course_offer = None
        self.board.apply({'type':'clear_board','payload':{}})
        self.last_board_events = []
        self._board_turn = None
        self._board_emit('clear_board', {})
        pending = self.exercises.pending() if self.mode == 'study' and self.exercises else None
        if pending:
            self._board_emit('exercise', pending)

    def board_snapshot(self):
        pending = self.exercises.pending() if self.mode == 'study' and self.exercises else None
        return self.board.snapshot() | {'conversation_id':self.conversation_id, 'seq':self.board.seq, 'exercise':pending, 'course_offer':self.course_offer}

    def submit_board_action(self, conversation_id, exercise_id, action, value=''):
        # Never grade a delayed UI action against the wrong exercise or mode.
        if self._board_turn is not None:
            raise ValueError('Wait until the current response finishes')
        if not self.board_enabled or type(conversation_id) is not int or conversation_id != self.conversation_id:
            raise ValueError('Stale or disabled board')
        if self.mode != 'study' or not self.exercises or action not in ('answer','hint','cancel'):
            raise ValueError('Invalid board action')
        pending = self.exercises.pending()
        if type(exercise_id) is not int or not pending or pending['id'] != exercise_id:
            raise ValueError('Stale exercise')
        return self.exercise_command(action, value)

    def sync(self, *, max_batches=None):
        if self.mode == "free":
            return True
        start = perf_counter()
        ok = self.memory.sync(
            self.profile["id"], self.profile["target_language"], max_batches=max_batches
        )
        self.refresh_prompt()
        print(f"Memory sync: {perf_counter() - start:.3f}s")
        return ok

    def new(self):
        if self.controls.paused or self.controls.draft is not None:
            raise ValueError("Resume or discard draft first")
        self.conversation_id = self.storage.create_conversation(self.profile["id"], self.mode)
        self._board_reset()
        self.refresh_prompt()

    def switch_mode(self, mode):
        if mode not in ('study','free'):
            raise ValueError('Invalid conversation mode')
        if self.controls.draft is not None:
            raise ValueError('Send or discard draft before switching mode')
        if mode != self.mode:
            self.mode = mode
            self.conversation_id = self.storage.get_latest_conversation(self.profile['id'], mode)
            self._board_reset()
            self.refresh_prompt()

    def advance_lesson(self, block_id, phase, evidence=''):
        if self.mode != 'study' or self.lesson is None or self.controls.paused or self.controls.draft is not None:
            raise ValueError('No active study session')
        if self.exercises and self.exercises.pending():
            raise ValueError("Answer or cancel pending exercise before advancing")
        pilot=self.exercises.pedagogy if self.exercises else None
        if pilot and pilot.supports(block_id):
            raise ValueError("В пилотном уроке переход выполняется по учебным целям автоматически.")
        result = self.lesson.advance(block_id,phase,evidence=evidence)
        self.refresh_prompt()
        return result

    def exercise_command(self, action, value=''):
        if self.mode != 'study' or self.exercises is None or self.controls.paused or self.controls.draft is not None:
            raise ValueError('No active study session')
        engine = self.exercises
        pending = engine.pending()
        if action == 'create':
            self.course_offer = None
            before = self.lesson.status()['current']
            result = pending if pending and not value else engine.create(value or None)
            self._board_emit('exercise', result)
            if self.lesson.status()['current'] != before:
                if engine.adaptive:
                    self._board_emit('lesson_progress', self.lesson.status())
                self.refresh_prompt()
            return result
        if action == 'reviews':
            return engine.reviews()
        if action == 'review':
            result=engine.create_review(value or None)
            self._board_emit('exercise',result)
            return result
        if action == 'status':
            return {'pending': pending, 'readiness': engine.readiness()}
        if action == 'adaptive':
            return engine.adaptive.status() if engine.adaptive else {'enabled':False}
        if action == 'history':
            return engine.history()
        if action == 'finish':
            result = engine.finish_check()
            self.refresh_prompt()
            return result
        if pending is None:
            raise ValueError('No pending exercise')
        eid = pending['id']
        if action == 'answer':
            result = engine.submit(eid, value)
            self._board_emit('exercise_result', result)
            if result.get('lesson_transition'):
                self._board_emit('lesson_progress', self.lesson.status())
                self.refresh_prompt()
            return result
        if action == 'hint':
            result = {'hint':engine.hint(eid)}
            self._board_emit('exercise_hint', {'exercise_id':eid, **result})
            return result
        if action == 'cancel':
            engine.cancel(eid)
            self._board_emit('exercise_cancelled', {'exercise_id':eid})
            return {'cancelled':eid}
        raise ValueError('Unknown exercise action')

    def _explicit_vocabulary_choice(self, text):
        """Narrow fast path for an explicit request to practice the visible words."""
        if not (self.board_enabled and self.board_exercises and self.mode=='study' and self.exercises):
            return False, None
        request=text.casefold().strip().rstrip('.!?')
        # Do not infer this intent from a mention, negation, or request for another topic.
        if not re.fullmatch(r'(?:пожалуйста,?\s+)?(?:дай|сделай|создай|подготовь)\s+(?:мне\s+)?(?:интерактивное\s+)?(?:упражнение|тест)\s+(?:на|по)\s+эт(?:и|им)\s+слов(?:а|ам)(?:,?\s+пожалуйста)?',request):
            return False, None
        for card in reversed(list(self.board.cards.values())):
            if card['type']=='show_vocabulary':return True,card['payload']['entries']
        return True,None

    def respond(self, text, source="text", start=None, *, allow_pending=False, text_sink=None, scope="chat"):
        if self.controls.paused or self.controls.draft is not None:
            raise ValueError('Session paused or draft awaits confirmation')
        pending = self.exercises.pending() if self.mode == 'study' and self.exercises else None
        if pending and not allow_pending:
            raise ValueError('Pending exercise: use /answer, /hint or /cancel-exercise')
        text = text.strip()
        if not text:
            return ""

        self.course_offer = None
        start = perf_counter() if start is None else start
        practice=self.conversation_practice if source=='text' and self.tts is None else None
        def practice_output(reply, action, calls):
            self.last_board_events=[]
            self.last_metrics={'llm_finish_reason':None,'first_text_s':perf_counter()-start,'board_events':0,'board_errors':0,
                               'orchestrator_action':action,'practice_model_calls':calls,'context_scope':'conversation_practice'}
            if text_sink:text_sink(reply)
            print('Репетитор: '+reply)
            return reply
        if practice and practice.active() and not pending:
            reply,calls=practice.reply(text)
            if reply is not None:return practice_output(reply,'conversation_practice_reply',calls)
            # A new topic ends the roleplay and is answered normally.

        lang = self.profile["target_language"]
        history = self.storage.load_history(self.conversation_id, limit=128 if self.mode == 'free' else 32, for_model=True)
        route_start = perf_counter()
        plan = plan_turn(self, text, history, pending=pending, scope=scope) if self.orchestrator else None
        routing_s = perf_counter() - route_start if plan else 0.0
        if plan and plan.action=='conversation_practice' and practice:
            return practice_output(practice.start(text),'conversation_practice',1)
        assisted = bool(pending and plan and plan.action == 'exercise_help')
        context = build_context(self, text, scope=plan.scope if plan else scope, pending=pending, assisted=assisted)
        reference = context.reference
        self.last_metrics = {}
        self.last_board_events = []
        self._board_turn = self.storage.count_turns(self.conversation_id) + 1
        parser = StreamParser() if self.board_enabled else None
        board_count = 0
        board_errors = int(bool(plan and plan.diagnostic))
        board_diagnostics = [plan.diagnostic] if plan and plan.diagnostic else []
        card_generation_s = 0.0
        raw_chunks = []
        requested_exercise = None
        direct_generation_s = 0.0
        direct_vocab, vocab_entries = ((plan.action == "vocabulary_practice", plan.vocabulary) if plan else self._explicit_vocabulary_choice(text))
        direct_course = bool(plan and plan.action == "course_exercise")
        if pending:
            direct_vocab = False
        pilot=self.exercises.pedagogy if self.exercises else None
        current=self.lesson.status()['current'] if pilot and context.scope=='course' else None
        direct_lesson=bool(current and pilot.supports(current['id']) and not pending and not direct_course
                           and not direct_vocab and (plan is None or plan.action=='course_explain'))

        save_path = None
        if self.save_dir:
            next_turn = self.storage.count_turns(self.conversation_id) + 1
            save_path = self.save_dir / f"conv_{self.conversation_id}_turn_{next_turn}.wav"

        player = self.player_factory(enabled=self.play, save_path=save_path)
        buffer = SpeechBuffer()
        parts = []
        audio_error = None
        llm_time = 0.0
        tts_time = 0.0
        ttft = None
        first_ready = None
        blocks = 0

        def speak(block):
            nonlocal audio_error, tts_time, first_ready, blocks
            if audio_error is not None or self.tts is None:
                return
            block = prepare_text(block)
            if not block:
                return

            then = perf_counter()
            try:
                blocks += 1
                received = False
                stream = self.tts.stream(block, language=speech_language(block, lang))
                with closing(stream) as audio_stream:
                    for audio, rate in audio_stream:
                        if not len(audio):
                            continue
                        received = True
                        if first_ready is None:
                            first_ready = perf_counter() - start
                        player.push(audio, rate)
                if not received:
                    raise RuntimeError("No audio generated")
            except Exception as exc:
                # Preserve the text path even if the TTS or output device fails.
                audio_error = exc
                player.close()
            finally:
                tts_time += perf_counter() - then

        def handle(kind, item):
            nonlocal board_count, board_errors, requested_exercise, ttft
            if kind == 'text':
                if ttft is None and item.strip():
                    ttft = perf_counter() - start
                parts.append(item)
                if text_sink is not None:
                    text_sink(item)
                print(item, end='', flush=True)
                if self.tts is not None:
                    for block in buffer.feed(item):
                        speak(block)
                return
            if kind == 'error':
                board_errors += 1
                board_diagnostics.append(str(item))
                return
            board_count += 1
            if board_count > MAX_PER_TURN:
                board_errors += 1
                board_diagnostics.append("command limit exceeded")
                return
            if item['type'] == 'request_exercise':
                if not pending and self._can_request_exercise() and requested_exercise is None:
                    requested_exercise = item['payload']['kind']
                else:
                    board_errors += 1
                    board_diagnostics.append("exercise request unavailable or duplicate")
                return
            try:
                command = self.board.apply(item)
            except ValueError as exc:
                board_errors += 1
                board_diagnostics.append(str(exc))
                return
            if self.tts is not None:
                for block in buffer.flush():
                    speak(block)
            # Cue on the generated audio timeline, not a claim about actual DAC time.
            offset = player.duration if self.tts is not None and audio_error is None else None
            self._board_emit(command['type'], {**command['payload'], **({'id':command['id']} if 'id' in command else {})}, offset)

        try:
            print("Репетитор: ", end="", flush=True)
            if direct_vocab:
                # Explicit user intent is enough; no model control frame or second inference.
                if vocab_entries is None:
                    handle('text','На доске пока нет списка слов. Покажи или назови слова, которые хочешь повторить.')
                else:
                    then=perf_counter()
                    try:
                        exercise=self.exercises.create_vocabulary_choice(vocab_entries)
                    except ValueError as exc:
                        board_errors+=1
                        board_diagnostics.append(str(exc))
                        handle('text','Не удалось составить однозначное задание по этой карточке.')
                    else:
                        self._board_emit('exercise',exercise,None)
                        handle('text',exercise['prompt'])
                    direct_generation_s=perf_counter()-then
                stream=(x for x in ())
            elif direct_course:
                requested_exercise = 'auto' if self.exercises.adaptive else 'choice'
                stream = (x for x in ())
            elif direct_lesson:
                handle('text',self.exercises.lesson_explanation(current['id'],current['phase']))
                stream = (x for x in ())
            else:
                stream = self.llm.stream(
                    self.prompt, history, f"[Input mode: {source}]\n{text}", reference
                )
            with closing(stream) as stream:
                while True:
                    then = perf_counter()
                    try:
                        chunk = next(stream)
                    except StopIteration:
                        llm_time += perf_counter() - then
                        break
                    llm_time += perf_counter() - then
                    if parser and self.board_debug:
                        raw_chunks.append(chunk)
                    for kind, item in parser.feed(chunk) if parser else [('text',chunk)]:
                        if plan and kind == 'command':
                            # Prose has no authority to execute actions in the new path.
                            handle('error', 'unexpected command in prose')
                        else:
                            handle(kind,item)
            finish_reason = None if direct_vocab or direct_course or direct_lesson else getattr(self.llm, "last_finish_reason", None)
            if parser:
                for kind,item in parser.finish():
                    if plan and kind == 'command':
                        handle('error','unexpected command in prose')
                    else:
                        handle(kind,item)
            if plan and plan.card_type:
                card_start = perf_counter()
                try:
                    card = generate_card(self, plan.card_type, text, ''.join(parts), reference)
                    handle('command', card)
                except (ValueError,TypeError,RuntimeError,AttributeError) as exc:
                    handle('error',f'card generation: {exc}')
                finally:
                    card_generation_s = perf_counter() - card_start
            # Generate the exercise only AFTER closing the conversational LLM stream.
            # ExerciseEngine owns the private answer key and validates/persists the task.
            if requested_exercise is not None and requested_exercise != 'words' and self.confirm_course_exercise:
                current = self.lesson.status()['current']
                self.course_offer = {'conversation_id':self.conversation_id, 'turn_index':self._board_turn,
                                     'block_id':current['id'], 'title':current['title'], 'kind':requested_exercise}
                self._board_emit('course_offer', self.course_offer)
                if not ''.join(parts).strip():
                    handle('text', 'Могу предложить задание по текущему уроку. Оно появится после подтверждения.')
                exercise_generation_s = 0.0
            elif requested_exercise is not None:
                try:
                    exercise_start = perf_counter()
                    before = self.lesson.status()['current']
                    if requested_exercise == 'words':
                        entries = next((card['payload']['entries'] for card in reversed(list(self.board.cards.values())) if card['type']=='show_vocabulary'), None)
                        if not entries:
                            raise ValueError('No visible vocabulary card')
                        exercise = self.exercises.create_vocabulary_choice(entries)
                    else:
                        exercise = self.exercises.create(None if requested_exercise=='auto' else requested_exercise)
                    if self.lesson.status()['current'] != before:
                        if self.exercises.adaptive:
                            self._board_emit('lesson_progress', self.lesson.status())
                        self.refresh_prompt()
                except ValueError as exc:
                    board_diagnostics.append(f"exercise generation: {exc}")
                    exercise_generation_s = perf_counter() - exercise_start
                    board_errors += 1
                    handle('text', '\nНе удалось подготовить упражнение. Попробуем ещё раз позже.')
                else:
                    exercise_generation_s = perf_counter() - exercise_start
                    if self.tts is not None:
                        for block in buffer.flush(): speak(block)
                    self._board_emit('exercise', exercise, player.duration if self.tts is not None and audio_error is None else None)
                    handle('text', '\n'+exercise['prompt'])
            else:
                exercise_generation_s = direct_generation_s
            if parser and not "".join(parts).strip():
                # A truncated or board-only response must not crash the dialog.
                handle('text', 'Посмотри на учебную доску.' if self.last_board_events else 'Не удалось сформировать ответ. Попробуем ещё раз.')
            response = "".join(parts).strip()
            print()
            if not response:
                raise RuntimeError("Empty LLM response")

            if assisted:
                self.exercises.mark_assisted(pending['id'])

            # A completed text response is committed before final audio synthesis/drain.
            # A Ctrl+C during an unfinished LLM response does not create a completed turn.
            turn_id = self.storage.save_turn(
                self.conversation_id, text, response, source,
                "pending" if self.tts is not None else "skipped",
            )
            if direct_lesson and current['phase']=='intro' and self.exercises.acquisition:
                with self.storage.conn:
                    self.exercises.acquisition.introduce_locked(current['id'])
            if self.tts is not None:
                for block in buffer.flush():
                    speak(block)
                if audio_error is None:
                    try:
                        player.finish()
                    except Exception as exc:
                        audio_error = exc
                status = "failed" if audio_error else "complete" if self.play else "generated"
                self.storage.audio_status(turn_id, status)

            if audio_error:
                print(f"Audio failed (text saved): {audio_error}")

            self.last_metrics = {
                "llm_active_s": llm_time,
                "llm_finish_reason": finish_reason,
                "first_text_s": ttft,
                "first_pcm_s": first_ready,
                "first_write_s": (
                    player.first_write_at - start if player.first_write_at is not None else None
                ),
                "tts_s": tts_time,
                "audio_duration_s": player.duration,
                "queue_wait_s": player.queue_wait,
                "underflows": player.underflows,
                "audio_failed": audio_error is not None,
                "speech_blocks": blocks,
                "board_events": len(self.last_board_events),
                "board_errors": board_errors,
                "board_commands": board_count,
                "board_diagnostics": board_diagnostics,
                "exercise_generation_s": exercise_generation_s,
                "direct_vocabulary": direct_vocab,
                "free_memory_turns": context.recalled_count,
                "context_scope": context.scope,
                "orchestrator_action": plan.action if plan else None,
                "routing_s": routing_s,
                "card_generation_s": card_generation_s,
                "direct_course": direct_course,
                "direct_lesson": direct_lesson,
            }
            self._print_metrics()
            if parser and self.board_debug:
                import json
                print("[BOARD RAW] " + json.dumps("".join(raw_chunks), ensure_ascii=False))
            return response
        finally:
            self._board_turn = None
            player.close()

    def _print_metrics(self):
        m = self.last_metrics
        print(
            f"LLM time: {m['llm_active_s']:.3f}s | first text: {m['first_text_s'] or 0:.3f}s"
            f" | TTS: {m['tts_s']:.3f}s | blocks: {m['speech_blocks']}"
        )
        if m["first_pcm_s"] is not None:
            print(f"First PCM: {m['first_pcm_s']:.3f}s")
        if m["first_write_s"] is not None:
            print(
                f"First write: {m['first_write_s']:.3f}s | queue wait: {m['queue_wait_s']:.3f}s"
                f" | underflows: {m['underflows']}"
            )
        if m.get('direct_vocabulary') or m.get('direct_course') or m.get('direct_lesson'):
            print('Context: no conversational LLM stream (direct action)')
        else:
            print(f"Context: {self.llm.last_prompt_tokens} tokens | reused: {self.llm.last_reused}")
        if m.get('orchestrator_action'):
            print(f"Route: {m['orchestrator_action']} | {m['routing_s']:.3f}s | card: {m['card_generation_s']:.3f}s")
        if m.get("llm_finish_reason") is not None:
            print(f"LLM finish: {m['llm_finish_reason']}")
        if m.get('exercise_generation_s', 0) > 0:
            print(f"Exercise generation: {m['exercise_generation_s']:.3f}s")
        if self.board_enabled:
            print(f"Board: {m['board_events']} events | {m['board_commands']} decoded commands | {m['board_errors']} errors")
            for reason in m['board_diagnostics']:
                print(f"[BOARD ERROR] {reason}")
