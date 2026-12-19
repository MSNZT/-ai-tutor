"""Authored lexical transfer prompts, independent of course mastery.

Keys are exact saved goal and expression. Each entry contains an English
utterance containing the target expression, a situation requiring the
target, and optional whole-answer variants for the same lexical meaning.
No substring matching of arbitrary sentences.
"""
from .dictionary import key

# (goal suffix, expression, listening sentence, speaking situation,
#  optional English interlocutor cue, accepted English, accepted Russian).
ROWS=(
 ('farewell','Bye','I have to go. Bye!','Ты уходишь после встречи. Скажи короткое неформальное прощание.','',('Bye!',),('До свидания','Пока')),
 ('thanks','Thank you','Oh, thank you!','Тебе передали воду. Поблагодари по-английски.','Here you are.',('Thank you very much','Thank you!'),('Спасибо большое','Благодарю')),
 ('close-variant','See you!','I have to go now. See you!','Ты ещё увидишь этого человека. Попрощайся со значением «увидимся».','',('See you later',),('Увидимся','До встречи')),
 ('how-are-you','How are you?','Hi, Alex! How are you?','Ты встретил знакомого. Поинтересуйся, как у него дела.','Hi!',(),('Как ты','Как поживаешь')),
 ('family-intro','mother','This is my mother.','Ты показываешь фотографию мамы. Назови её по-английски.','',('My mother','This is my mother','My mom'),('Мать','Моя мама')),
 ('object-name','book','Look, a book.','Ты показываешь книгу. Назови предмет по-английски.','',('A book','This is a book'),('Книжка','Книга')),
 ('routine-morning','wake up','Every morning, I wake up.','Будильник звонит, и ты просыпаешься. Назови это действие по-английски.','',('I wake up','To wake up'),()),
 ('routine-morning','have breakfast','At seven, I have breakfast.','Утром ты ешь первый приём пищи. Назови это действие по-английски.','',('I have breakfast','To have breakfast'),('Есть завтрак','Завтракать')),
 ('routine-frequency','every day','I go there every day.','Ты ходишь туда ежедневно. Назови периодичность по-английски.','',(),('Ежедневно',)),
 ('home-rooms','kitchen','We eat in the kitchen.','Ты показываешь комнату, где готовят еду. Назови её по-английски.','',('The kitchen','A kitchen'),()),
 ('travel-airport','boarding pass','Please show your boarding pass.','В аэропорту у тебя просят документ для посадки на самолёт. Назови этот документ по-английски.','',('My boarding pass','A boarding pass','The boarding pass'),()),
 ('travel-airport','luggage','Where is your luggage?','Ты говоришь о своих чемоданах как о багаже. Назови это по-английски.','',('My luggage','The luggage'),()),
 ('travel-delay','refund','I would like a refund.','Поездку отменили. Назови по-английски то, что хочешь получить обратно за билет.','',('A refund','I want a refund','I would like a refund'),('Возмещение денег','Возврат средств')),
 ('story-sequence','in the end','We found a solution in the end.','Ты рассказываешь, чем история в итоге закончилась. Назови знакомое выражение из трёх слов со значением «в конце концов».','',(),('В итоге','В конечном счёте')),
 ('narrative-detail','meanwhile','She was waiting. Meanwhile, I called Sam.','Ты связываешь два события, происходящих одновременно. Назови знакомое наречие со значением «тем временем».','',(),('В это время',)),
 ('interview-achievement','on time','The team finished on time.','Проект был завершён к назначенному сроку. Назови знакомое выражение из двух слов.','',(),('В срок','Своевременно')),
 ('relationships-feelings','get along','They usually get along.','Ты описываешь хорошие отношения с коллегой. Вспомни знакомый фразовый глагол со значением «ладить».','',('We get along','I get along with my colleague'),('Хорошо ладить','Ладить друг с другом')),
 ('work-progress','workload','We need to reduce the workload.','Коллега перегружен задачами. Назови по-английски рабочую нагрузку.','',('The workload','My workload'),('Нагрузка на работе',)),
 ('professional-scope','dependency','There is one critical dependency.','Проект зависит от другой команды. Назови существительное, обозначающее такую зависимость.','',('A dependency','A critical dependency'),()),
 ('negotiation-confirm','subject to approval','The agreement is subject to approval.','Ты уточняешь, что договорённость вступит в силу только после одобрения. Назови знакомое выражение из трёх слов.','',(),('При условии согласования','Зависит от одобрения')),
 ('discussion-counterargument','nevertheless','Nevertheless, we should consider the risk.','Ты признаёшь довод, но всё равно предлагаешь учитывать риск. Назови знакомое связующее слово со значением «тем не менее».','',(),('Однако','Несмотря на это')),
 ('discussion-qualify','to some extent','I agree to some extent.','Ты согласен с утверждением лишь в некоторой степени. Назови знакомое выражение из трёх слов.','',('I agree to some extent',),('Отчасти','В какой-то мере')),
 ('argument-refute','false dilemma','That argument presents a false dilemma.','Собеседник предлагает только два варианта, хотя есть и другие. Назови эту логическую ошибку по-английски.','',('A false dilemma','This is a false dilemma'),()),
 ('precision-stance','substantiate','Can you substantiate that claim?','Ты просишь подкрепить утверждение доказательствами. Назови знакомый английский глагол.','',('To substantiate',),('Обосновать','Подкреплять доказательствами')),
 ('register-reframe','concise','Please keep the summary concise.','Ты редактируешь длинное резюме и хочешь сделать его кратким. Назови знакомое прилагательное.','',(),('Лаконичный','Краткий')),
 ('argument-premises','caveat','There is an important caveat.','Ты добавляешь существенное ограничение к своему выводу. Назови знакомое английское существительное со значением «оговорка».','',('A caveat','An important caveat'),('Предостережение','Важная оговорка')),
)

# For recognition, specify a location in the utterance without showing
# the English word or its meaning.
BANK={(goal,key(word).rstrip('.!?')):(listening,scene,cue,en,ru)
      for goal,word,listening,scene,cue,en,ru in ROWS if listening}

def context_for(goal,word,skill):
    row=BANK.get((goal,key(word).rstrip('.!?')))
    if not row:
        return None
    listening,scene,cue,en,ru=row
    if skill=='recognition':
        target=key(word).rstrip('.!?')
        n=len(target.split())
        if key(listening).rstrip('.!?').endswith(target):
            question=('Что означает последнее слово?' if n==1 else
                      f'Что означает выражение в конце реплики, из {n} слов?')
        elif goal=='narrative-detail' and target=='meanwhile':
            question='Что означает первое слово второго предложения?'
        elif goal=='discussion-counterargument' and target=='nevertheless':
            question='Что означает первое слово реплики?'
        elif goal=='precision-stance' and target=='substantiate':
            question='Что означает основной глагол в вопросе?'
        else:
            return None
        return {'scene':'Послушай знакомую лексику в контексте. '+question+' Ответь по-русски.',
                'audio':listening,'variants':list(ru)}
    return {'scene':scene,'audio':cue,'variants':list(en)}
