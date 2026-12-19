"""Authored optional formative interludes; no oral evidence or FSRS grade."""
import json
from .board_v2 import parse_card
from .pilot_vocabulary_v2 import PREFIX

BANK={
 'greet':('practice_choice',{'prompt':'Как перевести Hi?','options':['Привет','До свидания','Как дела?'],'answer':0,'explanation':'Hi — неформальное приветствие.'}),
 'name-answer':('practice_reorder',{'prompt':'Собери: «Меня зовут Алекс».','words':['My','name','is','Alex.'],'explanation':'My name is Alex. — Меня зовут Алекс.'}),
 'farewell':('practice_choice',{'prompt':'Как коротко попрощаться?','options':['Hello!','Bye!','Hi!'],'answer':1,'explanation':'Bye! — Пока!'}),
 'how-are-you':('practice_choice',{'prompt':'Как сказать «Хорошо, спасибо»?','options':['How are you?','Good, thanks.','I’m fine.'],'answer':1,'explanation':'Good, thanks. — Хорошо, спасибо.'}),
 'reciprocal':('practice_choice',{'prompt':'Как вернуть вопрос: «А у тебя?»','options':['And you?','How are you?','Good, thanks.'],'answer':0,'explanation':'And you? — А у тебя?'}),
}

def offer(session,goal):
    if (session.task or session.pending_intro or session.conversation or
            session.marathon or session.checkpoint or goal not in session.goals):
        return None
    data=BANK.get(goal.removeprefix(PREFIX))
    if not data:
        return None
    if not all(s['independent_contexts']>=1 and not s['repair_due']
               for s in session._status(goal).values()):
        return None
    card=parse_card(json.dumps({'type':data[0],'payload':data[1]},ensure_ascii=False))
    if not card:
        raise ValueError('Invalid authored formative exercise')
    e=session.evidence
    with e.conn:
        e.conn.execute("""create table if not exists v2_screen_warmups(
            profile_id integer not null references profiles(id) on delete cascade,
            goal_id text not null, offered_at text not null,
            primary key(profile_id,goal_id))""")
        row=e.conn.execute('insert or ignore into v2_screen_warmups values(?,?,?)',
                           (e.profile_id,goal,e._now().isoformat()))
        if row.rowcount!=1:
            return None
    return card
