"""Узкие проверяемые признаки ошибок в изученных конструкциях.

Не анализирует произношение, не дополняет ASR и не классифицирует неизвестные
реплики. В БД записываются только категория, источник доказательства и даты.
"""
import re

LABELS = {
    "word_order": "порядок слов в изученной конструкции",
    "article": "выбор или пропуск артикля a/an",
    "plural_s": "окончание -s во множественном числе",
    "demonstrative": "выбор this/that/these/those",
    "possessive": "выбор my/your/his/her",
    "third_person_s": "окончание -s в третьем лице Present Simple",
    "base_verb": "форма глагола после we/you/they в Present Simple",
    "be_agreement": "выбор формы am/is/are",
    "missing_be": "пропуск глагола to be",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS guided_form_errors(
 profile TEXT NOT NULL, route_id TEXT NOT NULL, step_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, category TEXT NOT NULL,
 channel TEXT NOT NULL CHECK(channel IN ('speech_reviewed','written_rehearsal')),
 first_at TEXT NOT NULL, last_at TEXT NOT NULL,
 occurrences INTEGER NOT NULL CHECK(occurrences BETWEEN 1 AND 100),
 last_exercise TEXT NOT NULL,
 repair_at TEXT, repair_assisted INTEGER CHECK(repair_assisted IN (0,1)),
 transfer_at TEXT, provisional_transfer_at TEXT,
 PRIMARY KEY(profile,route_id,step_id,category,channel),
 CHECK((repair_at IS NULL)=(repair_assisted IS NULL))
);
"""

def target(step):
    """Только явный контракт нового сочетания, не произвольное упражнение."""
    contract=step.get("composition")
    accepted=step.get("accept")
    if (step.get("kind")!="recall" or step.get("cue") or not isinstance(contract,dict)
            or not isinstance(accepted,list) or len(accepted)!=1
            or not isinstance(accepted[0],str)
            or not re.fullmatch(r"[a-z]+(?: [a-z]+){1,3}",accepted[0])):
        return None
    rule=contract.get("rule")
    words=accepted[0].split()
    if rule=="object" and len(words)==3:
        return rule,words
    if rule=="action" and len(words) in (2,3) and words[0] in ("he","she","we","you","they"):
        return rule,words
    if rule=="state" and len(words)==3 and words[1] in ("am","is","are"):
        return rule,words
    if rule=="referent" and len(words)==4 and words[:2]==["it","is"] and words[2] in ("a","an"):
        return rule,words
    if rule=="coloured_noun" and len(words)==3 and words[0]=="a" and words[1] in ("red","blue"):
        return rule,words
    if rule=="noun_object" and len(words)==4 and words[0]=="i" and words[1] in ("have","need") and words[2] in ("a","an"):
        return rule,words
    if rule=="regular_plural" and len(words)==2 and words[0]=="two" and words[1].endswith("s"):
        return rule,words
    if rule=="demonstrative" and len(words)==2 and words[0] in ("these","those") and words[1].endswith("s"):
        return rule,words
    if rule=="possessive" and len(words)==2 and words[0] in ("my","your","his","her"):
        return rule,words
    return None

def categories(step):
    spec=target(step)
    if not spec:
        return set()
    rule,words=spec
    result={"word_order"}
    if rule=="action":
        result.add("third_person_s" if words[0] in ("he","she") else "base_verb")
    elif rule=="state":
        result.update(("be_agreement","missing_be"))
    if rule in ("referent","coloured_noun","noun_object"):
        result.add("article")
    if rule=="referent":
        result.update(("be_agreement","missing_be"))
    if rule in ("regular_plural","demonstrative"):
        result.add("plural_s")
    if rule=="demonstrative":
        result.add("demonstrative")
    if rule=="possessive":
        result.add("possessive")
    return result

def classify(step,text):
    spec=target(step)
    if not spec or not isinstance(text,str):
        return None
    # Не превращаем вопросы, цитаты, смеси языков, самокоррекции,
    # незнакомые слова и длинные реплики в доказанную ошибку формы.
    value=text.strip().casefold().replace("’","'")
    if not re.fullmatch(r"[a-z']+(?:\s+[a-z']+){1,3}[.!]?",value):
        return None
    words=value.rstrip(".!").split()
    rule,wanted=spec
    if rule=="referent" and words[0]=="it's":
        words=["it","is",*words[1:]]
    if words==wanted:
        return None
    if len(words)==len(wanted) and sorted(words)==sorted(wanted):
        return "word_order"
    if rule=="action" and len(words)==len(wanted) and words[0]==wanted[0] and words[2:]==wanted[2:]:
        if (wanted[0] in ("he","she") and wanted[1].endswith("s")
                and words[1]==wanted[1][:-1]):
            return "third_person_s"
        if wanted[0] in ("we","you","they") and words[1]==wanted[1]+"s":
            return "base_verb"
    if rule=="state" and words[0]==wanted[0]:
        if len(words)==2 and words[1]==wanted[2]:
            return "missing_be"
        if (len(words)==3 and words[2]==wanted[2]
                and words[1] in ("am","is","are") and words[1]!=wanted[1]):
            return "be_agreement"
    if rule in ("referent","coloured_noun","noun_object"):
        article_index=0 if rule=="coloured_noun" else 2
        if words==wanted[:article_index]+wanted[article_index+1:]:
            return "article"
        if (len(words)==len(wanted) and words[:article_index]==wanted[:article_index]
                and words[article_index+1:]==wanted[article_index+1:]
                and words[article_index] in ("a","an") and words[article_index]!=wanted[article_index]):
            return "article"
    if rule=="referent":
        if words==[wanted[0],*wanted[2:]]:
            return "missing_be"
        if (len(words)==len(wanted) and words[0]=="it" and words[2:]==wanted[2:]
                and words[1] in ("am","are")):
            return "be_agreement"
    if rule in ("regular_plural","demonstrative") and words==[wanted[0],wanted[1][:-1]]:
        return "plural_s"
    if rule=="demonstrative" and len(words)==2 and words[1]==wanted[1] and words[0] in ("this","that","these","those"):
        return "demonstrative"
    if rule=="possessive" and len(words)==2 and words[1]==wanted[1] and words[0] in ("my","your","his","her"):
        return "possessive"
    return None

def feedback(category,step,*,again=False):
    """Короткая опора при точном контрасте, без догадки о том, что прозвучало."""
    spec=target(step)
    if not spec or category not in categories(step):
        return None
    rule,words=spec
    subject=words[0]
    if category=="third_person_s":
        return ("Вспомни пример с works: после he и she обычный глагол в Present Simple получает окончание -s. Попробуй с нужным глаголом."
                if not again else "Сравни I work и she works. Здесь тоже нужно добавить -s к глаголу.")
    if category=="base_verb":
        return "После "+subject+" в Present Simple обычный глагол остаётся без окончания -s. Попробуй ещё раз."
    if category=="be_agreement":
        return ("С "+subject+" нужна форма "+words[1]+" глагола to be. Попробуй ещё раз."
                if not again else "Сравни формы to be: I am, he/she/it is, we/you/they are. Выбери форму для "+subject+".")
    if category=="missing_be":
        if rule=="referent":
            return "Когда называем предмет целым предложением, после it нужен глагол to be. Попробуй ещё раз."
        return "Когда описываем состояние, нужен глагол to be между подлежащим и описанием. Попробуй построить всю фразу."
    if category=="article":
        return "Перед одним исчисляемым предметом нужен a или an. Выбирай по первому звуку следующего слова, даже если это цвет. Попробуй ещё раз."
    if category=="plural_s":
        return "Предметов несколько. В этих знакомых словах множественное число образуется добавлением -s. Попробуй назвать всю группу."
    if category=="demonstrative":
        return "Вспомни: this и that — один предмет, these и those — несколько. These указывает на то, что рядом, those — на то, что вдали. Выбери подходящее слово."
    if category=="possessive":
        return "Выбирай по владельцу предмета: my — мой, your — твой, his — его, her — её. Попробуй ещё раз."
    if rule in ("coloured_noun","regular_plural","demonstrative","possessive"):
        return "В этой группе определение или количество ставится перед названием предмета. Попробуй изменить порядок."
    return ("В утверждении сначала подлежащее, затем глагол, потом остальная часть фразы. Попробуй изменить порядок."
            if not again else "Начни с "+subject+". Затем поставь глагол и закончи фразу.")

def record_in(db,profile,route,owner,binding,step,text,channel,at):
    category=classify(step,text)
    if not category or channel not in ("speech_reviewed","written_rehearsal"):
        return False
    if category not in categories(owner):
        return False
    key=(profile,route,owner["id"],category,channel)
    row=db.execute("SELECT binding_hash FROM guided_form_errors WHERE profile=? AND route_id=? AND step_id=? AND category=? AND channel=?",key).fetchone()
    if row and row["binding_hash"]!=binding.fingerprint:
        raise ValueError("Form error binding changed; explicit migration required")
    db.execute("""INSERT INTO guided_form_errors
        (profile,route_id,step_id,binding_hash,category,channel,first_at,last_at,occurrences,last_exercise)
        VALUES (?,?,?,?,?,?,?,?,1,?) ON CONFLICT(profile,route_id,step_id,category,channel) DO UPDATE SET
        last_at=excluded.last_at, occurrences=min(100,occurrences+1), last_exercise=excluded.last_exercise,
        repair_at=NULL, repair_assisted=NULL, transfer_at=NULL, provisional_transfer_at=NULL""",
        (profile,route,owner["id"],binding.fingerprint,category,channel,at,at,step["id"]))
    return True

def record_success_in(db,profile,route,owner,binding,exercise,channel,at,*,assisted,reviewed):
    if not categories(exercise):
        return
    if channel not in ("speech_reviewed","written_rehearsal"):
        return
    rows=db.execute("SELECT * FROM guided_form_errors WHERE profile=? AND route_id=? AND step_id=? AND channel=?",
                    (profile,route,owner["id"],channel)).fetchall()
    for row in rows:
        if row["binding_hash"]!=binding.fingerprint or row["category"] not in categories(owner):
            raise ValueError("Form error binding changed; explicit migration required")
        if row["category"] not in categories(exercise) or at<row["last_at"]:
            continue
        key=(profile,route,owner["id"],row["category"],channel)
        where=" WHERE profile=? AND route_id=? AND step_id=? AND category=? AND channel=?"
        if exercise["id"]==row["last_exercise"]:
            if reviewed:
                db.execute("UPDATE guided_form_errors SET repair_at=?,repair_assisted=?"+where,
                           (at,int(assisted),*key))
        elif not assisted:
            if reviewed:
                db.execute("UPDATE guided_form_errors SET transfer_at=?"+where,(at,*key))
            elif channel=="speech_reviewed":
                db.execute("UPDATE guided_form_errors SET provisional_transfer_at=?"+where,(at,*key))

def public(row):
    if row["transfer_at"]:
        status="transfer_verified"
    elif row["provisional_transfer_at"]:
        status="transfer_provisional"
    elif row["repair_at"]:
        status="corrected_with_help" if row["repair_assisted"] else "corrected_same_task"
    else:
        status="needs_review"
    return {"route":row["route_id"],"step":row["step_id"],"category":row["category"],
            "description":LABELS[row["category"]],"channel":row["channel"],
            "occurrences":row["occurrences"],"status":status,
            "last_at":row["last_at"],"repair_at":row["repair_at"],
            "transfer_at":row["transfer_at"],"independent_mastery":False}
