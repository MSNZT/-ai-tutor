"""Reviewed seed translations for the material actually presented in V2.

Saving a card is exposure only; do not create recognition/production grades
from a goal-level oral observation. Existing FSRS schedules new cards itself.
"""
PREFIX='en.pilot.goal.'
CARDS={
    'greet': [('Hello','Привет; здравствуйте'),('Hi','Привет (неформально)')],
    'name-answer': [('I’m …','Я … (представление)'),('What’s your name?','Как тебя зовут?')],
    'farewell': [('Bye','Пока')],
    'how-are-you': [('How are you?','Как дела?'),('Good, thanks.','Хорошо, спасибо.'),('I’m fine.','У меня всё хорошо.')],
    'reciprocal': [('And you?','А у тебя?')],
    'repeat-request': [('Sorry?','Прости, что? (просьба повторить)'),('Again, please.','Ещё раз, пожалуйста.')],
    'not-understood': [('I don’t understand.','Я не понимаю.')],
    'thanks': [('Thank you','Спасибо'),('Thanks','Спасибо (разговорное)')],
    'name-ask': [('My name is …','Меня зовут …'),('What’s your name?','Как тебя зовут?')],
    'nice-to-meet': [('Nice to meet you.','Приятно познакомиться.'),('Nice to meet you, too.','Мне тоже приятно познакомиться.')],
    'close-variant': [('See you!','Увидимся!')],
    'digits-0-5': list(zip('zero one two three four five'.split(),map(str,range(6)))),
    'digits-6-10': list(zip('six seven eight nine ten'.split(),map(str,range(6,11)))),
    'teens': list(zip('eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(),map(str,range(11,20)))),
    'tens': list(zip(['twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety','one hundred'],map(str,range(20,101,10)))),
    'compound-numbers': [('twenty-one','21'),('thirty-five','35'),('ninety-nine','99')],
    'age': [('How old are you?','Сколько тебе лет?'),('I’m twenty.','Мне двадцать лет.')],
    'spell-request': [('How do you spell it?','Как это пишется по буквам?')],
    'origin': [('I’m from …','Я из …'),('Where are you from?','Откуда ты?'),('Spain','Испания'),('Germany','Германия'),('Russia','Россия')],
    'residence': [('I live in …','Я живу в …'),('Where do you live?','Где ты живёшь?')],
    'occupation': [('I’m a student.','Я студент / студентка.'),('I work.','Я работаю.')],
    'occupation-question': [('Are you a student?','Ты студент / студентка?'),('Yes, I am.','Да.'),('No, I’m not.','Нет.')]
}
# Alphabet names are phonetic/listening material, not translation cards.
# The spelling goal uses existing letters and the already introduced request.
for name in ('alphabet-a-g','alphabet-h-p','alphabet-q-z','spelling'):
    CARDS[name]=[]

from .a0_extension_v2 import DATA as A0_EXTENSION
CARDS.update(A0_EXTENSION['vocabulary'])
from .a1_opening_v2 import DATA as A1_OPENING
CARDS.update(A1_OPENING['vocabulary'])
from .a2_opening_v2 import DATA as A2_OPENING
CARDS.update(A2_OPENING['vocabulary'])
from .b1_opening_v2 import DATA as B1_OPENING
CARDS.update(B1_OPENING['vocabulary'])
from .b2_opening_v2 import DATA as B2_OPENING
CARDS.update(B2_OPENING['vocabulary'])
from .c1_opening_v2 import DATA as C1_OPENING
CARDS.update(C1_OPENING['vocabulary'])

def save_introduced(vocabulary, goal_id):
    if not goal_id.startswith(PREFIX):
        raise ValueError('Unknown V2 vocabulary goal')
    for text,translation in CARDS[goal_id[len(PREFIX):]]:
        kind='pattern' if '…' in text else 'expression' if ' ' in text or text.endswith('?') else 'word'
        vocabulary.add(text,kind=kind,level='C1' if goal_id in C1_OPENING['material'] else 'B2' if goal_id in B2_OPENING['material'] else 'B1' if goal_id in B1_OPENING['material'] else 'A2' if goal_id in A2_OPENING['material'] else 'A1' if goal_id in A1_OPENING['material'] else 'A0',translation=translation)
