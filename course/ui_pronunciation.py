"""Independent self-paced English pronunciation practice (no acoustic grade).

Written examples are not reviewed audio assets. Practice participation and
suggested review dates never contribute to the main course or CEFR evidence.
"""
from datetime import datetime, timedelta, timezone
import uuid

SCHEMA="""
CREATE TABLE IF NOT EXISTS ui_pronunciation_settings(
 profile TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('manual','after_lesson'))
);
CREATE TABLE IF NOT EXISTS ui_pronunciation_pending(
 profile TEXT PRIMARY KEY, token TEXT NOT NULL UNIQUE, unit TEXT NOT NULL,
 started_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ui_pronunciation_practice(
 token TEXT PRIMARY KEY, profile TEXT NOT NULL, unit TEXT NOT NULL,
 practiced_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ui_pronunciation_scope
 ON ui_pronunciation_practice(profile,unit,practiced_at);
"""
LEVELS=("A0","A1","A2","B1","B2","C1")
MODES=("manual","after_lesson")

def unit(id,level,category,title,tip,pairs,phrases):
    return {"id":"en.pron."+id,"level":level,"category":category,"title":title,
            "tip":tip,"pairs":pairs,"phrases":phrases}

# Suggested sequence only. Every topic remains accessible from every level.
UNITS=(
 unit("th-voiceless","A0","consonants","Глухой TH",
      "Слегка выдвинь кончик языка между зубами. Выдыхай без голоса, не перекрывая поток воздуха.",
      (("three","tree"),("think","sink"),("thin","tin")),
      ("Three trees.","Thank you.","I think so.")),
 unit("th-voiced","A0","consonants","Звонкий TH",
      "Сохрани положение языка для TH, но добавь голос. Не превращай звук в короткое смыкание языка.",
      (("they","day"),("then","den"),("those","doze")),
      ("They are here.","This is my book.","Those are mine.")),
 unit("w-v","A0","consonants","W и V",
      "Для W округли губы без контакта с зубами. Для V слегка коснись верхними зубами нижней губы и добавь голос.",
      (("west","vest"),("wine","vine"),("wet","vet")),
      ("Very well.","We have water.","Where is the van?")),
 unit("r-l","A0","consonants","R и L",
      "Для распространённого английского R не ударяй кончиком языка по нёбу. Для L коснись языком области за верхними зубами.",
      (("right","light"),("road","load"),("rice","lice")),
      ("Turn right.","The light is on.","A long road.")),
 unit("ih-iy","A0","vowels","Гласные в ship и sheep",
      "В sheep язык обычно выше и ближе к передней части рта; в ship он немного ниже и расслабленнее. Различие не только в долготе.",
      (("ship","sheep"),("sit","seat"),("bit","beat"),("live","leave")),
      ("Sit here.","I need a seat.","I live here.")),
 unit("ae-eh","A0","vowels","Гласные в bad и bed",
      "В bad опусти челюсть немного сильнее, сохраняя язык в передней части рта. Сравни с более закрытым bed.",
      (("bad","bed"),("man","men"),("pan","pen")),
      ("A red pen.","That is a bad idea.","The bag is on the bed.")),
 unit("final-voice","A0","consonants","Согласные в конце слова",
      "Сохраняй различие конечных звонких и глухих согласных. Слушай также длительность предшествующего гласного; полное озвончение не всегда необходимо.",
      (("bad","bat"),("cab","cap"),("code","coat"),("bag","back")),
      ("A big bag.","Put on your coat.","I need a cab.")),
 unit("h","A0","consonants","Начальный H",
      "Начни с мягкого выдоха и сразу перейди к следующему гласному.",
      (("heat","eat"),("hill","ill"),("hair","air")),
      ("Hi, how are you?","He is here.","I have a hat.")),
 unit("letter-names","A0","alphabet","Названия букв",
      "Послушай английские названия букв и повтори. Затем произнеси по буквам вымышленное имя.",
      (),("A, B, C.","E, I, Y.","G, J, H.","M, I, A.","L, E, N, A.")),
 unit("basic-word-stress","A0","prosody","Ударение в знакомых словах",
      "Послушай, какой слог выделяется, затем повтори слово.",
      (),("morning","teacher","hotel","fifteen","Good morning.")),
 unit("basic-phrasing","A0","prosody","Паузы и интонация",
      "Послушай короткую фразу целиком, затем повтори её с естественной паузой.",
      (),("Hi, Emma!","Come in, please.","Good morning, Lucy!","Nice to meet you.")),
 unit("uh-uw","A1","vowels","Гласные в full и fool",
      "В fool язык обычно выше, а звук напряжённее; full произносится с более расслабленным гласным.",
      (("full","fool"),("pull","pool"),("look","Luke")),
      ("The pool is full.","Pull the door.","Look at the book.")),
 unit("clusters","A1","consonants","Сочетания согласных",
      "Потренируй сначала два соседних согласных, затем всё слово. Старайся не добавлять лишний слог.",
      (("stop","top"),("slow","low"),("play","pay")),
      ("Stop here.","Speak slowly.","I play sports.")),
 unit("word-stress","A1","prosody","Ударение в слове",
      "Слушай сочетание длительности, изменения высоты и качества гласного; не своди ударение только к громкости.",
      (),("I am a student.","I like music.","Good afternoon.")),
 unit("sentence-stress","A1","prosody","Ударение в предложении",
      "Повтори фразу с разным смысловым акцентом и сравни, какую информацию ты выделяешь.",
      (),("I want tea, not coffee.","She lives here.","I need a blue pen.")),
 unit("reduction","A2","connected","Редукция в связной речи",
      "Сначала произнеси фразу отчётливо, затем сравни с естественным образцом, если он доступен. Безударные слова могут звучать короче и слабее.",
      (),("I want to go.","A cup of tea.","Can you help me?")),
 unit("linking","A2","connected","Соединение слов",
      "Произнеси слова вместе плавно, не добавляя лишние гласные. Сохраняй разборчивость и смысловые паузы.",
      (),("Pick it up.","Turn it off.","I have an apple.")),
 unit("intonation","A2","prosody","Интонация",
      "Сравни вопрос и утверждение. Замечай движение голоса, не превращая одну интонационную схему в абсолютное правило.",
      (),("You are ready.","Are you ready?","Really?","Could you help me?")),
 unit("shadowing","A2","connected","Повторение за диктором",
      "Сначала пойми смысл, затем слушай и повторяй короткими отрезками. При желании прослушай образец снова.",
      (),("Hi! Nice to meet you.","Could you say that again?","I would like a cup of tea.")),
)
BY_ID={u["id"]:u for u in UNITS}

