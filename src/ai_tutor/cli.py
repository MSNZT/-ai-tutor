"""One entry point; no MLX imports for profile listing or migration."""
import argparse
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from .config import Config, MODELS, LANGUAGES, LEVELS
from .memory.storage import Storage


def parser():
    p=argparse.ArgumentParser(prog='ai-tutor')
    p.add_argument('--db',type=Path,default=Config().db)
    sub=p.add_subparsers(dest='command',required=True)
    profiles=sub.add_parser('profiles')
    profiles.add_argument('action',choices=['list','create'])
    profiles.add_argument('--name')
    profiles.add_argument('--language',choices=LANGUAGES)
    profiles.add_argument('--level',choices=LEVELS)
    course=sub.add_parser('course')
    course.add_argument('action',choices=['status','map'])
    course.add_argument('--profile',default='default')
    sub.add_parser('voices')
    for name in ('chat','call','benchmark'):
        q=sub.add_parser(name)
        q.add_argument('--profile',default='default')
        q.add_argument('--language',choices=LANGUAGES)
        q.add_argument('--level',choices=LEVELS)
        q.add_argument('--voice')
        q.add_argument('--model',choices=MODELS,default=Config().model)
        q.add_argument('--provider',choices=('local','deepseek'),default=os.environ.get('AI_TUTOR_PROVIDER','local'))
        q.add_argument('--deepseek-model',choices=('deepseek-flash','deepseek-v4-pro'),default=os.environ.get('AI_TUTOR_DEEPSEEK_MODEL','deepseek-flash'))
        q.add_argument('--deepseek-budget-usd',default=os.environ.get('AI_TUTOR_DEEPSEEK_BUDGET_USD','1.00'))
        q.add_argument('--context-tokens',type=int,help='Input budget; defaults to 4096 (study), 8192 (free talk)')
        q.add_argument('--new',action='store_true')
        q.add_argument('--mode',choices=['study','free'],default='free' if name=='benchmark' else 'study')
        q.add_argument('--input-mode',choices=['auto','confirm'],default='auto')
        q.add_argument('--no-play',action='store_true',help='Synthesize without playback')
        q.add_argument('--text-only',action='store_true',help='Do not load TTS')
        q.add_argument('--save-wav',type=Path)
        q.add_argument('--debug-blocks',type=Path)
        q.add_argument('--no-compile',action='store_true')
        q.add_argument('--no-reference-cache',action='store_true')
        q.add_argument('--no-warmup',action='store_true')
        q.add_argument('--steps',type=int,choices=[7,10],default=7)
        q.add_argument('--device',type=int)
        q.add_argument('--skip-sync',action='store_true')
        q.add_argument('--manual-learning',action='store_true',help='Disable automatic lesson transitions and adaptive vocabulary evidence')
        q.add_argument('--board',action='store_true',help='Enable experimental generative teaching board events')
        q.add_argument('--board-debug',action='store_true',help='Print raw model response for board troubleshooting')
        q.add_argument('--max-tokens',type=int,help='Output token limit (768 with board, otherwise 384)')
        if name=='benchmark':
            q.add_argument('--output',type=Path)
            q.add_argument('--audio-input',action='store_true',help='Use synthetic student audio and STT')
    return p


def create_tutor(args, storage, profile, config):
    from .inference.provider import create_provider
    from .memory.extraction import Memory
    from .tutor.knowledge import KnowledgeBase
    from .tutor.engine import Tutor
    from .tutor.curriculum import Curriculum
    from .tutor.lexicon import LearningLexicon
    if config.provider == 'local' or not args.text_only:
        import mlx.core as mx
        mx.set_cache_limit(config.cache_bytes)
    llm=create_provider(config)
    tts=None
    if not args.text_only:
        from .inference.tts import TextToSpeech
        tts=TextToSpeech(config,voice=profile['voice'],debug_dir=args.debug_blocks,warmup=not args.no_warmup)
    curriculum=Curriculum(config.knowledge.parent/'curriculum',config.knowledge)
    lexicon_path=config.knowledge.parent.parent/'data/learning_lexicon.db'
    lexicon=LearningLexicon(lexicon_path) if lexicon_path.is_file() else None
    tutor=Tutor(storage,profile,llm,tts,KnowledgeBase(config.knowledge),Memory(storage,llm),new=args.new,play=not args.no_play,save_dir=args.save_wav,curriculum=curriculum,mode=args.mode,input_mode=args.input_mode,lexicon=lexicon,board_enabled=args.board,board_sink=lambda event: print('\n[BOARD] '+json.dumps(event,ensure_ascii=False),flush=True),board_exercises=args.command=='chat',board_debug=args.board_debug,adaptive=args.command=='chat' and not args.manual_learning)
    if config.provider == 'local' and not args.skip_sync and args.command!='benchmark':tutor.sync(max_batches=config.startup_memory_batches)
    return tutor


