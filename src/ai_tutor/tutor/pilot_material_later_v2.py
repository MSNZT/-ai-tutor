"""Remaining opening-cluster A0 material. All content is authored, not generated.

Two immediate contexts for number/letter groups cover disjoint subsets of the
introduced inventory. A full, ordered response is required for each subset;
the delayed probe samples retention and is not proof of every item retained.
Audio and STT must still be validated on the target Mac.
"""
from .pilot_material_v2 import PREFIX, _separate

def _group(title, items, labels, splits, delayed):
    """Groups contain explicit English models and exact ordered assessment keys."""
    groups=[list(x) for x in splits]+[list(delayed)]
    assert set(groups[0]+groups[1])==set(range(len(items)))
    samples=[', '.join(items[i] for i in g) for g in groups]
    expected=[', '.join(labels[i] for i in g) for g in groups]
    listening=[f'Full sequence in order: {v}. Accept Arabic numerals or equivalent spoken names in Russian/English. For letters accept the corresponding written Latin letters or unambiguous letter names. Partial sequence is not success.' for v in expected]
    speaking=[f'All elements in order in English: {samples[i]}. Accept equivalent STT digit/letter transcription, not omissions. If recognition cannot distinguish English speech from a Russian answer, mark ungraded. Never infer pronunciation quality.' for i in range(3)]
    result=_separate(
        title+'. Послушай небольшими группами: '+ '; '.join(samples[:2])+'.',
        ' / '.join(items),
        samples,listening,
        ['Назови по-английски по порядку: '+v+'.' for v in expected],
        ['', '', ''],speaking)
    # Override generic meaning question: these are short oral code tasks.
    for row in result['listening']:
        row['scene']='Послушай короткую последовательность. Воспроизведи её по порядку. Можно назвать цифры по-русски или продиктовать буквы.'
    return result

