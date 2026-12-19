"""Synchronous half-duplex V2 voice loop, with injected I/O for portable tests.

The adapter must return from speak only when playback has finished and from
listen with a transcript or None. No recording starts during playback.
Failures stop the session; the selected provider is never silently replaced.
The caller owns model and storage lifetimes.
"""
from time import monotonic

from ..inference.provider import ProviderUnavailable
from .session_v2 import MATERIAL


class AudioFailure(RuntimeError):
    pass


def run_voice_session(session,io,*,confirm=False,minutes=15,read=input,write=print,clock=monotonic):
    if minutes<=0:
        raise ValueError('Invalid session duration')
    # Exceptions in I/O are deliberately not classified as silence or
    # model assessment errors. Never announce an unseen answer as delivered.
    def speak(text):
        if not text:
            return
        try:
            io.speak(text)
        except Exception as exc:
            raise AudioFailure('playback') from exc

    def listen():
        try:
            text=io.listen()
        except Exception as exc:
            raise AudioFailure('recording_or_recognition') from exc
        if text is None:
            return None
        if not isinstance(text,str):
            raise AudioFailure('invalid_transcript')
        return text.strip() or None

    def show_notes(report):
        for note in report['notes']:
            write('Фраза ученика:',note['quote'])
            write('Разбор:',note['feedback'])
            speak(note['feedback'])

    def finish_report(state):
        if session.checkpoint:
            session.finish()
            report=session.evidence.checkpoint_report(session.checkpoint_level,session.session)
            write('Итог',session.checkpoint_level,':',report['state'])
            for row in report['results']:
                if not row['success']:
                    write(session.evidence.pilot.goals[row['goal']]['outcome'],row['modality'],row['result'])
            if session.checkpoint_level=='C1' and report['passed']:
                speak('Ты завершил внутреннюю программу курса. Это не сертификат C1. Можно продолжать повторение и разговорную практику.')
            else:
                speak('Внутренняя проверка '+session.checkpoint_level+' пройдена.' if report['passed'] else 'Мы сохранили результаты. Вернёмся к навыкам, которым нужна практика.')
        elif session.marathon:
            for row in state['marathon_results']:
                write(session.evidence.pilot.goals[row['goal']]['outcome'],row['modality'],row['assessment'],row['support'])
            report=state['practice_report']
            write('Самостоятельно:',report['independent'],'с поддержкой:',report['supported'],'затруднения:',report['difficulty'],'без оценки:',report['unassessed'],'пропущено:',report['skipped'])
            show_notes(report)
            speak('Марафон завершён. Мы сохранили наблюдения. Вернёмся к затруднениям на следующем занятии.')
        else:
            speak('На сегодня закончим. Мы сохранили результаты и вернёмся к тому, что ещё нужно повторить.')

    def tiles(task,state):
        activity=state.get('listening_tiles')
        if not activity:
            return state
        while not activity['solved']:
            if time_due():
                return state
            words=activity['items']
            write('  '.join(f"{i+1}: {w['word']}" for i,w in enumerate(words)))
            choice=read('Порядок номеров через пробел, r — прослушать, q — вернуться к разговору: ').strip()
            if choice=='q':
                break
            if choice=='r':
                speak(session.replay(task.id))
                continue
            try:
                indices=[int(i)-1 for i in choice.split()]
                if any(not 0<=i<len(words) for i in indices):
                    raise ValueError('Неверный номер')
                check=session.submit_listening_tiles(task.id,activity['id'],[words[i]['id'] for i in indices])
            except ValueError:
                write('Неверный порядок или номер. Попробуй снова.')
                continue
            state=check['state']
            activity=state['listening_tiles']
            speak(check['reply'])
        return state

    started=clock()
    def time_due():
        return not session.marathon and not session.checkpoint and clock()-started>=minutes*60

    reason='complete'
    try:
        greeting='Привет! Продолжим английский. Если что-то непонятно, спрашивай.'
        if session.checkpoint:
            greeting='Проверим, как ты используешь знакомый материал в новых ситуациях. Можно повторить реплику, пропустить вопрос или остановиться.'
        elif session.marathon:
            greeting='Начинаем практику только знакомых тем. '
            if session.marathon_mode=='speaking_marathon':
                greeting+=session.evidence.pilot.marathons[session.marathon_id]['scenario']+' '
            else:
                greeting+='Слушай реплики, отвечай по ситуации. Если попрошу объяснить смысл, можно по-русски. '
            greeting+='Если нужна помощь, попроси её.'
        speak(greeting)
        state=session.next()
        silence_count=0
        consecutive_errors=0
        rejected=0
        reviewed=set()
        while True:
            stage=state['stage']
            practice=state.get('practice_report')
            if practice and not session.marathon and not session.checkpoint and practice.get('conversation') not in reviewed:
                reviewed.add(practice['conversation'])
                show_notes(practice)
            if stage=='finished':
                reason='learner_stop'
                break
            if stage=='complete_or_deferred':
                finish_report(state)
                break
            if time_due():
                reason='time_limit'
                speak('На сегодня достаточно. Продолжим с сохранённых результатов в следующий раз.')
                break
            if stage=='paused':
                choice=read('Enter — продолжить, /stop — закончить: ').strip().lower()
                if choice=='/stop':
                    reason='learner_stop'
                    break
                state=session.resume()
                silence_count=0
                continue
            if stage=='introduce':
                goal=state['goal']
                speak(MATERIAL[goal]['model'])
                state=session.intro_delivered(goal)
                continue
            if stage=='between':
                state=session.next()
                continue
            if stage!='dialogue' or not session.task:
                raise RuntimeError('Unexpected voice session state')
            task=session.task
            if not session.delivered:
                speak(task.scene)
                speak(task.audio)
                session.task_delivered(task.id)
            if time_due():
                reason='time_limit'
                break
            write('Слушаю…')
            text=listen()
            if not text:
                silence_count+=1
                if silence_count==2 and (session.marathon or state.get('conversation')) and not task.audio and task.kind=='speaking':
                    # This is only a generic invitation, not disclosure of
                    # content; don't make the eventual answer assisted.
                    speak('Попробуй ответить своими словами. Если нужна помощь, попроси её.')
                if silence_count>=5:
                    reason='silence'
                    speak('Не слышу ответа. Остановимся, чтобы не ждать бесконечно. Результаты сохранены.')
                    break
                continue
            silence_count=0
            confirmed=False
            if confirm:
                write('Распознано:',text)
                choice=read('Enter — верно, n — повторить запись, /tiles — собрать фразу, /stop — закончить: ').strip().lower()
                if choice=='/stop':
                    reason='learner_stop'
                    break
                if choice=='/tiles':
                    text='/tiles'
                elif choice:
                    rejected+=1
                    if rejected>=5:
                        reason='recognition_rejected'
                        speak('Не получается подтвердить распознавание. Остановимся без оценки этих ответов.')
                        break
                    continue
                else:
                    confirmed=True
            rejected=0
            try:
                result=session.submit(task.id,text,confirmed=confirmed)
            except ProviderUnavailable:
                reason='provider_unavailable'
                write('Выбранная модель недоступна. Прогресс сохранён; автоматического переключения нет.')
                break
            except ValueError:
                # Avoid raw provider exception text (it may contain request
                # data). A rejected model response must not cause a new task.
                consecutive_errors+=1
                write('Реплика не оценена.')
                if consecutive_errors>=3:
                    reason='invalid_responses'
                    speak('Не удалось обработать несколько реплик. Остановимся без оценки этих ответов.')
                    break
                speak('Не удалось обработать ответ. Попробуй ещё раз.')
                continue
            consecutive_errors=0
            speak(result['reply'])
            speak(result.get('audio'))
            state=result['state']
            if result['intent']=='tiles':
                state=tiles(task,state)
            if not confirm and result['intent']=='answer':
                reason='demo'
                write('Ответ обработан без оценки. Для продолжения курса запусти --confirm.')
                break
    except AudioFailure as exc:
        reason='audio_error'
        write('Ошибка голосового компонента:',str(exc),'. Занятие остановлено.')
    except (KeyboardInterrupt,EOFError):
        reason='interrupted'
        write('Занятие остановлено.')
    finally:
        session.finish()
    return {'reason':reason,'turn_count':session.turn_count,'session_id':session.session}