def examples(u):
    """Fixed English stimuli: each contrast word, then each short phrase."""
    return tuple(dict.fromkeys([word for pair in u["pairs"] for word in pair]+list(u["phrases"])))

def public_unit(u):
    return {**u,"reference_audio_ready":False,"listening_quiz_ready":False,
            "acoustic_scoring":False,
            "practice_steps":[
                {"kind":"explain","instruction":u["tip"]},
                {"kind":"listen_repeat","instruction":"Послушай синтезированный образец и повтори вслух. Можно слушать снова. Микрофон не нужен."},
                {"kind":"self_review","instruction":"Отметь повторение самостоятельно. Это не оценка произношения."}]}

def apply(db, profile, kind, *, level="A0", unit_id=None, token=None, mode=None, clock=None):
    """Called under the course DB transaction and cross-process session lock."""
    if kind not in ("catalog","start","complete","skip","settings"):
        raise ValueError("Unknown pronunciation action")
    if not isinstance(profile,str) or not profile or level not in LEVELS:
        raise ValueError("Invalid pronunciation profile/level")
    now=clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware time required")
    pending=db.execute("SELECT token,unit FROM ui_pronunciation_pending WHERE profile=?",(profile,)).fetchone()
    if kind=="settings":
        if mode not in MODES:
            raise ValueError("Unknown pronunciation preference")
        db.execute("INSERT INTO ui_pronunciation_settings VALUES (?,?) ON CONFLICT(profile) DO UPDATE SET mode=excluded.mode",(profile,mode))
    elif kind=="start":
        if unit_id not in BY_ID:
            raise ValueError("Unknown pronunciation unit")
        if not pending or pending[1]!=unit_id:
            db.execute("DELETE FROM ui_pronunciation_pending WHERE profile=?",(profile,))
            db.execute("INSERT INTO ui_pronunciation_pending VALUES (?,?,?,?)",(profile,uuid.uuid4().hex,unit_id,now.isoformat()))
    elif kind in ("complete","skip"):
        if not isinstance(token,str) or not pending or pending[0]!=token:
            raise ValueError("Тренировка изменилась. Открой её снова.")
        if kind=="complete":
            db.execute("INSERT INTO ui_pronunciation_practice VALUES (?,?,?,?)",(token,profile,pending[1],now.isoformat()))
        db.execute("DELETE FROM ui_pronunciation_pending WHERE profile=?",(profile,))
    pref=db.execute("SELECT mode FROM ui_pronunciation_settings WHERE profile=?",(profile,)).fetchone()
    histories={r[0]:(r[1],r[2]) for r in db.execute(
        "SELECT unit,COUNT(*),MAX(practiced_at) FROM ui_pronunciation_practice WHERE profile=? GROUP BY unit",(profile,))}
    items=[]
    for u in UNITS:
        count,last=histories.get(u["id"],(0,None))
        due=datetime.fromisoformat(last)+timedelta(days=(1,3,7,14)[min(count-1,3)]) if count else None
        items.append({**public_unit(u),"practice_count":count,"last_practiced_at":last,
                      "suggested_review_at":due.isoformat() if due else None,
                      "review_due":bool(due and due<=now)})
    eligible=[u for u in items if LEVELS.index(u["level"])<=LEVELS.index(level)]
    recommended=next((u["id"] for u in eligible if u["review_due"]),None)
    if recommended is None:
        recommended=next((u["id"] for u in eligible if not u["practice_count"]),None)
    pending=db.execute("SELECT token,unit FROM ui_pronunciation_pending WHERE profile=?",(profile,)).fetchone()
    return {"language":"en","mode":pref[0] if pref else "after_lesson","units":items,
            "recommended_unit":recommended,"practice_count":sum(u["practice_count"] for u in items),
            "units_practiced":sum(bool(u["practice_count"]) for u in items),
            "pending":{"token":pending[0],"unit":pending[1]} if pending else None,
            "acoustic_scoring":False,"affects_main_course":False,"reference_audio_ready":False}

def action(db,root,kind,*,expected,unit_id=None,token=None,mode=None,clock=None):
    from .ui_catalog import open_session
    from .ui_profiles import active_profile
    from .session_lock import session_lock
    if not isinstance(expected,str) or not expected:
        raise ValueError("Выбери профиль.")
    with session_lock(db):
        session=open_session(db,root)
        profile=active_profile(session,expected)
        if kind in ("start","complete"):
            session.require_mobile_a0_check_closed(profile)
        store=session.practice
        with store._connection() as con:
            con.executescript(SCHEMA)
        with store._transaction() as con:
            row=con.execute("SELECT study_level FROM ui_profiles WHERE id=?",(profile,)).fetchone()
            if row is None:
                raise ValueError("Профиль не найден.")
            return apply(con,profile,kind,level=row[0],unit_id=unit_id,
                         token=token,mode=mode,clock=clock)
