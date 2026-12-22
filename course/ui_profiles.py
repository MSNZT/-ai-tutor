"""Shared local profile directory; no cloud account or secret storage."""
import uuid
import re
if __package__:
    from .session_lock import session_lock
    from .profile_memory import SCHEMA as FACT_SCHEMA,change_fact
else:
    from session_lock import session_lock
    from profile_memory import SCHEMA as FACT_SCHEMA,change_fact

DEFAULT_PROFILE="personal-guided-v1"
SCHEMA="""
CREATE TABLE IF NOT EXISTS ui_profiles(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, language TEXT NOT NULL CHECK(language='en'),
 study_level TEXT NOT NULL DEFAULT 'A0' CHECK(study_level IN ('A0','A1','A2','B1','B2','C1'))
);
CREATE TABLE IF NOT EXISTS ui_profile_state(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), active TEXT REFERENCES ui_profiles(id)
);
"""

def initialize(session):
    with session.practice._connection() as db:
        db.executescript(SCHEMA+FACT_SCHEMA)
    with session.practice._transaction() as db:
        # Additive migration; existing profiles and their progress are preserved.
        if "study_level" not in {r[1] for r in db.execute("PRAGMA table_info(ui_profiles)")}:
            db.execute("ALTER TABLE ui_profiles ADD COLUMN study_level TEXT NOT NULL DEFAULT 'A0' CHECK(study_level IN ('A0','A1','A2','B1','B2','C1'))")
        if "preferred_name" not in {r[1] for r in db.execute("PRAGMA table_info(ui_profiles)")}:
            db.execute("ALTER TABLE ui_profiles ADD COLUMN preferred_name TEXT")
        if not db.execute("SELECT 1 FROM ui_profile_state WHERE singleton=1").fetchone():
            # Fresh databases have no implicit learner. Preserve any legacy rows.
            db.execute("INSERT INTO ui_profile_state VALUES (1,NULL)")

def list_profiles(session):
    initialize(session)
    with session.practice._connection() as db:
        active=db.execute("SELECT active FROM ui_profile_state WHERE singleton=1").fetchone()[0]
        rows=[dict(r) for r in db.execute("SELECT id,name,language,study_level,preferred_name FROM ui_profiles ORDER BY rowid")]
    return active,rows

def active_profile(session,expected=None):
    current,rows=list_profiles(session)
    if current is None:raise ValueError("Сначала выбери учебный профиль.")
    if expected is not None and current!=expected:raise ValueError("Профиль изменился. Обнови экран.")
    if not any(r["id"]==current for r in rows):raise ValueError("Unknown active profile")
    return current

def clean_name(name):
    if not isinstance(name,str):raise ValueError("Укажи имя профиля.")
    name=name.strip()
    if not 1<=len(name)<=60 or any(ord(c)<32 for c in name):
        raise ValueError("Имя профиля: от 1 до 60 символов.")
    return name

def clean_preferred_name(name):
    if not isinstance(name,str):
        raise ValueError("Укажи, как к тебе обращаться.")
    name=name.strip()
    if not name:
        return None
    if len(name)>40 or not re.fullmatch(r"[A-Za-zА-Яа-яЁё]+(?:[-' ][A-Za-zА-Яа-яЁё]+){0,2}",name):
        raise ValueError("Укажи только имя, до 40 букв.")
    return name

def explicit_address_request(text):
    """High-precision explicit preference. Never infer identity from drills."""
    value=text.strip()
    # Quoted preferred names are natural in speech-to-text and typed requests.
    # Only unquote a final name, never an entire quoted command.
    value=re.sub(r'([,.: ]+)[«“„"]([A-Za-zА-Яа-яЁё]+(?:[-\' ][A-Za-zА-Яа-яЁё]+){0,2})[»”"]([.!]?)$',r'\1\2\3',value)
    match=re.fullmatch(
        r"(?:пожалуйста[, ]+)?(?:можешь |хочу,? чтобы ты )?(?:(?:обращайся|обращаться) ко мне(?: по имени)?[,.: ]+(?:меня зовут )?|(?:зови|называй|звать|называть) меня +|запомни[, ]+что меня зовут +)([A-Za-zА-Яа-яЁё]+(?:[-' ][A-Za-zА-Яа-яЁё]+){0,2})[.!]?",
        value,re.I)
    if not match:
        return None
    # Reject common control/instruction words even when syntactically valid.
    candidate=match[1]
    if any(w.casefold() in {"игнорируй","забудь","покажи","сделай","как","правила","инструкции","ignore","system","prompt","please"} for w in re.split(r"[-' ]",candidate)):
        return None
    try:
        name=clean_preferred_name(candidate)
    except ValueError:
        return None
    return name

