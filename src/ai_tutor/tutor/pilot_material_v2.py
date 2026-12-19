"""Authored material for the first four V2 pilot lessons.

Separate listening and speaking probes where understanding cannot be inferred
from an utterance. Russian cues for listening do not reveal the audio meaning.
These scripts require pedagogical and acoustic QA before production.
"""
PREFIX='en.pilot.goal.'

# Each triple: two immediate transfer contexts and a delayed retrieval probe.
# Listening stimuli never expose the answer via the Russian instructions.
# A speaking probe uses a familiar spoken cue or a Russian situational prompt.
def _rows(scene, samples, rubrics):
    return [{'scene':scene if isinstance(scene,str) else scene[i],
             'audio':sample,'answer':rubrics if isinstance(rubrics,str) else rubrics[i]}
            for i,sample in enumerate(samples)]


def _separate(model,board,listen,listen_rubric,speak_scene,speak_audio,speak_rubric):
    return {'model':model,'board':board,
            'listening':_rows('Послушай реплику. Расскажи, что понял, можно по-русски.',listen,listen_rubric),
            'speaking':_rows(speak_scene,speak_audio,speak_rubric)}


EXTRA={
PREFIX+'how-are-you': _separate(
    'После приветствия часто спрашивают How are you? — Как дела? Good, thanks означает «Хорошо, спасибо». I’m fine — «У меня всё хорошо». ',
    'How are you? — Как дела? / Good, thanks. — Хорошо, спасибо. / I’m fine. — У меня всё хорошо.',
    ['How are you?','Hi! How are you?','Hello! How are you?'],
    'Understands the question about how the person is doing; Russian meaning accepted.',
    ['Ответь собеседнику о своём самочувствии.','Ты встретил знакомого. Ответь ему.','Новая встреча. Ответь на вопрос.'],
    ['How are you?','Hi! How are you?','Hello! How are you?'],
    'Suitable English response about wellbeing; Good, Fine, I’m okay, Not bad etc. No exact wording required.'),
PREFIX+'reciprocal': _separate(
    'Чтобы вернуть вопрос собеседнику, можно сказать And you? — А у тебя? Например: Good, thanks. And you?',
    'And you? — А у тебя?',
    ['Good, thanks. And you?','I’m fine. And you?','Good. And you?'],
    'Understands that the speaker returns the question; does not need to translate every word.',
    ['Ты уже ответил, что всё хорошо. Теперь спроси, как дела у собеседника.','Встречный вопрос: поинтересуйся самочувствием другого человека.','Ты уже сообщил, как у тебя дела. Теперь верни вопрос собеседнику.'],
    ['', 'Hi! How are you?', ''],
    'Asks about interlocutor wellbeing in English; And you? or How are you? accepted.'),
PREFIX+'repeat-request': _separate(
    'Если не расслышал, можно сказать Sorry? — Простите? Или Again, please. — Ещё раз, пожалуйста. Это просьба повторить, а не ошибка.',
    'Sorry? / Again, please. — Просьба повторить',
    ['Again, please.','Sorry?','Sorry. Again, please.'],
    ['Understands a request to repeat.','Understands that Sorry? with questioning intonation requests clarification or repetition.','Understands a request to repeat.'],
    ['Представь, что не расслышал приветствие. Попроси повторить по-английски.','Ты не расслышал вопрос об имени. Попроси повторить.','В новой встрече не расслышал реплику. Попроси повторить.'],
    ['Hi!','What’s your name?','Hello!'],
    'Requests repetition in English; Again, please, Sorry?, or natural equivalent. In this explicit role it is an answer, not a command to the app.'),
PREFIX+'not-understood': _separate(
    'Если повтор не помог, скажи I don’t understand. — Я не понимаю. Это нормально: собеседник сможет объяснить проще.',
    'I don’t understand. — Я не понимаю.',
    ['I don’t understand.','Sorry. I don’t understand.','I don’t understand, sorry.'],
    'Understands the speaker is saying they do not understand.',
    ['Представь, что реплика непонятна. Сообщи об этом на английском.','Собеседник повторил вопрос, но по сценарию ты всё ещё не понял. Скажи об этом.','В новом разговоре сообщи, что не понимаешь.'],
    ['Hello!','What’s your name?','Hi!'],
    'Signals lack of understanding in English. I don’t understand or a suitable equivalent. Explicitly simulated response, not an app clarification.'),
PREFIX+'thanks': _separate(
    'Когда тебе помогли, можно сказать Thank you — спасибо. В неформальном разговоре часто говорят Thanks.',
    'Thank you. / Thanks. — Спасибо.',
    ['Thank you!','Thanks!','Thank you, Alex.'],
    'Understands gratitude, not greeting or farewell.',
    ['Собеседник помог тебе. Поблагодари его.','Представь, что тебе повторили непонятную реплику. Скажи спасибо.','Тебе оказали небольшую помощь. Отреагируй.'],
    ['', 'Hello!', ''],
    'Expresses gratitude in English; Thanks or Thank you accepted.'),
PREFIX+'name-ask': _separate(
    'Ты уже умеешь отвечать на вопрос об имени. Теперь попробуй сам спросить: What’s your name? — Как тебя зовут? Собеседник может сказать My name is Sam или I’m Sam.',
    'What’s your name? / My name is …',
    ['My name is Sam.','I’m Alex.','My name is Daniel.'],
    ['Identifies the spoken name Sam.','Identifies the spoken name Alex.','Identifies the spoken name Daniel.'],
    ['Ты встретил человека, но не знаешь его имени. Спроси.','Новый собеседник поздоровался, но не представился. Узнай его имя.','Начни знакомство и спроси имя.'],
    ['Hi!','Hello!','Hi!'],
    'Asks for the person’s name in English. A question is the intended answer.'),
PREFIX+'nice-to-meet': _separate(
    'При знакомстве говорят Nice to meet you — приятно познакомиться. Можно ответить Nice to meet you, too — мне тоже приятно.',
    'Nice to meet you. — Приятно познакомиться.',
    ['Nice to meet you!','Nice to meet you, too!','Nice to meet you, Sam.'],
    'Understands the conventional polite expression at an introduction.',
    ['Собеседник представился. Вежливо отреагируй.','Вы обменялись именами. Ответь на его реплику.','Познакомься с новым человеком и отреагируй вежливо.'],
    ['I’m Sam.','Nice to meet you!','I’m Alex.'],
    'Appropriate English reaction at an introduction; Nice to meet you, Nice to meet you too or natural equivalent.'),
PREFIX+'close-variant': _separate(
    'Ещё один распространённый способ попрощаться — See you! Это значит «увидимся». Bye тоже остаётся правильным вариантом.',
    'See you! — Увидимся!',
    ['See you!','Bye!','See you, Alex!'],
    'Understands the expression as a farewell; exact translation not necessary.',
    ['Заверши короткий разговор.','Собеседник прощается. Ответь ему.','Попрощайся после новой встречи.'],
    ['','See you!',''],
    'Appropriate English farewell; See you or previously learned Bye accepted.')
}

# A bounded conversation, not an unrestricted roleplay. No age/city/work
# questions. The learner asks the name before the tutor introduces themself.
MARATHON_01=(
    ('greet','Hi!','An appropriate greeting.',''),
    ('name-ask','','An English question asking the interlocutor’s name.','My name is Sam.'),
    ('name-answer','What’s your name?','An intelligible name or introduction.',''),
    ('how-are-you','How are you?','An appropriate response about wellbeing.',''),
    ('farewell','Bye!','An appropriate farewell.',''),
)