def text_loop(tutor):
    print('Команды: /memory /progress /board /lesson /adaptive /reviews /review [ID SKILL] /advance /complete NOTE /exercise [KIND] /answer TEXT /hint /cancel-exercise /check /exercise-history /finish-check /mode study|free /pause /resume /sync /info /new /voices /voice NAME /exit')
    while True:
        text=input('\nТы: ').strip()
        if not text:continue
        if text=='/exit':return
        if text=='/memory':print(json.dumps(tutor.memory.facts(tutor.profile['id']),ensure_ascii=False,indent=2))
        elif text=='/progress':print(json.dumps(tutor.memory.progress(tutor.profile['id']),ensure_ascii=False,indent=2))
        elif text=='/board':print(json.dumps(tutor.board_snapshot(),ensure_ascii=False,indent=2))
        elif text=='/lesson':print(json.dumps(tutor.lesson.status(),ensure_ascii=False,indent=2))
        elif text=='/pause':tutor.controls.pause();print('Paused')
        elif text=='/resume':tutor.controls.resume();print('Resumed')
        elif text.startswith('/mode '):
            try:tutor.switch_mode(text.split(maxsplit=1)[1]);print('Mode:',tutor.mode)
            except ValueError as exc:print(exc)
        elif text=='/advance' or text.startswith('/complete '):
            try:
                current=tutor.lesson.status()['current']
                if current is None:raise ValueError('Course completed')
                if (current['phase']=='check') != text.startswith('/complete '):raise ValueError('Use /advance in intro/practice and /complete NOTE in check')
                evidence=text.split(maxsplit=1)[1] if text.startswith('/complete ') else ''
                print(json.dumps(tutor.advance_lesson(current['id'],current['phase'],evidence),ensure_ascii=False,indent=2))
            except ValueError as exc:print(exc)
        elif text.split(maxsplit=1)[0] in ('/exercise','/answer','/hint','/cancel-exercise','/check','/exercise-history','/finish-check','/adaptive','/reviews','/review'):
            command,*rest=text.split(maxsplit=1)
            actions={'/exercise':'create','/answer':'answer','/hint':'hint','/cancel-exercise':'cancel','/check':'status','/exercise-history':'history','/finish-check':'finish','/adaptive':'adaptive','/reviews':'reviews','/review':'review'}
            try:
                result=tutor.exercise_command(actions[command],rest[0] if rest else '')
                print(json.dumps(result,ensure_ascii=False,indent=2))
                if command=='/exercise' and result['options']:
                    for i,option in enumerate(result['options']):
                        print(f'{chr(65+i) if result["kind"]=="match" else i+1}. {option}')
                if command=='/exercise' and result['items']:
                    for i,item in enumerate(result['items'],1):print(f'{i}. {item}')
            except ValueError as exc:print(exc)
        elif text=='/sync':tutor.sync()
        elif text=='/info':print(dict(tutor.profile),'conversation:',tutor.conversation_id)
        elif text=='/new':
            if tutor.controls.paused:print('Resume first')
            else:tutor.new()
        elif text=='/voices':print(tutor.tts.available_voices() if tutor.tts else 'TTS disabled')
        elif text.startswith('/voice '):
            if tutor.tts is None:print('TTS disabled');continue
            voice=text.split(maxsplit=1)[1]
            try:
                tutor.tts.set_voice(voice)
                tutor.profile=tutor.storage.get_or_create_profile(tutor.profile['name'],voice=voice)
            except (ValueError,FileNotFoundError) as exc:print(exc)
        elif text.startswith('/'):print('Unknown command')
        elif tutor.controls.paused:print('Paused; use /resume')
        else:
            mx=None
            if not hasattr(tutor.llm, 'usage_snapshot') or tutor.tts is not None:
                import mlx.core as mx
                mx.reset_peak_memory()
            try:
                pending = tutor.exercises.pending() if tutor.board_enabled and tutor.mode=='study' and tutor.exercises else None
                if pending:print(json.dumps(tutor.submit_board_action(tutor.conversation_id,pending['id'],'answer',text),ensure_ascii=False,indent=2))
                else:tutor.respond(text)
            except ValueError as exc:print(exc)
            if mx is not None:print_memory(mx)