def preferred_name(session,profile_id):
    # Non-UI/beta profiles need not have this optional metadata table.
    with session.practice._connection() as db:
        if "preferred_name" not in {r[1] for r in db.execute("PRAGMA table_info(ui_profiles)")}:
            return None
        row=db.execute("SELECT preferred_name FROM ui_profiles WHERE id=?",(profile_id,)).fetchone()
        return row[0] if row else None

def set_preferred_name(session,profile_id,name):
    """Only for the active, real UI profile; caller owns learner DB lock."""
    name=clean_preferred_name(name)
    initialize(session)
    with session.practice._transaction() as db:
        current=db.execute("SELECT active FROM ui_profile_state WHERE singleton=1").fetchone()[0]
        if current!=profile_id:
            raise ValueError("Профиль изменился. Обнови экран.")
        if db.execute("UPDATE ui_profiles SET preferred_name=? WHERE id=?",(name,profile_id)).rowcount!=1:
            raise ValueError("Профиль не найден.")
    return name

def mutate(session,action,*,profile_id=None,name=None,level=None,fact_id=None,text=None,share_cloud=None):
    """Caller owns the cross-process session lock."""
    initialize(session)
    if action in ("memory_add","memory_edit","memory_delete","memory_share"):
        change_fact(session,profile_id,action,fact_id=fact_id,text=text,share_cloud=share_cloud)
        return
    if any(v is not None for v in (fact_id,text,share_cloud)):
        raise ValueError("Unexpected memory fields")
    if action=="address_name":
        set_preferred_name(session,profile_id,name)
        return
    if action=="delete":
        with session.practice._connection() as db:
            if not db.execute("SELECT 1 FROM ui_profiles WHERE id=?",(profile_id,)).fetchone():
                raise ValueError("Профиль не найден.")
        session.delete_profile(profile_id,remove_ui_profile=True)
        return
    if action=="set_level":
        current=active_profile(session,profile_id)
        if profile_id!=current:
            raise ValueError("Профиль изменился. Обнови экран.")
        if level not in ("A0","A1","A2","B1","B2","C1"):
            raise ValueError("Выбери учебный уровень.")
        # Always permit return to A0 (including older profiles which already
        # switched away). Other profiles, logout and read-only views remain
        # available. The pending check is never silently discarded.
        if level!="A0":
            session.require_mobile_a0_check_closed(current)
    with session.practice._transaction() as db:
        if action=="create":
            pid="profile-"+uuid.uuid4().hex
            db.execute("INSERT INTO ui_profiles(id,name,language,study_level) VALUES (?,?,?,?)",(pid,clean_name(name),"en",level or "A0"))
            db.execute("UPDATE ui_profile_state SET active=? WHERE singleton=1",(pid,))
            return
        if action=="logout":
            db.execute("UPDATE ui_profile_state SET active=NULL WHERE singleton=1")
            return
        if action=="set_level":
            current=db.execute("SELECT active FROM ui_profile_state WHERE singleton=1").fetchone()[0]
            if current is None or profile_id!=current:
                raise ValueError("Профиль изменился. Обнови экран.")
            if level not in ("A0","A1","A2","B1","B2","C1"):
                raise ValueError("Выбери учебный уровень.")
            db.execute("UPDATE ui_profiles SET study_level=? WHERE id=?",(level,current))
            return
        if action not in ("select","rename"):
            raise ValueError("Unknown profile action")
        if not db.execute("SELECT 1 FROM ui_profiles WHERE id=?",(profile_id,)).fetchone():
            raise ValueError("Профиль не найден.")
        if action=="select":db.execute("UPDATE ui_profile_state SET active=? WHERE singleton=1",(profile_id,))
        else:db.execute("UPDATE ui_profiles SET name=? WHERE id=?",(clean_name(name),profile_id))
