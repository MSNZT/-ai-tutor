"""Deterministic lifecycle initiative. No model calls, no fabricated user turns."""
class Initiative:
    def __init__(self,tutor,emit):
        self.tutor,self.emit=tutor,emit

    def offer(self):
        t=self.tutor
        if t.controls.paused or t.controls.draft is not None or t._board_turn is not None:
            return None
        if t.profile['target_language']!='en':return None
        if t.conversation_practice and t.conversation_practice.active():return None
        prepare=None
        current=None
        offer=False
        if t.mode=='free':
            if t.storage.count_turns(t.conversation_id):return None
            key='free:welcome'
            text='Привет! О чём сегодня поговорим? Можно отвечать по-русски, по-английски или смешивать оба языка.'
        else:
            if not t.exercises or t.exercises.pending():return None
            current=t.lesson.status()['current']
            if not current:
                key='study:complete'
                if t.lesson.audio_deferred():
                    text='Текстовая программа завершена. Задания на аудирование и произношение ещё предстоит пройти. Пока можно повторить изученное или потренировать диалог.'
                else:
                    text='Все доступные уроки пройдены. Можно повторить изученное или поговорить по-английски.'
            else:
                bid,phase=current['id'],current['phase']
                key=f'study:{bid}:{phase}'
                pilot=t.exercises.pedagogy;acq=t.exercises.acquisition
                if phase=='intro' and pilot and pilot.supports(bid):
                    text=t.exercises.lesson_explanation(bid,phase)
                    if t.conversation_practice and t.conversation_practice.eligible(introducing=bid):
                        text=text.replace('Готов к первому заданию по уроку?', 'Можно также разыграть короткий диалог. Готов к первому заданию по уроку?')
                    offer=True
                    if acq:prepare=lambda:acq.introduce_locked(bid)
                elif phase=='intro':
                    block=t.lesson.curriculum.get(bid)
                    text=f'Продолжим английский! Следующий урок — «{block.title}». Цель: {block.goal} Можем разобрать примеры, а затем перейти к практике.'
                elif phase=='practice':
                    offer=True
                    text=f'Продолжим «{current["title"]}». Потренируем понимание материала. Если что-то непонятно, спроси меня. Готов к следующему заданию по уроку?'
                else:
                    offer=True
                    text=f'Теперь проверим самостоятельное применение материала урока «{current["title"]}». Попробуй без подсказок. Готов к проверочному заданию?'
        turn=t.storage.save_initiative(t.conversation_id,key,text,prepare)
        if turn is None:return None
        self.emit({'event':'text','text':text})
        if offer and current and t.confirm_course_exercise and t._can_request_exercise():
            t.course_offer={'conversation_id':t.conversation_id,'turn_index':t.storage.count_turns(t.conversation_id),
                            'block_id':current['id'],'title':current['title'],'kind':'auto' if t.exercises.adaptive else 'choice'}
            t._board_emit('course_offer',t.course_offer)
        return text