def print_memory(mx):
    print(f'MLX active {mx.get_active_memory()/1e9:.3f} GB | peak {mx.get_peak_memory()/1e9:.3f} GB | allocator cache {mx.get_cache_memory()/1e9:.3f} GB')


def call_loop(tutor,config,device):
    import mlx.core as mx
    from .audio.recorder import Microphone
    from .inference.stt import SpeechToText
    microphone=Microphone(device=device,model_path=config.vad)
    stt=SpeechToText()
    while True:
        if tutor.mode=='study' and tutor.exercises and tutor.exercises.pending():
            print('Pending text exercise. Resume or cancel it in chat mode before calling.');return
        print('\n[LISTENING] Слушаю...',flush=True)
        audio=microphone.record()
        if audio is None or not len(audio):continue
        start=perf_counter();mx.reset_peak_memory()
        result=stt.recognize(audio,tutor.profile['target_language'])
        if result is None:
            print('Речь не распознана.');continue
        print(f'Ты: {result.text} | STT {perf_counter()-start:.3f}s')
        text=tutor.controls.receive(result.text)
        if tutor.controls.input_mode=='confirm' and tutor.controls.draft is not None:
            while True:
                action=input('[CONFIRM] Enter=send | r=record again | p=pause | q=exit: ').strip().lower()
                if action=='q':return
                if action=='r':tutor.controls.discard();break
                if action=='p':
                    tutor.controls.pause()
                    input('[PAUSED] Enter=resume: ')
                    tutor.controls.resume();continue
                if action=='':text=tutor.controls.send();break
        if text:
            # User's confirmation time is not inference latency.
            tutor.respond(text,source='speech',start=perf_counter() if tutor.controls.input_mode=='confirm' else start)
            print_memory(mx)


BENCHMARK = {
    'en': [
        ('Давай изучать английский с нуля.', 'Объяснение на русском, простое начало урока.'),
        ('I fine', 'I am fine; объяснить am.'),
        ('yu student', 'You are a student; объяснить you, are, a.'),
        ('You are a student', 'Принять правильную фразу.'),
        ("He's a teacher", 'Принять корректное сокращение.'),
        ('Что означает achievement?', 'Перевод достижение; простой пример.'),
        ('В чем разница между gonna и going to?', 'Неформальное сокращение перед глаголом, не перед пунктом назначения.'),
        ('Я правильно произнёс слово think?', 'Не оценивать без анализа аудио.'),
    ],
    'es': [
        ('Давай изучать испанский с нуля.', 'Объяснение на русском.'),
        ('Объясни разницу между ser и estar.', 'Не сводить к постоянному и временному; дать примеры.'),
        ('Yo es estudiante.', 'Yo soy estudiante.'),
        ('Estoy en casa.', 'Принять верную фразу.'),
        ('Что означает trabajo?', 'Объяснить значения слова на русском.'),
    ],
}


def benchmark(tutor,args):
    import mlx.core as mx
    rows=[]
    if args.audio_input:
        from .audio.processing import resample, speech_language
        from .inference.stt import SpeechToText
        import numpy as np
        stt = SpeechToText()
    for original,expected in BENCHMARK[tutor.profile['target_language']]:
        mx.random.seed(42+len(rows))
        text, source, stt_s = original, 'text', None
        if args.audio_input:
            fixtures = [resample(audio, rate) for audio,rate in tutor.tts.stream(original, language=speech_language(original,tutor.profile['target_language']),debug=False)]
            if not fixtures:
                rows.append({'input':original,'error':'empty fixture'});continue
            audio = np.concatenate(fixtures)
            mx.reset_peak_memory();start=perf_counter()
            result = stt.recognize(audio,tutor.profile['target_language'])
            stt_s = perf_counter()-start
            if result is None:
                rows.append({'input':original,'error':'STT rejected fixture','stt_s':stt_s});continue
            text, source = result.text, 'speech'
        else:
            mx.reset_peak_memory();start=perf_counter()
        print('\nТы:',text)
        response=tutor.respond(text,source=source,start=start)
        rows.append({'input':original,'recognized':text if args.audio_input else None,'stt_s':stt_s,'expected':expected,'response':response,'elapsed_s':perf_counter()-start,'active_gb':mx.get_active_memory()/1e9,'peak_gb':mx.get_peak_memory()/1e9,'cache_gb':mx.get_cache_memory()/1e9,'prompt_tokens':tutor.llm.last_prompt_tokens,'reused_tokens':tutor.llm.last_reused,**tutor.last_metrics})
    path=args.output or Path(f'benchmark_{args.model}_{tutor.profile["target_language"]}.json')
    path.write_text(json.dumps({'model':args.model,'language':tutor.profile['target_language'],'text_only':args.text_only,'audio_input':args.audio_input,'results':rows},ensure_ascii=False,indent=2)+'\n')
    print('Saved:',path,'(quality requires manual review; no automatic accuracy score)')


