"""Независимая предварительная проверка чтения и грамматики.

Не присваивает CEFR, не записывает mastery и не использует ответы
из уроков. Результат — консервативная рекомендация стартового маршрута.
"""
LEVELS=("A0","A1","A2","B1","B2","C1")
# Каждый вариант — самостоятельный выбор. Правильный индекс остаётся на Mac.
GROUPS=(
    (
        ("Как ответить на «Hello!»?", ("Bye!","Hi!","Thanks!"),1),
        ("My name is Anna. Что Анна сообщает?",("Свой возраст","Свой город","Своё имя"),2),
        ("Выбери фразу «Я из Москвы».",("I'm from Moscow.","I'm in Moscow.","I like Moscow."),0),
    ),
    (
        ("She ___ coffee every morning.",("drinks","drink","drinking"),0),
        ("Where ___ yesterday?",("you go","do you go","did you go"),2),
        ("The shop closes at six. It's five now. Можно ещё зайти?",("No.","Yes.","It opens at six."),1),
    ),
    (
        ("I've lived here ___ 2020.",("for","since","during"),1),
        ("We missed the bus, ___ we took a taxi.",("although","unless","so"),2),
        ("If it rains tomorrow, we ___.",("stayed home","have stayed home","will stay home"),2),
    ),
    (
        ("By the time I arrived, they ___ dinner.",("have finished","had finished","finish"),1),
        ("Despite being tired, he kept working. Что произошло?",("Он прекратил работу.","Он отдохнул перед работой.","Он продолжил работать."),2),
        ("I'd rather you ___ me before coming.",("call","called","will call"),1),
    ),
    (
        ("Had I known about the delay, I ___ earlier.",("would have left","would leave","had left"),0),
        ("The proposal was rejected on the grounds that it was impractical. Почему?",("Его не обсуждали.","Его приняли с условиями.","Его сочли непрактичным."),2),
        ("Not until the meeting ended ___ the mistake.",("she noticed","had she notice","did she notice"),2),
    ),
)
def public_questions():
    return [{"id":f"{i}-{j}","prompt":prompt,"options":list(options)}
            for i,group in enumerate(GROUPS) for j,(prompt,options,_) in enumerate(group)]

def recommend(answers):
    questions=public_questions()
    if not isinstance(answers,dict) or set(answers)!={q["id"] for q in questions}:
        raise ValueError("Ответь на все вопросы или выбери «Не знаю».")
    if any(type(answers[q["id"]]) is not int or not -1<=answers[q["id"]]<len(q["options"]) for q in questions):
        raise ValueError("Некорректный вариант ответа.")
    index=0
    for i,group in enumerate(GROUPS):
        # Не перескакиваем через пробелы в базовых знаниях.
        if not all(answers[f"{i}-{j}"]==key for j,(_,_,key) in enumerate(group)):
            break
        index=i+1
    # Узкая проверка не доказывает уровень B2 или C1; не рекомендуем C1 автоматически.
    return {"level":LEVELS[4 if index==len(GROUPS) else min(index,3)],"scope":"reading_grammar","provisional":True}
