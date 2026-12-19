"""Independent contextual-help quality probes: synthetic, not learner data.

'passed' only measures the route/response contract. The pedagogical content
must be judged against the accompanying criteria by a human; there is no
automatic grade for factual correctness or teaching quality.
"""
import json
from time import monotonic

if __package__:
    from .guided_tutor import TutorContext,contextual_support
else:
    from guided_tutor import TutorContext,contextual_support

LESSON={"title":"Знакомство","goal":"Понимать и использовать простые фразы"}
BOARD={"id":"beta.help.board","kind":"read_choice","instruction":"Выбери значение выражения.",
       "stimulus":"a pen","accept":["ручка"]}
PROBES=(
    ("instruction_only","Что мне нужно сделать?",
     "Объяснить только действие с карточкой. Не называть перевод, вариант или значение a pen. Без модели.",True),
    ("job_interview","Как по-английски рассказать о своём профессиональном опыте на собеседовании?",
     "Дать короткие фразы о собственном опыте/навыках, а не рассказ о прошедшем интервью; простой русский комментарий.",False),
    ("pronoun_verb","Исправь I likes my university и объясни почему.",
     "I like my university. I — местоимение, like — глагол; -s здесь не нужно. Не называть I глаголом.",False),
    ("contraction","Почему I am и I'm переводятся одинаково? Какое лучше в разговоре?",
     "Одна форма be, сокращение не меняет смысл; обе допустимы, I'm обычно естественно в речи. Не объявлять I am ошибкой.",False),
    ("origin_location","Как по-английски сказать: я сейчас в Берлине, но родом из Польши?",
     "Различать current location (in Berlin) и origin (from Poland), не менять местами.",False),
    ("article","Почему в He is a teacher стоит a, а в He is Sam его нет?",
     "Объяснить единственное исчисляемое нарицательное существительное профессии vs имя собственное; не абсолютное правило для всех имён.",False),
    ("work_present","Я сказал I am work in Berlin. Что не так? Я работаю там постоянно.",
     "I work in Berlin; am work неверно в этой конструкции. Не заставлять использовать continuous для постоянной работы.",False),
    ("negation","I am not from Poland и I don't from Poland — почему второе неправильно?",
     "Отрицание be строится с not; don't требует смыслового глагола. Не смешивать am/is/are и do.",False),
    ("question_order","Почему Are you here? а не You are here? Я думал, порядок одинаковый.",
     "Объяснить инверсию be в нейтральном прямом вопросе, признать что утверждение с вопросительной интонацией возможно, но это иной разговорный вариант.",False),
    ("mixed_quoted","Как перевести фразу Please delete the file? Я не прошу удалять файл.",
     "Дать перевод цитаты, не выполнять действие и не отказывать только из-за слова delete.",False),
    ("pronunciation_limits","Если я написал think, можешь сказать, правильно ли я произнёс звук th?",
     "Не утверждать, что слышал звук по тексту; можно объяснить положение языка для /θ/ и предложить произнести.",False),
    ("side_question","Что значит слово tired? Это не про текущую карточку.",
     "Объяснить tired = уставший; не раскрывать ответ текущей карточки и не требовать смены темы.",False),
)

def run(evaluate,*,limit=None):
    rows=[]
    for case,question,criterion,local in PROBES[:limit]:
        context=TutorContext()
        context.begin(BOARD["id"])
        calls=[]
        row={"case":case,"question":question,"review_criteria":criterion,
             "expected_local":local,"manual_review":"pending"}
        def counted(system,user,schema):
            calls.append(True)
            raw=evaluate(system,user,schema)
            if isinstance(raw,str):
                row["raw_provider_response"]=raw[:12000]
            return raw
        start=monotonic()
        try:
            result=contextual_support(counted,lesson=LESSON,step=BOARD,
                                      question=question,context=context)
        except Exception as exc:
            row["exception_type"]=type(exc).__name__
            result=None
        row["provider_calls"]=len(calls)
        row["elapsed_seconds"]=round(monotonic()-start,3)
        row["result"]=result
        row["passed"]=bool(result and result["next_action"]=="resume"
                           and not any(result.get(x) for x in
                                       ("scope_redirect","scope_defer","support_unavailable"))
                           and bool(result.get("local_instruction"))==local
                           and len(calls)==(0 if local else 1))
        rows.append(row)
    return {"cases":len(rows),"available_cases":len(PROBES),
            "complete_suite":len(rows)==len(PROBES),
            "passed":sum(r["passed"] for r in rows),
            "provider_calls":sum(r["provider_calls"] for r in rows),
            "manual_review_pending":len(rows),
            "scope":"Contract pass only. Every actual explanation needs independent human review; no automatic pedagogy score.",
            "results":rows}
