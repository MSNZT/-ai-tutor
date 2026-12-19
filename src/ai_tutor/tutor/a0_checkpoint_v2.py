"""Internal A0 oral checkpoint: unseen combinations of familiar material.

Not a CEFR examination. The authored rubric and thresholds are provisional.
Every row is a distinct sample, not a transfer or FSRS observation.
"""
PREFIX='en.pilot.goal.'
# goal, listening audio, listening rubric, speaking scene, speaking audio, speaking rubric
ROWS=(
    ('name-answer','Hello! I’m Alex. What’s your name?','Understands that Alex asks the learner’s name.',
     'Ты встретил нового человека. Представься.','Hi! What’s your name?','Communicates a name in English, natural short response accepted.'),
    ('repeat-request','Hi! Again, please.','Understands the request for repetition.',
     'Ты не расслышал собеседника. Попроси повторить.','Hi! What’s your name?','Requests repetition in English; treat the roleplay request as an answer.'),
    ('phone-number','My phone number is seven, zero, two, five.','Identifies 7025 in order.',
     'Назови вымышленный номер 3068.','What’s your phone number?','Communicates 3068 in English.'),
    ('residence','I’m from Spain. I live in Berlin.','Identifies Spain as origin and Berlin as residence.',
     'Представь, что живёшь в Мадриде. Ответь.','Where do you live?','Communicates living in Madrid in English.'),
    ('family-have','I have two sisters. I have a brother.','Identifies two sisters and one brother.',
     'Расскажи о вымышленной семье: у тебя две сестры.','','Communicates having two sisters in English.'),
    ('object-colour','A white bag. A red pen.','Identifies a white bag and red pen.',
     'Назови синюю сумку и чёрную ручку.','','Names both objects and colours.'),
    ('drink-offer','Would you like milk?','Understands offer of milk.',
     'Тебе предлагают воду. Вежливо согласись.','Would you like water?','Accepts water politely in English.'),
    ('request-drink','Can I have some coffee, please?','Understands request for coffee.',
     'В гостях попроси молока.','','Requests milk politely in English.'),
    ('appointment','See you on Tuesday at six.','Identifies Tuesday at six.',
     'Договорись о встрече в субботу в девять.','','Communicates Saturday at nine in English.'),
    ('price','It’s eight euros.','Identifies eight euros.',
     'Узнай стоимость напитка.','','Asks the price in English.'),
)
PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
           for name,heard,lr,scene,spoken,sr in ROWS
           for kind,scene,audio,rubric in (
               ('listening','Послушай и передай смысл. Можно по-русски.',heard,lr),
               ('speaking',scene,spoken,sr)))
ANCHORS=tuple(PREFIX+n for n in ('name-answer','phone-number','family-have','request-drink','appointment'))
def context(goal,kind):
    return f'{goal}:checkpoint:a0:{kind}'