def main():
    p=parser();args=p.parse_args()
    if args.command=='voices':
        for path in sorted(Config().voices.glob('*.wav')):print(path.stem)
        return
    if args.command=='profiles':
        storage=Storage(args.db)
        try:
            if args.action=='create':
                if not args.name or not args.name.strip():p.error('profiles create requires --name')
                if any(r['name']==args.name.strip() for r in storage.list_profiles()):p.error('Profile already exists')
                print(dict(storage.get_or_create_profile(args.name,args.language,args.level)))
            else:
                for row in storage.list_profiles():print(row['name'],row['target_language'],row['level'],row['voice'])
        finally:storage.close()
        return
    if args.command=='course':
        from .tutor.curriculum import Curriculum
        from .tutor.lesson import LessonEngine
        storage=Storage(args.db)
        try:
            profile=next((r for r in storage.list_profiles() if r['name']==args.profile),None)
            if profile is None:p.error('Unknown profile')
            path=Config().knowledge
            lesson=LessonEngine(storage,profile,Curriculum(path.parent/'curriculum',path), defer_audio=os.environ.get('AI_TUTOR_PEDAGOGY') == '1')
            print(json.dumps(lesson.status() if args.action=='status' else lesson.map(),ensure_ascii=False,indent=2))
        finally:storage.close()
        return
    if args.provider not in ('local','deepseek') or args.deepseek_model not in ('deepseek-flash','deepseek-v4-pro'):p.error('Invalid LLM provider or DeepSeek model')
    if args.command=='benchmark' and args.provider!='local':p.error('Existing model benchmark is local only; use chat for cloud mode')
    if args.board_debug and not args.board:p.error('--board-debug requires --board')
    if args.command=='call' and (args.text_only or args.no_play):p.error('call requires playback')
    if args.command=='benchmark' and args.audio_input and args.text_only:p.error('--audio-input requires TTS')
    if args.context_tokens is None:args.context_tokens=8192 if args.command!='benchmark' and args.mode=='free' else Config().context_tokens
    if args.context_tokens<1024:p.error('--context-tokens must be >= 1024')
    if args.max_tokens is not None and args.max_tokens<64:p.error('--max-tokens must be >= 64')
    if args.voice and not args.text_only and args.voice not in {path.stem for path in Config().voices.glob('*.wav')}:
        p.error('Unknown voice; use ai-tutor voices')
    # Model downloads are explicit, not performed during an ordinary chat.
    os.environ.setdefault('HF_HUB_OFFLINE','1')
    os.environ.setdefault('TRANSFORMERS_OFFLINE','1')
    config=replace(Config(),model=args.model,provider=args.provider,deepseek_model=args.deepseek_model,deepseek_budget_usd=args.deepseek_budget_usd,context_tokens=args.context_tokens,max_tokens=args.max_tokens or (768 if args.board else Config().max_tokens),steps=args.steps,db=args.db,compile_tts=not args.no_compile,reference_cache=not args.no_reference_cache)
    tmp=tempfile.TemporaryDirectory() if args.command=='benchmark' else None
    if tmp:args.no_play=True
    storage=Storage(Path(tmp.name)/'benchmark.db' if tmp else config.db)
    try:
        profile=storage.get_or_create_profile(args.profile,args.language,args.level,args.voice)
        tutor=create_tutor(args,storage,profile,config)
        print(f'Profile: {profile["name"]} | {profile["target_language"]} {profile["level"]} | model {config.deepseek_model if config.provider == "deepseek" else args.model}')
        if args.command=='chat':text_loop(tutor)
        elif args.command=='call':call_loop(tutor,config,args.device)
        else:benchmark(tutor,args)
    except (KeyboardInterrupt,EOFError):print('\nЗавершение работы.')
    finally:
        storage.close()
        if tmp:tmp.cleanup()