EXTRA_LATER={
    PREFIX+'digits-0-5':_group('Числа от нуля до пяти',
        ['zero','one','two','three','four','five'],['0','1','2','3','4','5'],
        [[0,2,4],[5,1,3]],[3,0,5]),
    PREFIX+'digits-6-10':_group('Числа от шести до десяти',
        ['six','seven','eight','nine','ten'],['6','7','8','9','10'],
        [[0,2,4],[3,1]],[1,4,0]),
    PREFIX+'teens':_group('Числа от одиннадцати до девятнадцати',
        ['eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen'],
        [str(n) for n in range(11,20)],[[0,2,4,6,8],[7,1,5,3]],[2,5,8]),
    PREFIX+'tens':_group('Десятки. Обрати внимание на отличие thirteen и thirty',
        ['twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety','one hundred'],
        ['20','30','40','50','60','70','80','90','100'],[[0,2,4,6,8],[7,1,5,3]],[1,6,8]),
    PREFIX+'alphabet-a-g':_group('Названия английских букв от A до G',
        list('ABCDEFG'),list('ABCDEFG'),[[0,2,4,6],[1,3,5]],[4,0,1]),
    PREFIX+'alphabet-h-p':_group('Названия английских букв от H до P',
        list('HIJKLMNOP'),list('HIJKLMNOP'),[[0,2,4,6,8],[1,3,5,7]],[1,4,8]),
    PREFIX+'alphabet-q-z':_group('Названия английских букв от Q до Z. Z может называться zed или zee',
        list('QRSTUVWXYZ'),list('QRSTUVWXYZ'),[[0,2,4,6,8],[1,3,5,7,9]],[0,6,9]),
    PREFIX+'compound-numbers':_separate(
        'Соедини десятки и единицы. Twenty-one — двадцать один. Thirty-five — тридцать пять. Ninety-nine — девяносто девять.',
        'twenty-one — 21 / thirty-five — 35 / ninety-nine — 99',
        ['twenty-one, forty-six','thirty-five, ninety-nine','seventy-two, sixty-four'],
        ['Understands both numbers 21 and 46 in order.','Understands both numbers 35 and 99 in order.','Understands both numbers 72 and 64 in order.'],
        ['Назови по-английски 42 и 67.','Назови по-английски 38 и 91.','Назови по-английски 56 и 83.'],
        ['','',''],
        ['English numbers 42 and 67 in order.','English numbers 38 and 91 in order.','English numbers 56 and 83 in order.']),
    PREFIX+'age':_separate(
        'How old are you? — Сколько тебе лет? Можно ответить I’m twenty, если тебе двадцать. Можно использовать вымышленный возраст.',
        'How old are you? — Сколько тебе лет? / I’m twenty. — Мне двадцать.',
        ['How old are you? I’m nineteen.','I’m thirty.','I’m twenty-five.'],
        ['Understands the question about age and identifies nineteen.','Identifies the spoken age thirty.','Identifies the spoken age twenty-five.'],
        ['Представь, что тебе 24 года. Ответь собеседнику.','Узнай возраст нового собеседника.','Представь, что тебе 32 года. Ответь.'],
        ['How old are you?','Hi!','How old are you?'],
        ['Communicates age 24 in English; short answer acceptable.','Asks the interlocutor’s age in English.','Communicates age 32 in English.']),
    PREFIX+'spell-request':_separate(
        'Если нужно узнать, как пишется имя, спроси How do you spell it? — Как это пишется по буквам?',
        'How do you spell it? — Как это пишется по буквам?',
        ['How do you spell it?','Hi! How do you spell it?','How do you spell it?'],
        'Understands the request for spelling, not for the name itself.',
        ['Ты услышал имя, но не знаешь, как оно пишется. Спроси.','Тебе нужно узнать написание имени нового человека.','Уточни написание имени по буквам.'],
        ['I’m Sam.','I’m Alex.','I’m Daniel.'],
        'Asks for the spelling of the name in English; natural equivalent accepted.'),
    PREFIX+'spelling':_separate(
        'Теперь соединяем знакомые буквы в имена. Sam пишется S, A, M. Alex — A, L, E, X. Послушай и попробуй продиктовать буквы.',
        'Sam: S–A–M / Alex: A–L–E–X',
        ['S, A, M','A, L, E, X','T, O, M'],
        ['Identifies S A M or Sam.','Identifies A L E X or Alex.','Identifies T O M or Tom.'],
        ['Продиктуй по буквам вымышленное имя Max: M, A, X.','Продиктуй имя Ben: B, E, N.','Продиктуй имя Kim: K, I, M.'],
        ['How do you spell it?','How do you spell it?','How do you spell it?'],
        ['Produces the ordered letter names M A X.','Produces the ordered letter names B E N.','Produces the ordered letter names K I M.']),
    PREFIX+'origin':_separate(
        'I’m from Spain — я из Испании. I’m from Germany — я из Германии. Russia — Россия. Where are you from? — Откуда ты?',
        'Where are you from? / I’m from …',
        ['I’m from Spain.','I’m from Germany.','Where are you from?'],
        ['Identifies Spain as country of origin.','Identifies Germany as country of origin.','Understands the question about origin.'],
        ['Представь, что ты из России. Ответь.','Узнай, откуда собеседник.','Представь, что ты из Испании. Ответь.'],
        ['Where are you from?','Hi!','Where are you from?'],
        ['Says they are from Russia in understandable English.','Asks where the interlocutor is from.','Says they are from Spain in understandable English.']),
    PREFIX+'residence':_separate(
        'I live in Berlin — я живу в Берлине. Where do you live? — Где ты живёшь? Не путай место проживания с тем, откуда человек родом.',
        'Where do you live? / I live in …',
        ['I live in Berlin.','Where do you live?','I live in Madrid.'],
        ['Understands Berlin as place of residence.','Understands the question about residence.','Understands Madrid as place of residence.'],
        ['Представь, что живёшь в Берлине. Ответь.','Узнай, где живёт собеседник.','Представь, что живёшь в Мадриде. Ответь.'],
        ['Where do you live?','Hi!','Where do you live?'],
        ['Says they live in Berlin in English.','Asks where the interlocutor lives.','Says they live in Madrid in English.']),
    PREFIX+'occupation':_separate(
        'I’m a student — я студент или студентка. I work — я работаю. Слово a здесь часть выражения a student.',
        'I’m a student. / I work.',
        ['I’m a student.','I work.','I’m a student.'],
        ['Understands that the person is a student.','Understands that the person works.','Understands that the person is a student.'],
        ['Представь, что ты студент. Скажи об этом.','Представь, что работаешь. Скажи об этом.','Сообщи собеседнику, что ты студент.'],
        ['','',''],
        ['Communicates being a student in English.','Communicates working in English.','Communicates being a student in English.']),
    PREFIX+'occupation-question':_separate(
        'Are you a student? — Ты студент? Можно сказать Yes, I am — да, или No, I’m not — нет. Короткие Yes и No в разговоре тоже подходят.',
        'Are you a student? / Yes, I am. / No, I’m not.',
        ['Are you a student?','No, I’m not.','Yes, I am.'],
        ['Understands the question about student status.','Understands a negative answer to the known question about student status.','Understands a positive answer to the known question about student status.'],
        ['Представь, что ты студент. Ответь.','Спроси собеседника, студент ли он.','Представь, что не студент. Ответь.'],
        ['Are you a student?','Hi!','Are you a student?'],
        ['Affirms student status in English.','Asks if the interlocutor is a student in English.','Denies student status in English.'])
}
# All questions are fixed to the specifically allowed topics.
MARATHON_02=(
    ('greet','Hello!','Appropriate greeting.',''),
    ('name-ask','','Ask the interlocutor’s name in English.','I’m Alex.'),
    ('name-answer','What’s your name?','An intelligible name or introduction.',''),
    ('origin','Where are you from?','An understandable answer about country of origin.',''),
    ('residence','Where do you live?','An understandable answer about place of residence.',''),
    ('age','How old are you?','An intelligible age in English; fictional information welcome.',''),
    ('occupation-question','Are you a student?','Appropriate yes/no response, possibly elaborated.',''),
    ('farewell','Bye!','Appropriate farewell.','')
)
